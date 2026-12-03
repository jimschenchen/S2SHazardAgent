"""Generate an autonomous English report using two checkpointed, retrieval-free turns."""

import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

from hazard_transport import Interrupted, TransportFailure, settings, stop_active, turn
from inputs import digest, inventory, verify_inputs


def _read(path):
    return json.loads(path.read_bytes())


def _record(path, value):
    data = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        name = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


def _copy(source, destination, expected):
    if digest(source) != expected:
        raise ValueError(f"Source changed while preparing report: {source.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if digest(destination) != expected:
            raise ValueError(f"Report attachment collides with another input: {destination.name}")
    else:
        shutil.copyfile(source, destination)
        if digest(destination) != expected:
            raise ValueError(f"File changed while copying report input: {source.name}")


def _copy_files(source, destination, hashes):
    for name, checksum in hashes.items():
        _copy(source / name, destination / name, checksum)


def _copy_evidence(root, metadata, output):
    case = metadata["case"]
    manifest = _read(root / "evidence" / case / "manifest.json")
    for stage in ("01-scope", "02-evidence"):
        directory = root / "evidence" / case / stage
        commit = directory / "commit.json"
        if digest(commit) != manifest["commits"][stage.split("-", 1)[1]]:
            raise ValueError("Frozen source commit changed during handoff")
        _copy_files(directory / "files", output, _read(commit)["files"])


def _load_checkpoint(job, stage, plan):
    path = job / "checkpoints" / stage
    receipt = _read(path / "receipt.json")
    if (receipt["stage"] != stage or receipt["plan_sha256"] != plan
            or receipt["files"] != inventory(path / "files")
            or receipt["message_sha256"] != digest(path / "message.md")):
        raise ValueError(f"The saved {stage} checkpoint changed")
    return path


def _report_body(path):
    # Unreadable/empty bytes cannot be passed to the text grader. The content,
    # organization, scientific judgments, citations and scope remain the Agent's.
    if not path.is_file():
        return False
    return bool(path.read_text(encoding="utf-8").strip())


def _stage(root, job, candidate, metadata, stage, transport, plan, analysis=None):
    output = job / "checkpoints" / stage
    if output.exists():
        return _load_checkpoint(job, stage, plan)
    attempts = job / "attempts" / stage
    attempts.mkdir(parents=True, exist_ok=True)
    for retry in range(2):
        attempt_no = max((int(path.name) for path in attempts.iterdir() if path.name.isdecimal()), default=0) + 1
        audit = attempts / f"{attempt_no:04d}"
        audit.mkdir()
        _record(audit / "status.json", {"status": "running", "stage": stage})
        try:
            with TemporaryDirectory(prefix="alpha-v2-report-") as temp:
                work = Path(temp).resolve()
                inputs = work / "inputs"
                inputs.mkdir()
                _copy(root / "tasks" / metadata["case"] / "task.md", inputs / "task.md", metadata["task_sha256"])
                _record(inputs / "run.json", {**metadata, "stage": stage})
                _copy_evidence(root, metadata, inputs / "snapshot")
                if analysis is not None:
                    shutil.copytree(analysis / "files", inputs / "analysis")
                    shutil.copyfile(analysis / "message.md", inputs / "analysis-message.md")
                shutil.copytree(candidate, work / ".agents")
                generated = work / "output"
                generated.mkdir()
                (work / "scratch").mkdir()
                (work / "AGENTS.md").write_text(
                    "Read inputs/task.md, inputs/run.json and the frozen sources under inputs/snapshot/. "
                    "The original report instructions and historical cutoff apply. Select any useful skills "
                    "from .agents/skills/. The workspace has no external retrieval. Save work under output/.\n",
                    encoding="utf-8")
                prompt = (candidate / "prompts" / f"{stage}.md").read_text(encoding="utf-8")
                usage = turn(root, job, candidate, transport, work, audit, prompt)
                message = audit / "final.md"
                message_bytes = message.read_bytes() if message.is_file() else b""
                hashes = inventory(generated)
                if stage == "draft" and not _report_body(generated / "reports/initial.md"):
                    # A report delivered directly in the final response is just as
                    # scoreable as the same text written to a file.
                    if not message_bytes.decode("utf-8").strip():
                        raise TransportFailure("No readable report was delivered")
                    destination = generated / "reports/initial.md"
                    destination.parent.mkdir(exist_ok=True)
                    destination.write_bytes(message_bytes)
                    hashes["reports/initial.md"] = digest(destination)
                with TemporaryDirectory(prefix=".prepare-", dir=job / "checkpoints") as temp_checkpoint:
                    pending = Path(temp_checkpoint) / "stage"
                    files = pending / "files"
                    files.mkdir(parents=True)
                    _copy_files(generated, files, hashes)
                    (pending / "message.md").write_bytes(message_bytes)
                    _record(pending / "receipt.json", {"stage": stage, "attempt": attempt_no, "plan_sha256": plan,
                                                       "files": hashes, "message_sha256": sha256(message_bytes).hexdigest(),
                                                       "usage": usage})
                    pending.rename(output)
                _record(audit / "status.json", {"status": "completed", "stage": stage})
                return _load_checkpoint(job, stage, plan)
        except Interrupted:
            _record(audit / "status.json", {"status": "interrupted", "stage": stage})
            raise
        except TransportFailure as exc:
            _record(audit / "status.json", {"status": "technical_error", "stage": stage, "error": str(exc)})
            if retry:
                raise
        except Exception as exc:
            _record(audit / "status.json", {"status": "failed", "stage": stage, "error": str(exc)})
            raise


def generate_report(root, case, candidate, job, bundle_sha, case_sha, candidate_sha):
    """Materialize one report, reuse verified checkpoints and return its technical receipt."""
    from refine import version_hash

    root, candidate, job = (Path(directory).resolve() for directory in (root, candidate, job))
    source = verify_inputs(root)
    if source["sha256"] != bundle_sha or source["cases"].get(case) != case_sha:
        raise ValueError("Case or bundle identity differs from the frozen experiment")
    if candidate_sha != version_hash(candidate):
        raise ValueError("Candidate differs from its immutable snapshot")
    for protected in (candidate, root / "evidence", root / "tasks"):
        if job.is_relative_to(protected) or protected.is_relative_to(job):
            raise ValueError("Report output must be separate from input directories")

    case_manifest = _read(root / "evidence" / case / "manifest.json")
    metadata = {key: case_manifest[key] for key in ("case", "task_id", "task_version", "cutoff_utc", "task_sha256")}
    frozen = {"bundle_sha256": bundle_sha, "case_sha256": case_sha, "candidate_sha256": candidate_sha}
    transport = settings(root)
    lock = {**metadata, "workflow": "autonomous-frozen-hazard-v1", "stage_order": ["analysis", "draft"],
            "frozen_evidence": frozen, "runtime": transport[2], "runner_sha256": digest(Path(__file__))}
    job.mkdir(exist_ok=True, parents=True)
    with (job / ".hazard.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_path = job / "run.lock.json"
        if lock_path.exists():
            if _read(lock_path) != lock:
                raise ValueError("Report inputs, candidate, or runtime changed since this job started")
        else:
            _record(lock_path, lock)
        plan = digest(lock_path)
        (job / "checkpoints").mkdir(exist_ok=True)
        analysis = _stage(root, job, candidate, metadata, "analysis", transport, plan)
        draft_plan = sha256((plan + digest(analysis / "receipt.json")).encode()).hexdigest()
        draft = _stage(root, job, candidate, metadata, "draft", transport, draft_plan, analysis)
        if version_hash(candidate) != candidate_sha:
            raise ValueError("Candidate was modified during generation")
        if verify_inputs(root)["sha256"] != bundle_sha:
            raise ValueError("Evidence changed during generation")
        delivery = job / "delivery"
        with TemporaryDirectory(prefix=".delivery-", dir=job) as temp:
            pending = Path(temp) / "package"
            pending.mkdir()
            _copy_evidence(root, metadata, pending)
            _copy_files(analysis / "files", pending / "analysis", _read(analysis / "receipt.json")["files"])
            # Only Draft's report tree goes into delivery. The analyst and the
            # evidence supplier own the other two attachment namespaces.
            report_files = {name: value for name, value in _read(draft / "receipt.json")["files"].items()
                            if name.startswith("reports/")}
            _copy_files(draft / "files", pending, report_files)
            if delivery.exists():
                if inventory(delivery) != inventory(pending):
                    raise ValueError("Delivered report or its attachments changed")
            else:
                pending.rename(delivery)
        name = "delivery/reports/initial.md"
        result = {**metadata, "status": "complete", "report": name, "report_sha256": digest(job / name),
                  "internal_review": None, "frozen_evidence": frozen}
        receipt = job / "result.json"
        if receipt.exists() and _read(receipt) != result:
            raise ValueError("Existing report receipt changed")
        _record(receipt, result)
        return result
