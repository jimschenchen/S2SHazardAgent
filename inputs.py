"""Verify the shipped historical task definitions and byte-pinned evidence package."""
from hashlib import sha256
import json
from pathlib import Path
import stat

EVIDENCE_SHA = "25cb93aa021475eabbd3de8f9d35c05b6e1b4ad1972fc6b91f714cb65ef482ab"
TASKS_SHA = "50ceda1328b503841b69db9ab510d8d0bf72447eb991a16c807cb2273919b6db"


def digest(path):
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError(f"Input must be an ordinary file: {path}")
    return sha256(path.read_bytes()).hexdigest()


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Expected an input directory: {root}")
    return {path.relative_to(root).as_posix(): digest(path) for path in root.rglob("*")
            if not stat.S_ISDIR(path.lstat().st_mode)}


def check(value, message):
    if not value:
        raise ValueError(message)


def verify_inputs(root):
    """Return the immutable source identities after checking all four cases."""
    root = Path(root)
    evidence = root / "evidence"
    actual = inventory(evidence)
    check(actual.get("manifest.json") == EVIDENCE_SHA, "Frozen source manifest changed")
    global_manifest = json.loads((evidence / "manifest.json").read_bytes())
    expected = {"manifest.json": EVIDENCE_SHA}
    tasks = inventory(root / "tasks")
    tasks.pop("README.md", None)  # Packaging index, outside the original four task snapshots.
    canonical = json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()
    check(sha256(canonical).hexdigest() == TASKS_SHA, "Task prompt, rubric or task inventory changed")
    for case, case_hash in global_manifest["cases"].items():
        name = f"{case}/manifest.json"
        check(actual.get(name) == case_hash, f"Changed frozen case manifest: {case}")
        expected[name] = case_hash
        manifest = json.loads((evidence / name).read_bytes())
        task = json.loads((root / "tasks" / case / "task.json").read_bytes())
        check(manifest["case"] == case and all(manifest[k] == task[k] for k in ("task_id", "task_version", "cutoff_utc"))
              and tasks[f"{case}/task.md"] == manifest["task_sha256"] == task["prompt_sha256"],
              f"Mismatched frozen task: {case}")
        upstream = {}
        for number, stage in enumerate(("scope", "evidence"), 1):
            prefix = f"{case}/{number:02d}-{stage}"
            name = f"{prefix}/commit.json"
            commit_hash = manifest["commits"][stage]
            check(actual.get(name) == commit_hash, f"Changed frozen commit: {case}/{stage}")
            expected[name] = commit_hash
            commit = json.loads((evidence / name).read_bytes())
            check(commit["stage"] == stage and commit["upstream"] == upstream
                  and commit["run_lock_sha256"] == manifest["source_run_lock_sha256"],
                  f"Mismatched source lineage: {case}/{stage}")
            expected[f"{prefix}/result.json"] = commit["result_sha256"]
            expected.update({f"{prefix}/files/{k}": v for k, v in commit["files"].items()})
            upstream[stage] = commit_hash
    check(actual == expected, "Frozen inputs differ from the pinned inventory")
    return {**global_manifest, "sha256": EVIDENCE_SHA, "tasks_sha256": TASKS_SHA}
