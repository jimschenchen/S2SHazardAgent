# Frozen-evidence Vanilla Codex control

One independent report per case, with four jobs submitted together. This is the no-skills control for the System Alpha v2 formal HazardAgent line. It uses the same English tasks, case-specific cutoff, frozen inputs, local runtime libraries and analysis-to-writing handoff as v4. Each report goes directly to the independent grader. The control supplies no skill files, scripts bundled in skills, skill catalog or skill-loading instructions. Host and bundled skill discovery are disabled.

The report model is `gpt-6.2-sol` with high reasoning effort and priority service. Both turns disable external retrieval. The independent evaluator uses `gpt-6-astra` with high reasoning effort and the original four rubrics with 160 items. The grader receives the unedited delivery and the attachments accepted by the same grading protocol. The result records item scores, reasons, references and external review opinions.

## Running the control

To generate a new control, run the command below in a fresh System Alpha v2 release on a host with an authenticated Codex CLI and model access.

```sh
python3 -B versions/vanilla-frozen/run.py
```

The command starts or resumes one control batch in `runs/controls/vanilla-frozen/`. A completed batch is verified and its summary is printed. Control reports and scoring are independent of the refinement controller and its version history.

## Recorded results

| Case | Possible | Vanilla | HazardAgent v1 | HazardAgent v4 | v4 gain over Vanilla |
| --- | ---: | ---: | ---: | ---: | ---: |
| Corumbá | 68 | 22.5 | 33 | 44.5 | +22 |
| Juruá | 21 | 7 | 7 | 9.5 | +2.5 |
| Juiz de Fora | 24 | 11 | 11 | 15 | +4 |
| Coffee | 47 | 20 | 24 | 28.5 | +8.5 |
| **All cases** | **160** | **60.5** | **75** | **97.5** | **+37** |

All four Vanilla drafts received a passing independent review. These scores cover one report per case and arm on the fixed evaluation set.

[Paired scores and item-level changes](comparison.json) compare Vanilla, formal v1 and formal v4. [The control archive](control-run.tar.xz) contains the four original reports and their supporting files, all independent scoring items and receipts, both stage checkpoints, the skill-free prompts and the observed four-process overlap. To verify the recorded control offline, run the commands below in a copy of the package without an existing control run. Python checks the saved inputs, runtime identity, reports and grading receipts. This path works without a Codex login or network access.

```sh
tar -xpf versions/vanilla-frozen/control-run.tar.xz
python3 -B versions/vanilla-frozen/run.py
```
