import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from inputs import digest, verify_inputs
from evaluation.scoring import score_report, task_inputs


# Structured-response emulator for isolated CLI tests. It never uses a provider.
FAKE_GRADER = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if '--version' in sys.argv:
    print('test-grader')
    raise SystemExit()
room = Path.cwd()
assert set(p.name for p in room.iterdir()) == {'task.md','case.md','original.md','protocol.md','package'}
assert not (room/'package'/'review.json').exists()
assert not list(room.rglob('auth.json'))
assert Path(os.environ['CODEX_HOME']).joinpath('auth.json').is_file()
assert 'SYSTEM_ALPHA_AUTH_HOME' not in os.environ
schema = json.loads(Path(sys.argv[sys.argv.index('--output-schema')+1]).read_text())
ids = schema['properties']['items']['items']['properties']['id']['enum']
report = room/'package/reports/initial.md'
prompt = sys.stdin.read()
if 'technical failure' in report.read_text():
    print('private-diagnostic-fixture',file=sys.stderr)
    sys.exit(3)
was_malformed = 'malformed' in report.read_text()
if was_malformed and 'resume' not in sys.argv:
    answer = {'items': [],'review':{'verdict':'block','reason':'Fixture finding.'}}
else:
    assert ('resume' in sys.argv) == was_malformed
    answer = {'items':[{'id':item,'score':0.5,'reason':'Fixture partial coverage.',
                        'references':[{'path':'reports/initial.md','start':1,'end':1}]} for item in ids],
              'review':{'verdict':'block','reason':'Independent finding.'}}
Path(sys.argv[sys.argv.index('-o')+1]).write_text(json.dumps(answer))
print(json.dumps({'type':'thread.started','thread_id':'fixture-independent-grader'}))
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':123}}))
"""


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scratch = Path(tmp.name)
        self.job = self.scratch / "job"
        self.case = "jurua"
        self.pin = verify_inputs(ROOT)
        self.binary = self.scratch / "fake-codex"
        self.binary.write_text(FAKE_GRADER)
        self.binary.chmod(0o700)
        auth = self.scratch / "auth"
        auth.mkdir()
        (auth / "auth.json").write_text("{}")
        environment = patch.dict(os.environ, {
            "SYSTEM_ALPHA_V2_CODEX": str(self.binary), "SYSTEM_ALPHA_V2_AUTH_HOME": str(auth),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def report(self, text):
        source = ROOT / "evidence" / self.case
        delivery = self.job / "delivery"
        for stage in ("01-scope", "02-evidence"):
            shutil.copytree(source / stage / "files", delivery, dirs_exist_ok=True)
        report = delivery / "reports/initial.md"
        report.parent.mkdir()
        report.write_text(text)
        definition = json.loads((ROOT / "tasks" / self.case / "task.json").read_bytes())
        result = {k: definition[k] for k in ("task_id", "task_version", "cutoff_utc", "case")}
        result.update(status="complete", internal_review=None, task_sha256=definition["prompt_sha256"],
                      report="delivery/reports/initial.md", report_sha256=digest(report),
                      frozen_evidence={"bundle_sha256": self.pin["sha256"], "case_sha256": self.pin["cases"][self.case],
                                       "candidate_sha256": "a"*64})
        (self.job / "result.json").write_text(json.dumps(result))

    def test_existing_160_criteria_and_frozen_case_hashes(self):
        counts = {case: sum(map(len, task_inputs(ROOT / "tasks" / case)[1].values())) for case in self.pin["cases"]}
        self.assertEqual(counts, {"coffee": 47, "corumba": 68, "juiz-de-fora": 24, "jurua": 21})
        self.assertEqual(sum(counts.values()), 160)
        copied = self.scratch / "package"
        for name in ("evidence", "tasks"):
            shutil.copytree(ROOT / name, copied / name)
        self.assertEqual(verify_inputs(copied), self.pin)
        raw = next((copied / "evidence/jurua/02-evidence/files/evidence/raw").glob("*"))
        before = raw.read_bytes()
        raw.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            verify_inputs(copied)
        raw.write_bytes(before)
        (copied / "tasks/jurua/evaluation/original.md").write_text("modified rubric")
        with self.assertRaises(ValueError):
            verify_inputs(copied)

    def test_independent_block_and_idempotence_without_internal_review(self):
        self.report("Standalone report.\n")
        summary = score_report(ROOT, self.case, self.job)
        self.assertEqual(summary["independent_review"], {"verdict": "block", "reason": "Independent finding."})
        self.assertEqual(summary["review_verdict"], "block")
        self.assertNotIn("candidate_verdict", summary)
        self.assertEqual(summary["reference_checklist_coverage"]["points"], 10.5)
        self.binary.unlink()
        self.assertEqual(score_report(ROOT, self.case, self.job), summary)
        (self.job / "evaluation/summary.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "different inputs or judgments"):
            score_report(ROOT, self.case, self.job)

    def test_cached_grade_rejects_modified_linked_attachment(self):
        self.report("See [calculation](../analysis/calculation.csv).\n")
        calculation = self.job / "delivery/analysis/calculation.csv"
        calculation.parent.mkdir()
        calculation.write_text("time,value\n1,2\n")
        score_report(ROOT, self.case, self.job)
        self.binary.unlink()
        calculation.write_text("time,value\n1,20\n")
        with self.assertRaisesRegex(ValueError, "different inputs or judgments"):
            score_report(ROOT, self.case, self.job)

    def test_malformed_judgments_are_repaired_by_same_grader(self):
        self.report("malformed graded output on turn one\n")
        score_report(ROOT, self.case, self.job)
        receipt = json.loads((self.job / "evaluation/receipt.json").read_bytes())
        self.assertEqual([t["status"] for t in receipt["turns"]], ["malformed", "complete"])
        self.assertEqual(receipt["source_result_sha256"], digest(self.job / "result.json"))
        self.assertEqual(receipt["report_sha256"], digest(self.job / "delivery/reports/initial.md"))
        self.assertTrue(all(not Path(name).is_absolute() for name in receipt["input_sha256"]))

    def test_technical_failure_does_not_become_a_score_or_judgment_retry(self):
        self.report("technical failure\n")
        with self.assertRaisesRegex(RuntimeError, "Codex evaluator exited with status 3") as failed:
            score_report(ROOT, self.case, self.job)
        self.assertNotIn("private-diagnostic-fixture", str(failed.exception))
        self.assertFalse((self.job / "evaluation").exists())

    def test_result_and_evidence_must_match_before_grading(self):
        self.report("Baseline\n")
        path = self.job / "result.json"
        saved = path.read_bytes()
        result = json.loads(saved)
        result["internal_review"] = "pass"
        path.write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "autonomous report"):
            score_report(ROOT, self.case, self.job)
        path.write_bytes(saved)
        (self.job / "delivery/evidence/gaps.json").write_text("altered gaps")
        with self.assertRaisesRegex(ValueError, "differs from its frozen source"):
            score_report(ROOT, self.case, self.job)


if __name__ == "__main__":
    unittest.main()
