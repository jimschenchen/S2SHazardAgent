"""Autonomous Refine Agent turns and the experiment's immutable skill-edit boundary."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import uuid

_ACTIVE = None
SKILL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SESSION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,149}")


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _save(path, obj):
    temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    temporary.write_text(_json(obj) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _load(path):
    return json.loads(path.read_bytes())


def _inventory(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Expected an ordinary Agent directory: {root}")
    entries = {}
    for path in sorted(root.rglob("*")):
        metadata = path.lstat()
        name = path.relative_to(root).as_posix()
        mode = stat.S_IMODE(metadata.st_mode)
        if stat.S_ISDIR(metadata.st_mode):
            entries[name] = ("dir", mode, None)
        elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
            entries[name] = ("file", mode, sha256(path.read_bytes()).hexdigest())
        else:
            raise ValueError(f"Expected an independent ordinary Agent file or directory: {name}")
    return entries


def version_hash(path: Path) -> str:
    """Hash the same paths, contents and permissions after a directory is copied."""
    return sha256(_json(_inventory(path)).encode()).hexdigest()


def _editable(name):
    parts = Path(name).parts
    if len(parts) < 3 or parts[0] != "skills" or not SKILL.fullmatch(parts[1]):
        return False
    if parts[2:] == ("SKILL.md",):
        return True
    return (len(parts) >= 4 and parts[2] == "references" and parts[-1].endswith(".md")
            and all(not part.startswith(".") for part in parts[3:]))


def verify_skill_edits(parent: Path, candidate: Path) -> list[str]:
    """Enforce an additions/modifications-only skill documentation experiment."""
    before = _inventory(parent)
    after = _inventory(candidate)
    deleted = sorted(before.keys() - after.keys())
    if deleted:
        raise ValueError(f"Candidate deleted a parent path: {deleted[0]}")
    changes = []
    added_dirs = set()
    for name, entry in after.items():
        if before.get(name) == entry:
            continue
        if name not in before and entry[0] == "dir":
            added_dirs.add(Path(name))
            continue
        if (entry[0] != "file" or not _editable(name)
                or (name in before and before[name][:2] != entry[:2])
                or (name not in before and entry[1] & 0o7111)):
            raise ValueError(f"Edit outside the permitted skill documentation: {name}")
        (candidate / name).read_text(encoding="utf-8")
        changes.append(name)
    for name in changes:
        skill = Path(name).parts[1]
        if f"skills/{skill}/SKILL.md" not in after:
            raise ValueError(f"A new skill requires a SKILL.md: {skill}")
    used_dirs = {directory for path in changes for directory in Path(path).parents}
    if added_dirs - used_dirs:
        raise ValueError(f"Unexpected new directory: {min(added_dirs - used_dirs)}")
    return sorted(changes)


def stop_active():
    process = _ACTIVE
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    except ProcessLookupError:
        pass


def _permissions(root, run, parent, cwd, editing, auth_home, notes):
    paths = {":minimal": "read", str(Path.home().resolve()): "deny",
             str(run): "read", str(parent): "read", str(cwd): "read",
             str(root / "evidence"): "read", str(root / "tasks"): "read", str(auth_home): "deny", str(notes): "write"}
    if editing:
        paths[str(cwd / "skills")] = "write"
    table = "{" + ",".join(f"{json.dumps(k)}={json.dumps(v)}" for k, v in paths.items()) + "}"
    options = {
        # The Refine prompt is supplied explicitly. Its sandbox excludes host project instructions.
        "project_doc_max_bytes": "0",
        "default_permissions": '"refine"', "permissions.refine.filesystem": table,
        "permissions.refine.network.enabled": "false", "approval_policy": '"never"',
        "web_search": '"disabled"', "shell_environment_policy.inherit": '"none"',
        "features.skip_host_skill_discovery": "true", "skills.bundled.enabled": "false",
        "features.plugins": "false", "features.apps": "false", "features.hooks": "false",
        "features.browser_use": "false", "features.computer_use": "false",
        "features.multi_agent_v2": "false", "agents.enabled": "false", "features.memories": "false",
        "model_reasoning_effort": '"high"', "service_tier": '"priority"',
    }
    return [a for key, value in options.items() for a in ("-c", f"{key}={value}")]


def _invoke(root, run, parent, cwd, attempt, phase, prompt, session):
    global _ACTIVE
    binary = shutil.which(os.environ.get("SYSTEM_ALPHA_V2_CODEX") or os.environ.get("CODEX_BIN") or "codex")
    if not binary:
        raise ValueError("The Refine Agent requires Codex on PATH or CODEX_BIN.")
    fields = {"reason": {"type": "string"}}
    if phase == "decide":
        fields["publish"] = {"type": "boolean"}
    schema = attempt / "schema.json"
    _save(schema, {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False})
    result = attempt / "answer.json"
    auth_home = Path(os.environ.get("SYSTEM_ALPHA_V2_AUTH_HOME") or os.environ.get("CODEX_HOME")
                     or Path.home() / ".codex").expanduser().resolve()
    permissions = _permissions(root, run, parent, cwd, phase == "propose", auth_home, attempt.parent / "notes")
    command = [binary, "-C", str(cwd), *permissions, "exec"]
    if session:
        command += ["resume"]
    command += ["--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--json",
                "--model", "gpt-6.2-astra", "--output-schema", str(schema), "-o", str(result)]
    if session:
        command.append(session)
    command.append("-")
    events_path, errors_path = attempt / "events.jsonl", attempt / "stderr.log"
    with events_path.open("wb") as events, errors_path.open("wb") as errors:
        try:
            environment = {**os.environ, "CODEX_HOME": str(auth_home)}
            environment.pop("SYSTEM_ALPHA_TOOL_BRIDGE", None)
            _ACTIVE = subprocess.Popen(command, cwd=cwd, env=environment, stdin=subprocess.PIPE,
                                       stdout=events, stderr=errors, start_new_session=True)
            _ACTIVE.communicate(prompt.encode("utf-8"))
            code = _ACTIVE.returncode
        finally:
            stop_active()
            _ACTIVE = None
    if code:
        message = errors_path.read_text(errors="replace")[-3000:]
        events_tail = events_path.read_bytes()[-3000:].decode("utf-8", "replace")
        details = message + "\n" + events_tail
        if session and re.search(r"(?i)(?:no rollout found|(?:session|thread|rollout)[^\n]{0,180}"
                                 r"(?:not found|does not exist|could not be found)|"
                                 r"(?:could not find|failed to find|cannot find|unable to find)[^\n]{0,80}(?:session|thread|rollout))", details):
            raise MissingSession(details)
        raise RuntimeError(f"Refine Agent {phase} exited with code {code}. See {attempt}. {message[-400:]}")
    with events_path.open(encoding="utf-8") as stream:
        events = [json.loads(line) for line in stream if line.strip()]
    threads = {e.get("thread_id") for e in events if e.get("type") == "thread.started"}
    if (len(threads) != 1 or not isinstance(next(iter(threads)), str)
            or not SESSION.fullmatch(next(iter(threads)))
            or not any(e.get("type") == "turn.completed" for e in events)
            or any(e.get("type") == "turn.failed" for e in events)):
        raise ValueError(f"Refine Agent did not complete an identifiable turn: {attempt}")
    answer = _load(result)
    if (not isinstance(answer, dict) or set(answer) != set(fields)
            or not isinstance(answer["reason"], str) or not answer["reason"].strip()
            or (phase == "decide" and type(answer["publish"]) is not bool)):
        raise ValueError(f"Invalid Refine Agent {phase} response: {result}")
    return threads.pop(), answer


class MissingSession(RuntimeError):
    """The original Codex transcript is unavailable on this host."""


def _turn(root, run, parent, candidate, phase, feedback, turn_dir):
    state_dir = run / "refiner"
    session_file = state_dir / "session.json"
    saved = _load(session_file) if session_file.exists() else {}
    # A copied state tree must not advance a session still owned by another copy.
    location = sha256(str(run).encode()).hexdigest()
    previous = saved.get("session_id")
    if previous is not None and (not isinstance(previous, str) or not SESSION.fullmatch(previous)):
        raise ValueError("Invalid saved Refine Agent session identifier.")
    session = previous if saved.get("location") == location else None
    notes = turn_dir / "notes"
    notes.mkdir(exist_ok=True)
    guide = (root / "refiner" / "PROMPT.md").read_text(encoding="utf-8")
    prompt = (guide + f"\n\nPhase: {phase}\nExperiment package: {root}\nRun directory: {run}\nRetained Agent: {parent}\n"
              + f"Candidate directory (working directory): {candidate}\nOptional turn notes: {notes}\n"
              + "Resolve relative assessment/report paths from the experiment package root.\n"
              + "Feedback and experiment history:\n" + _json(feedback))
    while True:
        attempt = turn_dir / f"attempt-{uuid.uuid4().hex}"
        attempt.mkdir()
        try:
            thread, answer = _invoke(root, run, parent, candidate, attempt, phase, prompt, session)
        except MissingSession:
            if session is None:
                raise
            session = None
            continue
        successor = previous if previous and previous != thread else saved.get("predecessor")
        _save(session_file, {"session_id": thread, "location": location, "predecessor": successor})
        _save(attempt / "completed.json", {"session_id": thread, "continued": session, "predecessor": successor})
        return answer


def _turn_dir(run, phase, parent_hash, candidate_hash, feedback):
    identity = sha256(_json([phase, parent_hash, candidate_hash, feedback]).encode()).hexdigest()
    folder = run / "refiner" / "turns" / identity
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _workspace(run, snapshot):
    # Codex resumes the same working directory across turns. The controller holds
    # the run lock while we replace this disposable copy with the correct version.
    cwd = run / "refiner" / "workspace"
    if cwd.exists():
        shutil.rmtree(cwd)
    shutil.copytree(snapshot, cwd)
    return cwd


def propose(root, run, parent, work, feedback):
    root, run, parent, work = (Path(p).resolve(strict=True) for p in (root, run, parent, work))
    if work == parent or parent.is_relative_to(work) or not work.is_relative_to(run):
        raise ValueError("Use a separate writable candidate copy inside this experiment.")
    parent_hash = version_hash(parent)
    folder = _turn_dir(run, "propose", parent_hash, None, feedback)
    receipt = folder / "proposal.json"
    if not receipt.exists():
        candidate = _workspace(run, parent)
        answer = _turn(root, run, parent, candidate, "propose", feedback, folder)
        changed = verify_skill_edits(parent, candidate)
        if version_hash(parent) != parent_hash:
            raise ValueError("The retained version changed during refinement.")
        directories = {}
        for name in changed:
            target = folder / "documents" / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(candidate / name, target)
            for directory in Path(name).parents:
                if not (parent / directory).exists():
                    directories[directory.as_posix()] = stat.S_IMODE((candidate / directory).stat().st_mode)
        _save(receipt, {**answer, "changed": changed, "directories": directories,
                        "candidate_hash": version_hash(candidate)})
    proposal = _load(receipt)
    if version_hash(work) == proposal["candidate_hash"]:
        return proposal
    # On retry, the controller's working copy may already contain some of the same edits.
    changes = proposal["changed"]
    directories = proposal["directories"]
    if (not all(_editable(name) for name in changes)
            or not set(directories) <= {str(path) for name in changes for path in Path(name).parents
                                        if path != Path(".") and not (parent / path).exists()}):
        raise ValueError("Saved proposal contains invalid paths.")
    before, partial = _inventory(parent), _inventory(work)
    if (before.keys() - partial.keys() or any(before.get(name) != entry
            and name not in changes and name not in directories for name, entry in partial.items())):
        raise ValueError("The working copy contains edits outside this proposal.")
    for name in changes:
        source = folder / "documents" / name
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for name, mode in proposal["directories"].items():
        (work / name).chmod(mode)
    verify_skill_edits(parent, work)
    if version_hash(work) != proposal["candidate_hash"]:
        raise ValueError("The restored proposal differs from its recorded candidate hash.")
    return proposal


def decide(root, run, parent, candidate, feedback):
    root, run, parent, candidate = (Path(p).resolve(strict=True) for p in (root, run, parent, candidate))
    verify_skill_edits(parent, candidate)
    parent_hash, candidate_hash = version_hash(parent), version_hash(candidate)
    folder = _turn_dir(run, "decide", parent_hash, candidate_hash, feedback)
    receipt = folder / "decision.json"
    if not receipt.exists():
        cwd = _workspace(run, candidate)
        answer = _turn(root, run, parent, cwd, "decide", feedback, folder)
        if (version_hash(parent) != parent_hash or version_hash(candidate) != candidate_hash
                or version_hash(cwd) != candidate_hash):
            raise ValueError("The versions changed during the publication decision.")
        _save(receipt, answer)
    return _load(receipt)
