"""Exercise report checkpoints, unconstrained Markdown and source isolation without a model."""

import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hazard
import hazard_transport
from inputs import verify_inputs
from refine import version_hash


CODEX = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

config = (Path(os.environ["CODEX_HOME"]) / "config.toml").read_text()
assert "[mcp_servers." not in config
assert 'web_search = "disabled"' in config
assert '[permissions.alpha-hazard.network]\\nenabled = false' in config
if sys.argv[1] == "sandbox":
    sys.exit(0)
work = Path.cwd()
meta = json.loads((work / "inputs/run.json").read_text())
assert set(meta) == {"stage","case","task_id","task_sha256","task_version","cutoff_utc"}
assert (work / "inputs/snapshot/scope.json").is_file()
assert (work / "inputs/snapshot/evidence/sources.csv").is_file()
assert list((work / "inputs/snapshot/evidence/raw").iterdir())
assert list((work / ".agents/skills").glob("*/SKILL.md"))
assert not list((work / "inputs").rglob("protocol.md"))
stage = meta["stage"]
folder = Path(__file__).parent
with (folder / "calls").open("a") as out:
    out.write(stage + "\\n")
message = "Original analysis notes."
if stage == "analysis":
    (work / "output/any-name.txt").write_text("custom analytical attachment")
else:
    assert stage == "draft"
    assert (work / "inputs/analysis-message.md").read_text() == message
    assert (work / "inputs/analysis/any-name.txt").is_file()
    if (folder / "fail-draft").exists():
        print("temporary provider failure", file=sys.stderr)
        sys.exit(3)
    message = "Only a short opinion. No reference identifiers or required headings."
    if not (folder / "text-only").exists():
        report = work / "output/reports/initial.md"
        report.parent.mkdir()
        report.write_text(message)
        (work / "output/evidence").mkdir()
        (work / "output/evidence/sources.csv").write_text("unauthorized replacement")
Path(sys.argv[sys.argv.index("-o") + 1]).write_text(message)
print(json.dumps({"type":"turn.completed","usage":{}}))
'''


class HazardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.package = self.folder / "independent"
        self.package.mkdir()
        for name in ("tasks", "versions", "evidence"):
            shutil.copytree(ROOT / name, self.package / name)
        for name in ("model-catalog.json", "inputs.py"):
            shutil.copyfile(ROOT / name, self.package / name)
        self.binary = self.folder / "codex"
        self.binary.write_text(CODEX)
        self.binary.chmod(0o700)
        (self.folder / "auth.json").write_text("{}")
        env = patch.dict(os.environ, {"SYSTEM_ALPHA_V2_CODEX": str(self.binary),
                                      "SYSTEM_ALPHA_V2_AUTH_HOME": str(self.folder)})
        env.start()
        self.addCleanup(env.stop)
        self.bind()

    def bind(self):
        self.candidate = self.package / "versions/v1"
        self.job = self.package / "run/coffee"
        identities = verify_inputs(self.package)
        self.ids = (identities["sha256"], identities["cases"]["coffee"], version_hash(self.candidate))

    def invoke(self):
        return hazard.generate_report(self.package, "coffee", self.candidate, self.job, *self.ids)

    def calls(self):
        return (self.folder / "calls").read_text().splitlines()

    def test_minimal_report_is_accepted_as_delivered_and_relocatable(self):
        result = self.invoke()
        self.assertEqual(result["internal_review"], None)
        self.assertEqual(self.calls(), ["analysis", "draft"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual((self.job / result["report"]).read_text(),
                         "Only a short opinion. No reference identifiers or required headings.")
        self.assertEqual((self.job / "delivery/analysis/any-name.txt").read_text(), "custom analytical attachment")
        self.assertEqual((self.job / "delivery/evidence/sources.csv").read_bytes(),
                         (self.package / "evidence/coffee/02-evidence/files/evidence/sources.csv").read_bytes())
        self.assertFalse((self.job / "delivery/review.json").exists())
        previous = self.package
        self.package = self.folder / "different-name"
        previous.rename(self.package)
        self.bind()
        self.assertEqual(result, self.invoke())
        self.assertEqual(self.calls(), ["analysis", "draft"])
        (self.job / "delivery/reports/initial.md").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.invoke()

    def test_interrupted_run_reuses_analysis_and_final_response_is_scoreable(self):
        fail = self.folder / "fail-draft"
        fail.touch()
        with self.assertRaises(hazard_transport.TransportFailure):
            self.invoke()
        self.assertEqual(self.calls(), ["analysis", "draft", "draft"])
        fail.unlink()
        (self.folder / "text-only").touch()
        result = self.invoke()
        self.assertTrue((self.job / result["report"]).is_file())
        self.assertEqual(self.calls(), ["analysis", "draft", "draft", "draft"])
        self.assertEqual(result["frozen_evidence"], dict(zip(
            ("bundle_sha256", "case_sha256", "candidate_sha256"), self.ids)))

    def test_stopping_parallel_provider_processes(self):
        # Separate event so stopping these test calls does not affect other tests.
        with patch.object(hazard_transport, "_stopping", threading.Event()):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                calls = [pool.submit(hazard_transport._launch,
                                     [sys.executable, "-c", "import time; time.sleep(30)"],
                                     timeout=31, stdout=-1, stderr=-1) for _ in range(2)]
                deadline = time.monotonic() + 3
                while len(hazard_transport._processes) != 2 and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(len(hazard_transport._processes), 2)
                hazard.stop_active()
                for call in calls:
                    with self.assertRaises(hazard_transport.Interrupted):
                        call.result(timeout=3)
                self.assertFalse(hazard_transport._processes)


if __name__ == "__main__":
    unittest.main()
