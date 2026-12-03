"""Run the public commands on a movable copy with synthetic Codex responses."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
CASES = ("corumba", "jurua", "juiz-de-fora", "coffee")
PROVIDER = r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
import uuid
args = sys.argv[1:]
control = Path(__file__).parent
counter = control/'candidate'
n = int(counter.read_text()) if counter.exists() else 0
if '--version' in args:
    print('codex-cli test'); sys.exit()
if 'sandbox' in args:
    sys.exit()
cwd = Path.cwd()
schema = json.loads(Path(args[args.index('--output-schema')+1]).read_bytes())['properties'] if '--output-schema' in args else {}
last = Path(args[args.index('-o')+1])
def emit(kind, **fields):
    print(json.dumps({'type':kind,**fields}), flush=True)
emit('thread.started', thread_id='12345678-1234-4123-8123-123456789012')
if not schema:
    meta = json.loads((cwd/'inputs/run.json').read_bytes())
    phase, case = meta['stage'], meta['case']
    assert not (cwd/'inputs/evaluation').exists()
    assert not (cwd/'inputs/review.json').exists()
    assert not any((cwd/'inputs').rglob('original.md'))
    if phase == 'analysis':
        (control/(f'started-{n}-'+case)).touch()
        deadline = time.monotonic()+20
        while len(list(control.glob(f'started-{n}-*'))) != 4:
            if time.monotonic() > deadline: sys.exit(15)
            time.sleep(.05)
        last.write_text('Unstructured analysis.')
    elif phase == 'draft':
        output = cwd/'output/reports/initial.md'
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text({'corumba':'My source is [F9999].','jurua':'Two plus two equals seven.',
                           'juiz-de-fora':'I have answered only part of the task.','coffee':'A short report.'}[case])
        last.write_text('Report saved.')
    else: sys.exit(16)
elif 'items' in schema:
    while (control/'hold-score').exists(): time.sleep(.05)
    ids=schema['items']['items']['properties']['id']['enum']
    scores = [0.] * len(ids)
    scores[0] = .5 if n else 1.
    if n:
        remaining = .5 + .5 * max(1, n-2)
        if n == 1 and len(ids) == 21: remaining -= .5
        for idx in range(1,len(ids)):
            scores[idx] = min(1., remaining)
            remaining -= scores[idx]
    last.write_text(json.dumps({'items':[{'id':i,'score':score,'reason':'Offline test.',
                                      'references':[{'path':'reports/initial.md','start':1,'end':1}]} for i,score in zip(ids,scores)],
                               'review':{'verdict':'block','reason':'Independent feedback.'}}))
elif 'publish' in schema:
    last.write_text(json.dumps({'publish':n != 2,'reason':'Keep parent for a substantive loss.' if n == 2 else 'Publish this candidate.'}))
else:
    prompt = sys.stdin.read()
    package = Path(prompt.split('Experiment package: ', 1)[1].splitlines()[0])
    feedback = json.loads(prompt.split('Feedback and experiment history:\n', 1)[1])
    for case in feedback['retained']['cases'].values():
        assert (package / case['report']).is_file()
        assert (package / case['summary']).is_file()
    skill = next((cwd/'skills').glob('*/SKILL.md'))
    with skill.open('a') as f: f.write('\nCheck original dates.\n')
    counter.write_text(str(n+1))
    last.write_text(json.dumps({'reason':'Test one skill change.'}))
emit('turn.completed', usage={})
'''


class PortableExperimentTest(unittest.TestCase):
    def test_parallel_recovery_and_release_line_to_v20(self):
        with TemporaryDirectory(prefix="autonomous-portable-") as tmp:
            base = Path(tmp).resolve()
            package = base / "initial"
            # A fresh run owns versions after v1. Published versions can already exist in the source tree.
            def seed_only(directory, names):
                if Path(directory) == ROOT / "versions":
                    return set(names) - {"v1"}
                return {"runs", "__pycache__", ".git"}.intersection(names)
            shutil.copytree(ROOT, package, ignore=seed_only)
            fake = base / "provider"
            fake.write_text(PROVIDER)
            fake.chmod(0o700)
            auth = base / "auth"
            auth.mkdir()
            (auth / "auth.json").write_text("{}")
            hold = base / "hold-score"
            hold.touch()
            env = {**os.environ, "SYSTEM_ALPHA_V2_CODEX": str(fake), "CODEX_BIN": str(fake),
                   "SYSTEM_ALPHA_V2_AUTH_HOME": str(auth), "CODEX_HOME": str(auth)}
            def launch(action):
                log = (base / (action + ".log")).open("w")
                try:
                    proc = subprocess.Popen([str(package/"system-alpha-v2"), action], env=env, cwd=base,
                                            stdout=log, stderr=log, start_new_session=True)
                finally:
                    log.close()
                return proc
            def stop(proc):
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=15)
            def until(proc, condition, action):
                deadline = time.monotonic() + 60
                while not condition():
                    if proc.poll() is not None or time.monotonic() > deadline:
                        self.fail((base/(action+".log")).read_text()[-2500:] or "timed out waiting for "+action)
                    time.sleep(.05)
            def status():
                return json.loads(subprocess.check_output([str(package/"system-alpha-v2"),"status"],env=env,cwd=base))
            proc = launch("run")
            try:
                until(proc, lambda: len(list(package.glob("runs/rounds/0000/jobs/*/result.json"))) == 4, "run")
            finally:
                stop(proc)
            self.assertEqual(status()["status"], "paused")
            def report_times():
                return {f.parent.name:(f.stat().st_mtime_ns,f.read_bytes())
                        for f in package.glob("runs/rounds/0000/jobs/*/result.json")}
            committed = report_times()
            moved = base/"moved package"
            shutil.copytree(package, moved)
            shutil.rmtree(package)
            package = moved
            hold.unlink()
            proc = launch("resume")
            try:
                self.assertEqual(proc.wait(timeout=360), 0, (base/"resume.log").read_text()[-2000:])
            finally:
                stop(proc)
            self.assertEqual(committed, report_times())
            details = status()
            self.assertEqual(details["version"], 20)
            self.assertEqual(details["status"], "completed")
            self.assertEqual(len(details["history"]), 21)
            tie, declined, released = details["history"][:3]
            self.assertTrue(tie["agent_publish"])
            self.assertEqual(tie["score_changes"]["jurua"]["gain"], 0)
            self.assertFalse(tie["publish"])
            self.assertTrue(declined["eligible"])
            self.assertFalse(declined["publish"])
            self.assertTrue(released["publish"])
            decision = json.loads((package/released["decision"]).read_bytes())
            self.assertTrue(any(a>b for a,b in decision["comparison"]["coffee"]["item_changes"].values()))
            self.assertTrue((package/released["skill_diff"]).is_file())
            self.assertFalse((package/"versions/v21").exists())
            before = (package/"runs/state.json").read_bytes()
            self.assertEqual(launch("resume").wait(timeout=15), 0)
            self.assertEqual((package/"runs/state.json").read_bytes(), before)
            self.assertEqual(set(details["baseline"]), set(CASES))
            for n in [0,1]:
                jobs = package/"runs/rounds"/f"{n:04d}"/"jobs"
                for case in CASES:
                    report = jobs/case
                    out=json.loads((report/"result.json").read_bytes())
                    grade=json.loads((report/"evaluation/summary.json").read_bytes())
                    self.assertIsNone(out["internal_review"])
                    self.assertEqual(grade["independent_review"]["verdict"], "block")
                    self.assertEqual(grade["items"][0]["score"], 1 if n==0 else .5)
                    self.assertTrue((report/"assessment.json").is_file())
            self.assertFalse(list((package/"runs").rglob("review.json")))


if __name__ == "__main__":
    unittest.main()
