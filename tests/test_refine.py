import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import refine


DOUBLE = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
assert "project_doc_max_bytes=0" in args
cwd = Path(args[args.index("-C")+1]); assert cwd == Path.cwd()
schema = json.loads(Path(args[args.index("--output-schema")+1]).read_text())
phase = "decide" if "publish" in schema["properties"] else "propose"
prompt = sys.stdin.read()
assert f"Phase: {phase}" in prompt
requested = args[-2] if "resume" in args else None
log = Path(os.environ["REFINE_TEST_TRACE"])
entries = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
with log.open("a") as stream: print(json.dumps({"phase": phase, "resume": requested}), file=stream)
if requested and os.environ.get("REFINE_TEST_MISSING"):
    print("No rollout found for the given session ID", file=sys.stderr)
    sys.exit(1)
session = requested or f"thread-{len(entries) + 1}"
print(json.dumps({"type": "thread.started", "thread_id": session}))
if phase == "propose":
    target = cwd / "skills/report/references/method/observations.md"
    target.parent.mkdir(parents=True)
    target.parent.chmod(0o750)
    target.write_text("Check the date and scope of each observation.")
    answer = {"reason": "Clarify time-sensitive evidence."}
else:
    answer = {"publish": False, "reason": "The reports leave a material uncertainty."}
Path(args[args.index("-o")+1]).write_text(json.dumps(answer))
print(json.dumps({"type":"turn.completed"}))
'''


class RefineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "package"
        self.run = self.root / "runs" / "experiment"
        self.parent = self.root / "versions" / "v1"
        self.work = self.run / "rounds" / "01" / "work"
        (self.parent / "skills/report").mkdir(parents=True)
        (self.parent / "skills/report/SKILL.md").write_text("Record the evidence.")
        (self.parent / "fixed.txt").write_text("fixed")
        self.work.parent.mkdir(parents=True)
        shutil.copytree(self.parent, self.work)
        (self.root / "refiner").mkdir()
        shutil.copyfile(Path(refine.__file__).parent / "refiner/PROMPT.md", self.root / "refiner/PROMPT.md")
        self.binary = self.root.parent / "codex-double"
        self.binary.write_text(DOUBLE)
        self.binary.chmod(0o700)
        self.trace = self.root.parent / "trace"
        self.env = {"SYSTEM_ALPHA_V2_CODEX": str(self.binary), "REFINE_TEST_TRACE": str(self.trace)}
        self.feedback = {"cases": {name: {} for name in ("coffee", "corumba", "jurua", "juiz-de-fora")}}

    def test_proposal_resume_and_portable_decision(self):
        with patch.dict(os.environ, self.env):
            answer = refine.propose(self.root, self.run, self.parent, self.work, self.feedback)
            self.assertEqual(answer["changed"], ["skills/report/references/method/observations.md"])
            self.assertEqual(refine.version_hash(self.work), answer["candidate_hash"])
            shutil.rmtree(self.work)
            shutil.copytree(self.parent, self.work)
            self.assertEqual(refine.propose(self.root, self.run, self.parent, self.work, self.feedback), answer)
            result = refine.decide(self.root, self.run, self.parent, self.work, self.feedback)
            self.assertIs(result["publish"], False)
            self.assertEqual(refine.decide(self.root, self.run, self.parent, self.work, self.feedback), result)
            relocated = self.root.parent / "copied"
            shutil.copytree(self.root, relocated)
            refine.decide(relocated, relocated / self.run.relative_to(self.root),
                          relocated / self.parent.relative_to(self.root), relocated / self.work.relative_to(self.root),
                          {"follow_up": True, **self.feedback})
        calls = [json.loads(line) for line in self.trace.read_text().splitlines()]
        self.assertEqual([c["resume"] for c in calls], [None, "thread-1", None])
        saved = json.loads((relocated / self.run.relative_to(self.root) / "refiner/session.json").read_text())
        self.assertEqual(saved["predecessor"], "thread-1")

    def test_missing_local_transcript(self):
        with patch.dict(os.environ, self.env):
            refine.propose(self.root, self.run, self.parent, self.work, self.feedback)
            with patch.dict(os.environ, {"REFINE_TEST_MISSING": "1"}):
                refine.decide(self.root, self.run, self.parent, self.work, self.feedback)
        calls = [json.loads(line) for line in self.trace.read_text().splitlines()]
        self.assertEqual([c["resume"] for c in calls], [None, "thread-1", None])

    def test_edit_boundary(self):
        baseline = refine.version_hash(self.parent)
        self.assertEqual(refine.version_hash(self.work), baseline)
        for invalid in ("fixed.txt", "skills/report/script.py", "skills/report/references/run.py"):
            with self.subTest(invalid):
                file = self.work / invalid
                file.parent.mkdir(parents=True, exist_ok=True)
                saved = file.read_bytes() if file.is_file() else None
                file.write_text("edited")
                with self.assertRaises(ValueError):
                    refine.verify_skill_edits(self.parent, self.work)
                if saved is None:
                    file.unlink()
                else:
                    file.write_bytes(saved)
        path = self.work / "skills/report/SKILL.md"
        path.unlink()
        with self.assertRaises(ValueError):
            refine.verify_skill_edits(self.parent, self.work)
        path.symlink_to(self.parent / "fixed.txt")
        with self.assertRaises(ValueError):
            refine.version_hash(self.work)
        path.unlink()
        os.link(self.parent / "fixed.txt", path)
        with self.assertRaises(ValueError):
            refine.version_hash(self.work)
        path.unlink()
        shutil.copy2(self.parent / "skills/report/SKILL.md", path)
        new = self.work / "skills/another/references"
        new.mkdir(parents=True)
        (new / "details.md").write_text("New guidance")
        with self.assertRaisesRegex(ValueError, "new skill"):
            refine.verify_skill_edits(self.parent, self.work)
        (new.parent / "SKILL.md").write_text("Read the reference.")
        # Remove empty directory created by the earlier negative test.
        (self.work / "skills/report/references").rmdir()
        self.assertEqual(len(refine.verify_skill_edits(self.parent, self.work)), 2)
        (self.work / "fixed.txt").chmod(0o700)
        with self.assertRaises(ValueError):
            refine.verify_skill_edits(self.parent, self.work)
        self.assertNotEqual(refine.version_hash(self.work), baseline)
