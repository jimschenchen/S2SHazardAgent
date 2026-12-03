# S2SHazardAgent

Official standalone release package for:

> **Advancing cross-sector early warning and climate resilience in Brazil with self-improving S2SHazardAgent**

- **Interactive HazardDB Web Portal**: [https://disaster-database-v3.vercel.app/](https://disaster-database-v3.vercel.app/)
- **Benchmark Summary**: Across four Brazilian operational sectors (civil defence in Corumbá, river flood watch in the Juruá basin, solar–storage continuity in Juiz de Fora, and coffee harvest and drying across Minas Gerais and São Paulo; 160 expert-curated decision criteria), formal release **v4** lifts coverage from **37.8%** (skill-free Vanilla Codex control, 60.5/160) to **60.9%** (97.5/160, **+61.2%** relative gain; +35.7% to +97.8% per sector), expands fully satisfied criteria **4.1-fold** (17 to 70), passes **100%** of 84 independent safety reviews, and runs four parallel sector briefings in **10.9 min** through surgical edits to just **7 agent skill files (+124 / −10 lines)** with zero code edits or model retraining.

---

## Package Overview (System Alpha v2)

This repository contains the complete standalone CLI (`./system-alpha-v2`), Stage-Gated Service Orchestration runner, Autonomous Self-Improving Agent (`refine.py`), Pareto anti-regression gate (`publication.py`), initial seed skill hub (`versions/v1`), four sector tasks with 160 expert-curated decision criteria (`tasks/`), SHA-256-locked multi-source evidence (`evidence/`), isolated independent evaluator (`evaluation/`), 16 offline unit tests (`tests/`), and compressed checkpoints for all formal releases (`v1`–`v4`, rounds `R00`–`R19`) plus the matched skill-free control (`versions/vanilla-frozen/`). Candidate rounds (`R01`, `R02`, …) and promoted formal versions (`v1`, `v2`, …) use separate numbering.

## Quick-Start Offline Verification

Clone the repository and run the offline checks below with Python 3.9+ standard library only (no live HazardDB instance, external web relay, or API key required):

```sh
git clone https://github.com/jimschenchen/S2SHazardAgent.git
cd S2SHazardAgent
./system-alpha-v2 status
python3 -B -m unittest discover -s tests -v
```

A fresh clone reports `not_started` and passes all **16 offline unit tests** (verifying orchestration handoffs, SHA-256 input locking, edit-boundary enforcement, Pareto publication gating, headroom stop logic, and archived control verification).

## Standalone Archive & Runtime Requirements

A fresh release reports `not_started`. The checkpoint archives below contain the recorded v1 through v4 results, and the Vanilla archive contains the skill-free control. Offline inspection and tests use Python 3.9+ with its standard library on a Unix host. Executing fresh live report generation, evaluation and self-improvement turns additionally requires a compatible Codex CLI with filesystem and network sandbox support, a file-backed Codex login, provider connectivity and access to the report model (`gpt-6.2-sol`), independent grader (`gpt-6-astra`) and self-improving agent (`gpt-6.2-astra`) at high reasoning effort. The inherited skills list [optional scientific and rendering libraries](versions/v1/runtime/requirements.txt) for specialist analytical tools.

The frozen evidence includes cached publisher material distributed for academic peer review and reproducibility; downstream redistribution must respect applicable publisher data-access terms.

## Run and resume

Run these commands from the unpacked experiment directory.

| Command | Action |
| --- | --- |
| `./system-alpha-v2 run` | Start a clean experiment from the v1 seed, grade four new baseline reports and iterate to v20. |
| `./system-alpha-v2 resume` | Continue the saved experiment from its latest checkpoint. |
| `./system-alpha-v2 status` | Show the formal and target versions, current round, phase, jobs, scores and latest decision. |

The CLI runs in the foreground. Use another terminal for status. Ctrl-C or SIGTERM stops the experiment and its active children. To move a stopped experiment, copy the whole directory with permissions preserved, including `runs/` and `versions/`, then run `resume` in that copy. Use the seed-only package for an independent fresh run. The executable defaults to Codex on PATH. Set `SYSTEM_ALPHA_V2_CODEX` for a different binary and `SYSTEM_ALPHA_V2_AUTH_HOME` for a different authenticated home. A relocated refiner can start a successor model session using the experiment's saved feedback.

## Reports and grading

The [manifest](evidence/manifest.json) pins the same four cases and 162 raw evidence files for every candidate. The [four tasks](tasks/README.md) have 160 rubric items. Their rubrics and scores stay outside the report workspace.

Every candidate uses `save-time`. Each of Corumbá, Juruá, Juiz de Fora and Coffee gets one report job, with all four submitted together. Each job reads frozen evidence, analyzes, writes, then delivers its original report directly to the independent evaluator. The report turns use no new retrieval. Structure, scientific judgments and supporting files are up to the writer. The evaluator can begin when an individual report is ready. On resume, the controller verifies provenance and reuses completed reports and scores; an unfinished score resumes from the delivered draft.

The [frozen-evidence Vanilla Codex control](versions/vanilla-frozen/README.md) runs the same four jobs without skills and includes the recorded control reports, scores and comparison with formal v1 and v4.

## Refinement and publication

The [Refine Agent](refiner/PROMPT.md) sees all four graded reports. It can add or edit `skills/<name>/SKILL.md` and Markdown within that skill's `references/`. A domain problem belongs first with its Service Entry, and a recurring problem can justify a shared skill edit. Each tested proposal starts from the latest formal parent. Previous candidates, decisions and skill changes remain available.

Every case total must gain at least 0.5 point over that formal parent's total. The refiner decides whether an eligible candidate merits release. It weighs item-level regressions and independent review opinions and explains their consequences. Its vote, the arithmetic eligibility, the final publication result, all four deltas and the item-level changes are saved. An unsuccessful candidate stays in the round history, and the next round starts from the retained version.

The target is 19 releases after v1. Before deciding, the refiner sees each case's unused score and the units required for the remaining releases. A formal vK requires at least `0.5 × (20 − K)` unused points on every case to reach v20. If any case on a newly retained formal version lacks enough capacity, the runner saves `headroom_exhausted` and lists the affected cases. Review the rule before continuing such a run. Once v20, its decision and its four scores are committed to disk the runner exits with `completed`. Repeating `resume` on either terminal state prints the outcome without launching new jobs.

## Files and verification

- `runs/state.json` holds the current version, target, latest phase and decision history. The active protocol fingerprint is stored there. The captured protocol pins the evidence, seed, tasks, evaluator and experiment code.
- `runs/rounds/0000/` holds the v1 baseline. Each round has jobs with original reports, technical receipts and independent scores. Tested candidates have a `skills.diff`, a snapshot, and a decision linking the parent and candidate scores. `versions/vN/` holds each published Agent.
- Machine-local `runs/` and unpacked versions after v1 are excluded from Git. Keep both when transferring an in-progress experiment privately. Published rounds and their snapshots ship in the numbered checkpoint archives.

## Restore a published checkpoint

The [published checkpoints](versions/checkpoints/) contain closed candidate rounds, graded reports, skill diffs, publication decisions and formal Agent snapshots. In a fresh unpacked copy, restore them in order and inspect the result offline.

```sh
if [ ! -e runs/state.json ]; then
  for archive in versions/checkpoints/v*.tar.xz; do
    tar -xpf "$archive" || exit 1
  done
fi
./system-alpha-v2 status
```

The restored state retains **v4 at R19**, ready to continue with R20. The formal totals are **75, 86, 92 and 97.5 out of 160** for v1 through v4. To resume model work deliberately, run `./system-alpha-v2 resume`. To inspect the separate **60.5/160** Vanilla control offline, follow its [restore instructions](versions/vanilla-frozen/README.md#recorded-results). To start a new experiment from v1, use a fresh unpacked copy and run `./system-alpha-v2 run` before restoring checkpoints.
