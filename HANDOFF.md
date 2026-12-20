# Lane P1 handoff (checkpoint for a reboot, 2026-12-20)

Wave brief: ~/.claude/waves/ai-baseline-evals/2026-12-18-baseline-evals/P1.md (and P-common.md).
Branch skills/eval-cost-code-layout in ~/projects/jitx-skills, from v2.1.0. The worktree was
/private/tmp/claude-501/s/567431805689/scratchpad/wt-P1 and is lost on reboot; recreate it with
`git -C ~/projects/jitx-skills worktree add <dir> skills/eval-cost-code-layout`.

Drop this file before the branch merges: it is a checkpoint, not skill content.

## Done (commit 069f9b0)

1. skills/jitx-code-layout/scripts/route_report.py: submits a design, captures it, prints per Route the
   board layer, routed or BLOCKED, each trace's net, width, straight and arc segments, length and ends,
   a coupled section's pair gap (min, max), the two nearest other nets with clearance, the route's
   issues; then widths, gaps or clearances below the substrate's min_copper_* floors, and
   rd.issues().text(). Exit 0 all routed, 1 a route blocked or copperless, 2 load error or no match.
   ruff (E,F,I,UP,B,RUF) and pyright clean on the 4.8.1 eval venv.
   Tested on: the hex-bga-escape output design from run 20261220T020449Z (widths, gaps and clearances
   matched that runner's own independent readback: necks to GND 0.1396, fulls 0.6061, gaps 0.1 and 0.2),
   and jitxexamples.patterns.code_route_basics (arcs, Route.Target polygons). Copper on no net is
   excluded from clearance after the code_route_basics run showed "0 to None".
2. jitx-code-layout SKILL.md: Environment says the base skill's install steps can be skipped once the
   project builds, how to print a pattern's path, and to read jitx-layout-constraints when writing a
   rule. Verification points at route_report.py instead of a runner-written readback.
3. Gate scaling (a judgement for Duncan): jitx SKILL.md said run jitx-code-review before every task;
   jitx-code-review said single-task is user-invoked. Both now say: complete-board always; single-task
   when asked, or when the change models a component, generates design objects from a file or table,
   or spans more than one module; otherwise a Don'ts pass on the code written, noted in the completion.

Repo checks passed at 069f9b0: check_doc_links.py, check_routing_fixtures.py, validate_dual_plugin.py.

## Measured (hex-bga-escape, jitx arm, Opus; runs in ~/ai-baseline-evals-runs unless noted)

| run | skills | cost USD | turns | wall s | check |
|---|---|---|---|---|---|
| runs/20261220T010333Z (old, in ~/projects/ai-baseline-evals/runs) | v2.1.0 | 3.39 | 76 | 565 | PASS |
| runs/20261220T020449Z (old) | v2.1.0 | 3.97 | 103 | 516 | PASS |
| 20261220T174911Z-hex-bga-escape-jitx-opus (paid run 2 of 4, baseline) | v2.1.0 | 2.78 | 71 | 408 | PASS |
| 20261220T174314Z-...-skills-skills-eval-cost-code-layout (paid run 1 of 4) | 069f9b0 | 1.95 | 50 | 312 | PASS |

Run 1 ran route_report.py once and it worked first time (calls 31 and 32 were harness refusals of
`${...}`/`$VAR` in the command); the runner still wrote a short check_layout.py for the ground vias and
field extent, ran it once; it skipped jitx-code-review and said so in COMPLETION.md. Baseline run 2
read neither the base skill nor jitx-code-review, so the process itself varies run to run.

Interrupted: paid run 3 (20261220T180305Z-...-skills-skills-eval-cost-code-layout) was stopped while
waiting for a runtime slot; its runner never started (no transcript, no cost). Only its -scratch
directory exists; delete it.

Paid runs used: 2 of 4.

## Next

- Run 3 and 4 on the branch (same sha) for variance: `python3 bin/run.py --case hex-bga-escape --arm jitx
  --model opus --skills-ref skills/eval-cost-code-layout` from ~/projects/ai-baseline-evals.
- Untested: a blocked route through route_report.py. Probe design saved at
  ~/ai-baseline-evals-runs/_saved/P1/proj2/blocked_probe.py (BlockedDesign; the eval fixture's walled-in
  J2 with one Route on layer 0). Run it under a lock slot, confirm exit 1 and "BLOCKED", stop the runtime.
- Report to the orchestrator per P-common.md.

Saved outside git: ~/ai-baseline-evals-runs/_saved/P1/ (tx.py transcript tabulator, hex.json report
output, run logs, proj/ the hex test project, proj2/ the blocked-route probe project).
