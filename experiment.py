"""Portable controller for one four-case, frozen-evidence skill refinement experiment."""
import hashlib
import json
import os
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import fcntl

import hazard
import refine
import publication
from evaluation import scoring
from inputs import EVIDENCE_SHA, verify_inputs


CASES = ("corumba", "jurua", "juiz-de-fora", "coffee")
BUNDLE_SHA = EVIDENCE_SHA


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        tmp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def snapshot(source, target, expected):
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".snapshot-") as scratch:
            pending = Path(scratch) / "version"
            shutil.copytree(source, pending, symlinks=True)
            if refine.version_hash(pending) != expected:
                raise ValueError("Source changed during snapshot")
            pending.rename(target)
    if refine.version_hash(target) != expected:
        raise ValueError(f"Snapshot digest mismatch: {target}")


@contextmanager
def single_writer(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("The experiment is already running") from exc
        yield


def writer_active(directory):
    try:
        with (directory / ".lock").open() as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def protocol_identity(root):
    pinned = verify_inputs(root)
    if pinned["sha256"] != BUNDLE_SHA or set(pinned["cases"]) != set(CASES):
        raise ValueError("This experiment requires the four original v1 evidence snapshots")
    inputs = {}
    for directory, names, files in os.walk(root):
        folder = Path(directory)
        if folder == root:
            names[:] = [name for name in names if name not in {"versions", "runs", "tasks", "evidence", "tests", ".git"}]
        names[:] = [name for name in names if name != "__pycache__"]
        if any((folder / name).is_symlink() for name in names):
            raise ValueError("Experiment modules must be ordinary directories")
        for name in files:
            if name not in {".DS_Store", ".gitignore", "README.md"}:
                path = folder / name
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected an ordinary experiment file: {name}")
                inputs[path.relative_to(root).as_posix()] = digest(path)
    return {"release_policy": publication.POLICY, "name": "autonomous-skills-v1", "evidence": pinned,
            "seed_sha256": refine.version_hash(root / "versions/v1"), "implementation": inputs,
            "sampling": {"strategy": "save-time", "jobs": 4, "samples_per_task": 1}}


class Experiment:
    def __init__(self, root):
        self.root = root.resolve()
        self.run = self.root / "runs"
        self.state_file = self.run / "state.json"
        self.cancelled = threading.Event()

    def checkpoint(self, **fields):
        updated = {**self.state, **fields, "updated_at": now()}
        save(self.state_file, updated)
        self.state = updated

    def initialize(self, resume):
        protocol = protocol_identity(self.root)
        record = self.run / "protocol.json"
        if self.state_file.exists():
            if not resume:
                raise ValueError("An experiment already exists; use resume")
            self.state = read(self.state_file)
            if self.state.get("protocol_file") == "protocol-v20.json":
                record = self.run / "protocol-v20.json"
            if self.state["protocol_sha256"] != digest(record):
                raise ValueError("Stored protocol identity differs from the experiment state")
            if read(record) != protocol:
                self.adopt_baseline(record, protocol)
            if self.state["target_version"] != publication.TARGET:
                raise ValueError("Stored target differs from this experiment")
            return
        if resume:
            raise ValueError("There is no experiment to resume")
        save(record, protocol)
        self.state = {"created_at": now(), "target_version": publication.TARGET, "protocol_sha256": digest(record),
                      "version": 1, "retained_sha256": protocol["seed_sha256"], "retained_round": 0,
                      "round": 0, "candidate_sha256": protocol["seed_sha256"], "history": []}
        self.checkpoint(phase="batch", status="running")

    def adopt_baseline(self, record, protocol):
        # This specific predecessor ran identical HazardAgent and grading code.
        legacy_hashes = {
            "experiment.py": "95f6e0e376e74063ea04c50b8329f2c46417e78af7d317f3c58ad172b4d8164f",
            "system-alpha-v2": "5d42c864ceb5dbd2f266ab355df4d69d24f5afbea756ec5cf4263d92139f4a06",
            "refiner/PROMPT.md": "cae2a181a9208a07d5733a13b326a4135d7963ec69efaac0683864434bb8d159"}
        predecessor = dict(protocol)
        predecessor.pop("release_policy")
        implementation = {**predecessor["implementation"], **legacy_hashes}
        implementation.pop("publication.py")
        predecessor["implementation"] = implementation
        seed = protocol["seed_sha256"]
        if (read(record) != predecessor or self.state["version"] != 1 or self.state["round"] != 1
                or self.state["phase"] != "propose" or self.state["history"] or self.state["retained_sha256"] != seed
                or (self.round_dir(1) / "proposal.json").exists()):
            raise ValueError("Cannot reuse this checkpoint under the v20 release policy")
        scores = publication.totals(self.feedback(0, seed))
        updated = self.run / "protocol-v20.json"
        save(updated, protocol)
        self.checkpoint(protocol_file=updated.name, protocol_sha256=digest(updated), target_version=publication.TARGET,
                        baseline_protocol_sha256=digest(record), retained_scores=scores)

    def round_dir(self, number):
        return self.run / "rounds" / f"{number:04d}"

    def result_identity(self, job, case, candidate_sha, case_sha):
        data = read(job / "result.json")
        expected = {"bundle_sha256": BUNDLE_SHA, "case_sha256": case_sha, "candidate_sha256": candidate_sha}
        if data.get("case") != case or data.get("frozen_evidence") != expected:
            raise ValueError(f"Report provenance changed for {case}")
        if data.get("internal_review", "missing") is not None:
            raise ValueError(f"Unexpected internal review for {case}")
        report = job / "delivery/reports/initial.md"
        if data["report"] != "delivery/reports/initial.md" or data["report_sha256"] != digest(report):
            raise ValueError(f"Report file identity mismatch for {case}")
        return {"case": case, **expected, "report_sha256": data["report_sha256"], "result_sha256": digest(job / "result.json")}

    def score_identity(self, job, expected):
        receipt = read(job / "evaluation/receipt.json")
        summary_hash = digest(job / "evaluation/summary.json")
        frozen = {key: expected[key] for key in ("bundle_sha256", "case_sha256", "candidate_sha256")}
        if (receipt.get("report_sha256") != expected["report_sha256"]
                or receipt.get("source_result_sha256") != expected["result_sha256"]
                or receipt.get("case") != expected["case"] or receipt.get("frozen_evidence") != frozen
                or receipt.get("summary_sha256") != summary_hash):
            raise ValueError(f"Independent score belongs to a different report: {expected['case']}")
        for relative, checksum in receipt["input_sha256"].items():
            source = scoring.local_file(job / "delivery", relative)
            if digest(source) != checksum:
                raise ValueError(f"Graded source changed: {relative}")
        return {**expected, "summary_sha256": summary_hash,
                "receipt_sha256": digest(job / "evaluation/receipt.json")}

    def job(self, case, candidate, candidate_sha, case_sha, jobs):
        job = jobs / case
        job.mkdir(parents=True, exist_ok=True)
        progress = job / "progress.json"
        info = read(progress) if progress.exists() else {"case": case, "started_at": now()}
        def update(phase):
            info.update(phase=phase, updated_at=now())
            save(progress, info)
        if not (job / "result.json").exists():
            if self.cancelled.is_set():
                return
            update("generating")
            hazard.generate_report(self.root, case, candidate, job, BUNDLE_SHA, case_sha, candidate_sha)
        expected = self.result_identity(job, case, candidate_sha, case_sha)
        if self.cancelled.is_set():
            return
        if not (job / "evaluation/receipt.json").exists():
            info.setdefault("report_completed_at", now())
            update("scoring")
        scoring.score_report(self.root, case, job)
        identity = self.score_identity(job, expected)
        if (job / "assessment.json").exists():
            if read(job / "assessment.json") != identity:
                raise ValueError(f"Saved assessment changed for {case}")
        else:
            save(job / "assessment.json", identity)
        if info.get("phase") != "scored":
            update("scored")

    def batch(self, candidate):
        current = self.round_dir(self.state["round"])
        sha = self.state["candidate_sha256"]
        if refine.version_hash(candidate) != sha:
            raise ValueError("Candidate contents changed before testing")
        evidence = verify_inputs(self.root)
        if evidence != read(self.run / "protocol.json")["evidence"]:
            raise ValueError("Task or evidence identity changed")
        pool = ThreadPoolExecutor(max_workers=4)
        failures = {}
        try:
            futures = {pool.submit(self.job, case, candidate, sha, evidence["cases"][case],
                                   current / "jobs"): case for case in CASES}
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    failures[futures[future]] = str(exc)
        except BaseException:
            self.stop()
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        if failures:
            raise RuntimeError(f"Unfinished jobs: {failures}")
        if refine.version_hash(candidate) != sha:
            raise ValueError("Candidate contents changed during testing")
        self.feedback(self.state["round"], sha)

    def feedback(self, number, sha):
        jobs = self.round_dir(number) / "jobs"
        cases = {}
        protocol = read(self.run / "protocol.json")
        for case in CASES:
            job = jobs / case
            identity = self.result_identity(job, case, sha, protocol["evidence"]["cases"][case])
            if read(job / "assessment.json") != self.score_identity(job, identity):
                raise ValueError(f"Assessment integrity mismatch: {case}")
            summary = read(job / "evaluation/summary.json")
            cases[case] = {"coverage": summary["reference_checklist_coverage"],
                           "independent_review": summary["independent_review"],
                           "items": summary["items"],
                           "report": (job / "delivery/reports/initial.md").relative_to(self.root).as_posix(),
                           "summary": (job / "evaluation/summary.json").relative_to(self.root).as_posix()}
        return {"round": number, "candidate_sha256": sha, "cases": cases}

    def next_round(self, **fields):
        self.checkpoint(round=self.state["round"] + 1, phase="propose", candidate_sha256=None, **fields)

    def finish_round(self, version, scores, **fields):
        space = publication.headroom(version, scores)
        blocked = publication.insufficient(space)
        fields.update(version=version, retained_scores=scores, headroom=space, insufficient_cases=blocked)
        if version == publication.TARGET:
            self.checkpoint(phase="finished", status="completed", **fields)
        elif blocked:
            self.checkpoint(phase="awaiting_rule_decision", status="headroom_exhausted", **fields)
        else:
            self.next_round(**fields)

    def advance(self):
        n = self.state["round"]
        current = self.round_dir(n)
        parent = self.root / "versions" / f"v{self.state['version']}"
        parent_sha = self.state["retained_sha256"]
        if refine.version_hash(parent) != parent_sha:
            raise ValueError("Retained version has changed")
        phase = self.state["phase"]
        if phase == "propose":
            feedback = {"retained": self.feedback(self.state["retained_round"], parent_sha),
                        "versions": self.state["version"], "recent_decisions": self.state["history"][-8:]}
            space = publication.headroom(self.state["version"], publication.totals(feedback["retained"]))
            if publication.insufficient(space):
                self.finish_round(self.state["version"], publication.totals(feedback["retained"]))
                return
            feedback.update(policy=publication.POLICY, headroom=space)
            for previous in reversed(self.state["history"]):
                if previous["round"] <= self.state["retained_round"]:
                    break
                if previous.get("candidate_sha256"):
                    feedback["previous_candidate"] = self.feedback(previous["round"], previous["candidate_sha256"])
                    break
            work = current / "work"
            if not work.exists():
                snapshot(parent, work, parent_sha)
            receipt = current / "proposal.json"
            if not receipt.exists():
                result = refine.propose(self.root, self.run, parent, work, feedback)
                refine.verify_skill_edits(parent, work)
                sha = refine.version_hash(work)
                save(receipt, {"parent_sha256": parent_sha, "candidate_sha256": sha, "proposal": result})
            data = read(receipt)
            sha = data["candidate_sha256"]
            if data["parent_sha256"] != parent_sha or refine.version_hash(work) != sha:
                raise ValueError("Proposal differs from saved version identity")
            changed = refine.verify_skill_edits(parent, work)
            if sha == parent_sha:
                entry = {"round": n, "publish": False, "reason": "No skill changes", "proposal": data["proposal"]}
                self.next_round(history=[*self.state["history"], entry])
            else:
                snapshot(work, current / "candidate", sha)
                (current / "skills.diff").write_text(publication.skill_diff(parent, work, changed), encoding="utf-8")
                self.checkpoint(phase="batch", candidate_sha256=sha)
        elif phase == "batch":
            candidate = current / "candidate" if n else parent
            if n:
                refine.verify_skill_edits(parent, candidate)
            self.batch(candidate)
            if n:
                self.checkpoint(phase="decide")
            else:
                self.finish_round(1, publication.totals(self.feedback(0, parent_sha)))
        elif phase == "decide":
            candidate = current / "candidate"
            sha = self.state["candidate_sha256"]
            refine.verify_skill_edits(parent, candidate)
            if refine.version_hash(candidate) != sha:
                raise ValueError("Candidate changed after scoring")
            feedback = {"retained": self.feedback(self.state["retained_round"], parent_sha),
                        "candidate": self.feedback(n, sha), "recent_decisions": self.state["history"][-8:]}
            version = self.state["version"]
            change = publication.comparison(feedback["retained"], feedback["candidate"])
            scores = publication.totals(feedback["candidate"])
            qualifies = publication.eligible(change)
            feedback.update(policy=publication.POLICY, parent_version=version, eligible=qualifies, comparison=change,
                            headroom_if_published=publication.headroom(version + 1, scores),
                            skill_diff=(current / "skills.diff").relative_to(self.root).as_posix())
            missing = [case for case, row in change.items() if row["gain"] < publication.STEP]
            path = current / "decision.json"
            if not path.exists():
                answer = refine.decide(self.root, self.run, parent, candidate, feedback)
                decision = {**answer, "agent_publish": answer["publish"], "publish": qualifies and answer["publish"],
                            "eligible": qualifies, "insufficient_gain_cases": missing, "round": n,
                            "parent_version": version, "parent_round": self.state["retained_round"], "parent_sha256": parent_sha,
                            "candidate_sha256": sha, "comparison": change, "skill_diff": feedback["skill_diff"],
                            "headroom_if_published": feedback["headroom_if_published"]}
                save(path, decision)
            decision = read(path)
            if (decision["candidate_sha256"] != sha or decision["parent_sha256"] != parent_sha
                    or decision["parent_version"] != version or decision["comparison"] != change
                    or type(decision["agent_publish"]) is not bool or decision["eligible"] is not qualifies
                    or decision["publish"] is not (qualifies and decision["agent_publish"])):
                raise ValueError("Saved decision does not match the evaluated candidate")
            entry = {key: value for key, value in decision.items() if key not in ("comparison", "headroom_if_published")}
            entry["score_changes"] = {case: {k: v for k, v in row.items() if k != "item_changes"}
                                      for case, row in change.items()}
            entry["decision"] = path.relative_to(self.root).as_posix()
            fields = {}
            if decision["publish"]:
                version += 1
                snapshot(candidate, self.root / "versions" / f"v{version}", sha)
                fields.update(retained_round=n, retained_sha256=sha)
                entry["version"] = version
            else:
                scores = publication.totals(feedback["retained"])
            self.finish_round(version, scores, history=[*self.state["history"], entry], **fields)
        else:
            raise ValueError(f"Unexpected phase {phase}")

    def stop(self):
        self.cancelled.set()
        for module in (hazard, scoring, refine):
            module.stop_active()

    def execute(self, resume):
        with single_writer(self.run):
            self.initialize(resume)
            if self.state["status"] in ("completed", "headroom_exhausted"):
                return self.state["status"]
            self.checkpoint(status="running", error=None)
            try:
                while self.state["status"] == "running":
                    self.advance()
                return self.state["status"]
            except KeyboardInterrupt:
                self.stop()
                self.state = read(self.state_file)
                if self.state["status"] in ("completed", "headroom_exhausted"):
                    return self.state["status"]
                self.checkpoint(status="paused")
                raise
            except Exception as exc:
                self.stop()
                self.state = read(self.state_file)
                if self.state["status"] in ("completed", "headroom_exhausted"):
                    return self.state["status"]
                self.checkpoint(status="interrupted", error=str(exc))
                raise

    def status(self):
        if not self.state_file.exists():
            return {"status": "not_started", "target_version": publication.TARGET}
        state = read(self.state_file)
        active = writer_active(self.run)
        protocol = read(self.run / "protocol.json")
        result = {**state, "active": active, "sampling": protocol["sampling"], "evidence": protocol["evidence"]}
        if not active and state["status"] == "running":
            result["status"] = "interrupted"
        def job_status(n, case):
            job = self.round_dir(n) / "jobs" / case
            info = read(job / "progress.json") if (job / "progress.json").exists() else {"phase": "pending"}
            if (job / "evaluation/summary.json").exists() and (job / "assessment.json").exists():
                summary = read(job / "evaluation/summary.json")
                info.update(coverage=summary["reference_checklist_coverage"], review=summary["independent_review"])
            return info
        result["jobs"] = {case: job_status(state["round"], case) for case in CASES}
        result["last_decision"] = state["history"][-1] if state["history"] else None
        result["baseline"] = {case: job_status(0, case) for case in CASES}
        return result
