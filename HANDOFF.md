# Lane P2 handoff (2026-12-20)

Branch `skills/eval-byte-lane-routing`, worktree from v2.1.0 (d7f00f6). Brief:
`~/.claude/waves/ai-baseline-evals/2026-12-18-baseline-evals/P2.md`.

## Committed

- 1eac893: `skills/jitx-interactive-layout/scripts/layout_clearance.py` (new);
  SKILL.md read-back row, Done item, Limitations (constraints missing;
  length matching can drop the session), `wait=True` is an unbounded sync
  (SKILL.md and references/api.md); si-pnr.md envelope-off-first and
  clearance item; general-pnr.md pointer; layout_report.py adds issue group
  counts by category (`groups`) and `routed_without_copper`.
- 7d61393: layout_clearance.py self-contained (jitx and shapely only),
  `measure(rd, nets, search_mm)` API, `source` per finding (design_rule with
  name, priority, declaring line; routing_structure with name; unattributed).
- This commit: SKILL.md row mentions the source; this file.

## Measured so far

- Clearance check on a scratch copy of
  `~/projects/ai-baseline-evals/runs/20261220T133823Z-js4-byte-lanes-jitx-opus/output`
  (jitx 4.8.1), at 1eac893 plus the pair-leg and circle fixes (before
  7d61393): bytes 2 and 3 nets gave 3 object-pair findings on exactly the
  grader's 3 net pairs (DQ[2][4]/DMI[2] 0.142714 vs 0.15748; DQ[2][0]/DQ[2][1]
  0.149937 vs 0.15748; DQ[3][4]/DMI[2] 0.438554 vs 0.4445); grader's 8 are per
  segment on those pairs. Clean control: 45 routes, 662 pairs, 0 findings.
  Outputs saved in `~/ai-baseline-evals-runs/_saved/P2/clearance-*.json`.
  Exact distance functions checked against brute sampling (geomtest.py, 400
  random pairs, 0 mismatches).
- `layout_report.py -f issues_all` on the same copy: groups met 61 (ROUTING 1,
  SIGNAL_CONSTRAINT 60), not met 123 (other channels, out of scope).
- Existing tests: 142 passed (pytest skills/jitx-interactive-layout/scripts).
  Repo checks clean at 1eac893: check_doc_links, check_routing_fixtures,
  validate_dual_plugin. ruff/pyright clean on the two changed scripts
  (ruff I001 in untouched layout_checks.py and test_layout_checks.py predates
  this branch).

## Interrupted

- Measured run 1 at 1eac893:
  `~/ai-baseline-evals-runs/20261220T175643Z-js4-byte-lanes-jitx-opus-skills-skills-eval-byte-lane-routing`
  (136 tool calls when last checked; it called layout_clearance.py). Will be
  interrupted by the power-off: no result. run.py held its own slot; I did not
  touch it.

## Half done / next steps

1. Untested in a session: 7d61393's `source` attribution and `_filled`
   rewrite. Next: take a slot briefly, rebuild the scratch copy (rsync the run
   output above, excluding .jitx and __pycache__, PYTHONPATH=$PWD, build,
   session), run layout_clearance.py with
   `_saved/P2/jrun-p2/checks-config.json` set to bytes 2 and 3 nets; expect
   DQ[3][4]/DMI[2] as design_rule (7H) and the other two as
   routing_structure (SE_46). Then stop and release.
2. Rerun the repo checks, commit, then measured runs (budget 2; run 1 lost):
   `cd ~/projects/ai-baseline-evals && python3 bin/run.py --case js4-byte-lanes --arm jitx --model opus --skills-ref skills/eval-byte-lane-routing`.
3. Report: per run copper grade, JITX issues, cost, turns, wall vs v2.1.0
   ($17.75, 290 turns, 8332 s, 8 counted findings, 60/60 groups met).

## Turn analysis of the v2.1.0 run (290 turns)

Scripts and output in `_saved/P2/` (calls.py, timing.py, jitx-calls.txt).
About 47 min of tool time was 5 session hangs (calls 81, 124, 131, 136, 148)
during routing with tuning envelopes; the runner fixed them with wait=False.
It also wrote its own group counter, lane report and PNG renderer (16 image
reads). Skill fixes made: bounded waits and envelope-off-first, group counts,
clearance check. Not made (product or other lanes): a board render.

## Product notes for the feature-ideas lane

- The router should hold clearance while routing and tuning; it laid copper
  up to 14.8 um under the clearance in force.
- The issues report has no clearance check; a session-level DRC call would
  make layout_clearance.py unnecessary.
- Single requests default to wait=True with an unbounded sync; sessions lost
  their connection during envelope tuning.
- IssuePath exposes no per-piece length (the 0.0554 mm per strobe leg JITX
  counts with no copper under it, provenance.md).
- Issue group counts by category have no summary API.
