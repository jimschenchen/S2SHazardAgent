"""Verify the published no-skills control from a standalone copy without Codex."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class VanillaControlTest(unittest.TestCase):
    def test_fresh_run_needs_codex_and_archived_scores_verify_offline(self):
        with TemporaryDirectory() as tmp:
            package = Path(tmp) / "standalone"
            package.mkdir()
            for name in ("evidence", "tasks", "evaluation", "versions/v1", "versions/vanilla-frozen"):
                shutil.copytree(ROOT / name, package / name)
            for source in (*ROOT.glob("*.py"), ROOT / "model-catalog.json"):
                shutil.copy2(source, package / source.name)

            runner = package / "versions/vanilla-frozen/run.py"
            env = {**os.environ, "SYSTEM_ALPHA_V2_CODEX": str(package / "missing-cli"),
                   "SYSTEM_ALPHA_V2_AUTH_HOME": str(package / "missing-auth")}

            def invoke():
                return subprocess.run([sys.executable, "-B", str(runner)], cwd=tmp, env=env,
                                      capture_output=True, text=True)

            fresh = invoke()
            self.assertNotEqual(fresh.returncode, 0)
            self.assertIn("Codex CLI is unavailable", fresh.stderr)
            with tarfile.open(runner.parent / "control-run.tar.xz") as archive:
                archive.extractall(package)

            completed = invoke()
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(json.loads(completed.stdout)["total"], 60.5)
            control = package / "runs/controls/vanilla-frozen"
            protocol = control / "protocol.json"
            changed = json.loads(protocol.read_bytes())
            changed["runtime"]["cli_sha256"] = "0" * 64
            protocol.write_text(json.dumps(changed))
            wrong_runtime = invoke()
            self.assertNotEqual(wrong_runtime.returncode, 0)
            self.assertIn("generation receipt", wrong_runtime.stderr)
