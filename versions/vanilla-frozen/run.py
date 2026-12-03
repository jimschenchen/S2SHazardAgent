"""Run or resume exactly one four-case frozen-evidence control, without skills."""
from pathlib import Path
import json
import os
import shutil
import signal
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import hazard
import hazard_transport
from experiment import CASES, Experiment, digest, now, read, save, single_writer
from inputs import verify_inputs
from refine import version_hash

CONTROL = ROOT / "runs/controls/vanilla-frozen"
SKILL_INSTRUCTION = "Select any useful skills from .agents/skills/. "
# Existing controls started with the same generation protocol before offline inspection was added.
ORIGINAL_RUNNER_SHA = "940ea6bbd15b74c907c471e69ece0164ca3cb5a292c46ce514ce0841cafccede"


def control_snapshot(source, destination):
    with TemporaryDirectory(dir=CONTROL) as scratch:
        prepared = Path(scratch) / "candidate"
        shutil.copytree(source / "prompts", prepared / "prompts")
        shutil.copytree(source / "runtime", prepared / "runtime")
        analysis = prepared / "prompts/analysis.md"
        text = analysis.read_text()
        if text.count("which skills and analytical methods") != 1:
            raise ValueError("Unexpected seed prompt")
        analysis.write_text(text.replace("which skills and analytical methods", "which analytical methods"))
        identity = version_hash(prepared)
        if destination.exists():
            if version_hash(destination) != identity:
                raise ValueError("Saved control snapshot differs from the expected skill-free input")
        else:
            os.replace(prepared, destination)
        return identity


def control_turn(root, job, candidate, transport, workspace, audit, prompt):
    guide = workspace / "AGENTS.md"
    original = guide.read_text()
    if original.count(SKILL_INSTRUCTION) != 1:
        raise ValueError("Unexpected workspace instructions")
    guide.write_text(original.replace(SKILL_INSTRUCTION, ""))
    pack = workspace / ".agents"
    if (pack / "catalog.json").exists() or (pack / "skills").exists() or any(workspace.rglob("SKILL.md")):
        raise ValueError("Control workspace contains a skill")
    save(audit / "control.json", {"skill_files": 0, "skill_catalog": False, "retrieval_enabled": False,
                                "workspace_instructions": guide.read_text(), "prompt": prompt})
    return hazard_transport.turn(root, job, candidate, transport, workspace, audit, prompt)


def recorded_runtime(ex, protocol):
    runtime = protocol["runtime"]
    if (runtime["model_catalog_sha256"] != digest(ROOT / "model-catalog.json")
            or runtime["transport_sha256"] != digest(Path(hazard_transport.__file__))):
        raise ValueError("Saved control runtime differs from the packaged implementation")
    for case in CASES:
        job = ex.round_dir(0) / "jobs" / case
        lock = job / "run.lock.json"
        if (read(lock)["runtime"] != runtime
                or read(job / "checkpoints/analysis/receipt.json")["plan_sha256"] != digest(lock)):
            raise ValueError(f"Saved control runtime differs from the generation receipt for {case}")
    return runtime


def main():
    ex = Experiment(ROOT)
    ex.run = CONTROL
    ex.state_file = CONTROL / "state.json"
    with single_writer(CONTROL):
        candidate = CONTROL / "candidate"
        identity = control_snapshot(ROOT / "versions/v1", candidate)
        frozen = verify_inputs(ROOT)
        ex.state = read(ex.state_file) if ex.state_file.exists() else {"round": 0, "candidate_sha256": identity}
        if ex.state["candidate_sha256"] != identity:
            raise ValueError("Candidate identity mismatch")
        path = CONTROL / "protocol.json"
        stored = read(path) if path.exists() else {}
        completed = ex.state.get("status") == "completed"
        runtime = recorded_runtime(ex, stored) if completed else hazard_transport.settings(ROOT)[2]
        runner = digest(Path(__file__))
        if stored.get("runner_sha256") == ORIGINAL_RUNNER_SHA:
            runner = ORIGINAL_RUNNER_SHA
        protocol = {"arm": "frozen-vanilla", "evidence": frozen, "candidate_sha256": identity,
                    "runtime": runtime, "runner_sha256": runner,
                    "hazard_sha256": digest(Path(hazard.__file__)),
                    "scorer_sha256": digest(ROOT / "evaluation/scoring.py"),
                    "sampling": {"strategy": "save-time", "samples_per_task": 1, "jobs": 4}}
        if path.exists() and stored != protocol:
            raise ValueError("Existing control has different inputs or runtime")
        if not path.exists():
            save(path, protocol)
        if not completed:
            ex.checkpoint(status="running", started_at=ex.state.get("started_at", now()))
            try:
                with patch.object(hazard, "turn", control_turn):
                    ex.batch(candidate)
            except BaseException:
                ex.stop()
                ex.checkpoint(status="interrupted")
                raise
        feedback = ex.feedback(0, identity)
        scores = {}
        for case in CASES:
            row = feedback["cases"][case]
            scores[case] = {"points": row["coverage"]["points"], "maximum": row["coverage"]["items"],
                            "review": row["independent_review"]["verdict"], "report": row["report"],
                            "assessment": row["summary"]}
        summary = {"arm": protocol["arm"], "evidence_sha256": frozen["sha256"], "scores": scores,
                   "total": sum(x["points"] for x in scores.values()), "maximum": sum(x["maximum"] for x in scores.values())}
        summary_file = CONTROL / "summary.json"
        if completed and summary_file.exists():
            if read(summary_file) != summary:
                raise ValueError("Stored control summary differs from the verified report scores")
        else:
            save(summary_file, summary)
        if not completed:
            ex.checkpoint(status="completed", completed_at=now())
        print(json.dumps(summary, ensure_ascii=False, indent=2))


def interrupt(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main()
