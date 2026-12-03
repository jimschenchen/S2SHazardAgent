"""Run a private, retrieval-disabled Codex session for a single report stage."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

from inputs import digest

MODEL = "gpt-6.2-sol"
TIMEOUT = 3600
_processes = set()
_guard = threading.RLock()
_stopping = threading.Event()


class Interrupted(RuntimeError):
    """The experiment supervisor requested a clean interruption."""


class TransportFailure(RuntimeError):
    """A model turn did not reach successful technical completion."""


def _signal_group(process, sig):
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


def stop_active():
    """Prevent new turns and stop all outstanding report process groups."""
    _stopping.set()
    with _guard:
        pending = tuple(_processes)
    for process in pending:
        _signal_group(process, signal.SIGTERM)
    for process in pending:
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        _signal_group(process, signal.SIGKILL)


def _launch(command, *, input_bytes=None, timeout, **kwargs):
    with _guard:
        if _stopping.is_set():
            raise Interrupted("Report generation interrupted")
        process = subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True, **kwargs)
        _processes.add(process)
    try:
        try:
            stdout, stderr = process.communicate(input=input_bytes, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise TransportFailure(f"Codex call exceeded {timeout} seconds") from exc
        if _stopping.is_set():
            raise Interrupted("Report generation interrupted")
        return process.returncode, stdout, stderr
    finally:
        _signal_group(process, signal.SIGKILL)
        process.wait()
        with _guard:
            _processes.discard(process)


def settings(root):
    requested = os.environ.get("SYSTEM_ALPHA_V2_CODEX") or os.environ.get("CODEX_BIN") or "codex"
    executable = shutil.which(requested)
    if not executable:
        raise RuntimeError("Codex CLI is unavailable")
    binary = Path(executable).resolve(strict=True)
    home = os.environ.get("SYSTEM_ALPHA_V2_AUTH_HOME") or os.environ.get("CODEX_HOME") or Path.home() / ".codex"
    credentials = (Path(home).expanduser() / "auth.json").resolve(strict=True)
    runtime = {"model": MODEL, "reasoning_effort": "high", "service_tier": "priority",
               "tools": {}, "retrieval_enabled": False,
               "cli_sha256": digest(binary), "model_catalog_sha256": digest(root / "model-catalog.json"),
               "transport_sha256": digest(Path(__file__))}
    return binary, credentials, runtime


CONFIG = '''model = "gpt-6.2-sol"
model_reasoning_effort = "high"
service_tier = "priority"
model_catalog_json = {catalog}
cli_auth_credentials_store = "file"
approval_policy = "never"
allow_login_shell = false
web_search = "disabled"
default_permissions = "alpha-hazard"
suppress_unstable_features_warning = true

[permissions.alpha-hazard.filesystem]
":minimal" = "read"
{access}

[permissions.alpha-hazard.filesystem.":workspace_roots"]
"." = "read"
"output" = "write"
"scratch" = "write"

[permissions.alpha-hazard.network]
enabled = false

[features]
memories = false
multi_agent_v2 = false
plugins = false
apps = false
hooks = false
browser_use = false
computer_use = false
image_generation = false
shell_snapshot = false
skip_host_skill_discovery = true

[agents]
enabled = false

[skills.bundled]
enabled = false

[shell_environment_policy]
inherit = "none"

[shell_environment_policy.set]
PATH = {path}
TMPDIR = {scratch}
PYTHONDONTWRITEBYTECODE = "1"
PYTHONNOUSERSITE = "1"
'''


@contextmanager
def environment(root, job, candidate, credentials, workspace):
    # Keep the settings, real credentials, task rubrics and other jobs outside
    # the model-visible workspace. Analysis and Draft each get a fresh home.
    with TemporaryDirectory(prefix="alpha-v2-hazard-home-") as temp:
        private = Path(temp).resolve()
        codex, home = private / "codex", private / "home"
        for directory in (codex, home):
            directory.mkdir(mode=0o700)
        auth = codex / "auth.json"
        auth.touch(mode=0o600)
        shutil.copyfile(credentials, auth)
        denied = {private, root, job, candidate, credentials, Path.home().resolve()}
        denied = {p for p in denied if not workspace.is_relative_to(p)}
        python = Path(sys.executable).resolve()
        readable = {Path(sys.base_prefix).resolve(), python.parent, Path(sys.executable).absolute().parent}
        access = {**{p: "read" for p in readable}, **{p: "deny" for p in denied}}
        policy = "\n".join(f"{json.dumps(str(p))} = {json.dumps(permission)}"
                           for p, permission in sorted(access.items()))
        path = os.pathsep.join(dict.fromkeys([str(python.parent), str(Path(sys.executable).absolute().parent),
                                             "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
        (codex / "config.toml").write_text(CONFIG.format(
            catalog=json.dumps(str(root / "model-catalog.json")), access=policy,
            path=json.dumps(path), scratch=json.dumps(str(workspace / "scratch"))), encoding="utf-8")
        env = {"PATH": path, "HOME": str(home), "CODEX_HOME": str(codex), "TMPDIR": str(workspace / "scratch"),
               "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}
        yield env, auth


PROBE = """
set -eu
test -r inputs/task.md
for protected in "$@"; do
    if cat "$protected" >/dev/null 2>&1; then exit 1; fi
done
if (printf x >>inputs/task.md) 2>/dev/null; then exit 1; fi
if (printf x >.unwanted) 2>/dev/null; then exit 1; fi
printf x >scratch/.probe
rm scratch/.probe
"""


def turn(root, job, candidate, transport, workspace, audit, prompt):
    binary, credentials, identity = transport
    if digest(binary) != identity["cli_sha256"]:
        raise ValueError("Bound Codex executable changed")
    with environment(root, job, candidate, credentials, workspace) as (env, auth):
        check = [str(binary), "sandbox", "-P", "alpha-hazard", "-C", str(workspace), "--", "/bin/sh",
                 "-c", PROBE, "probe", str(credentials), str(auth), str(root / "inputs.py")]
        status, _, err = _launch(check, cwd=workspace, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=30)
        if status:
            raise RuntimeError(f"Report sandbox preflight failed: {err.decode(errors='replace')[-800:]}")
        command = [str(binary), "exec", "--ephemeral", "--strict-config", "--ignore-rules",
                   "--skip-git-repo-check", "--color", "never", "--json", "-C", str(workspace),
                   "-o", str(audit / "final.md"), "-"]
        with (audit / "events.jsonl").open("wb") as events, (audit / "stderr.log").open("wb") as errors:
            status, _, _ = _launch(command, input_bytes=prompt.encode(), cwd=workspace, env=env,
                                   stdout=events, stderr=errors, timeout=TIMEOUT)
        if status:
            raise TransportFailure(f"Report model exited with status {status}")
        try:
            with (audit / "events.jsonl").open(encoding="utf-8") as events:
                completions = [row for row in map(json.loads, events) if row.get("type") == "turn.completed"]
        except (UnicodeError, ValueError, AttributeError) as exc:
            raise TransportFailure("Codex returned a malformed event stream") from exc
        if len(completions) != 1:
            raise TransportFailure("Codex turn did not record one completion")
        return completions[0].get("usage")
