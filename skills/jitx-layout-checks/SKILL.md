---
name: jitx-layout-checks
description: "Use when the user asks to check a layout in a live JITX design session, or before calling a place-and-route batch or a layout done: read the open layout back and check it with the bundled scripts through jitx design exec. Covers layout_report.py (route status, blocked routes, ideal and unplaced parts, what changed since the last report, the issues report with skew, delay and loss margins), layout_checks.py (connectivity of plain nets, vias, parts past the board edge or overlapping, pin selection, pad exits, pair insertion sides, power paths, loops), layout_placement.py (placement audit) and the sanity pass. Placing, routing and repairing in the open layout belong to jitx-interactive-layout; realized geometry of a code layout to jitx-code-layout; whether a design rule applied to jitx-layout-constraints; a constraint that does not measure to jitx-interconnect-constraints."
---

# JITX Layout Checks

Read the open layout of a live design back and check it: after every batch
of layout requests, after every re-tune, after the user edits the layout,
and before calling a layout done. The scripts run through `jitx design exec`
in a design session; starting, waiting for and stopping one is
[`jitx-design-session`](../jitx-design-session/SKILL.md#session), and every repair is `jitx-interactive-layout`. `<skill>` below
is this skill's directory. The scripts write their JSON, and read the checks
config `checks-config.json`, under `.jitx/interactive-layout/` in the
project.

- Net labels lag a pin assignment change: after the assignment moves, the
  nets read from Python (`rd.nets`, a pad's or control point's net) can
  still show the old assignment until a fresh capture (`stale_labels`).
  After a re-solve, check connectivity from the copper and your chosen
  pads, or after restarting, not from those labels.

## Read back and check after every batch

Accepted is not done: routes realize in the background, can come out
blocked, and later copper can push earlier routes into blocked.

```bash
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_report.py              # state.json
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_report.py -f issues_all
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py              # checks.json
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py -f pin_ends
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py -f pair_sides
python <skill>/scripts/layout_placement.py audit   # no session: placement from state.json
```

| Read | Tells you |
|---|---|
| report summary | ideal and unplaced parts, overlapping parts, parts off the board, blocked routes, routes that read routed with no copper, split, empty and `fill_unknown` pours (sync and rerun), issue counts, tightest skew and loss margins; a pending category means rerun |
| report `changed` | what moved, appeared or went away since the previous report, the user's editor changes included |
| `connectivity` | nets whose pads are not all joined by routes, vias and pour fills; `rd.issues()` does not report an unrouted plain net |
| `vias` | per pad-to-pad connection, its vias: one its ends did not need (`redundant`), or one farther than `via_reach_mm` from the end it serves (`far_from_end`); every via joined on fewer than two layers (`dangling`), and every via in a pad whose definition does not allow it (`via_in_pad`) |
| `sanity` | parts past the board edge (except those named in `overhang`), overlapping parts, vias outside the board |
| `pin_selection` | routed pins against the least-total selection |
| `pad_exits` | lead-pad routes leaving across a long side toward a neighbour ([Pad exits](../jitx-interactive-layout/references/general-pnr.md#pad-exits)) |
| `pair_sides` (`-f pair_sides`) | each pair insertion's sides from its legs' copper: `sides_right`, `swapped`, `legs_missing`, `undetermined` (with a reason); the insertion's position and its legs' ends ([Differential pairs](../jitx-interactive-layout/references/api.md#differential-pairs), for what to do) |
| `circuitousness`, `loops`, `decap_vias`, `power`, `power_paths` | placement and routing quality ([general-pnr.md](../jitx-interactive-layout/references/general-pnr.md)) |
| `issues_all` | every constraint result with its margin, and the issue groups met and not met by category; SI passes or fails here, never on your own estimates ([si-pnr.md](../jitx-interactive-layout/references/si-pnr.md)); the report's fields: [`references/read-back.md`](references/read-back.md) |

## Sanity pass

Before calling a layout build or an edit (`jitx-interactive-layout`) done, look at the board the way a
reviewer would. Draw it if that helps: the realized geometry (courtyards,
pads, route copper, vias, pour fills, the board outline) is readable from
Python, and `jitx-code-layout` covers reading it. Answer each:

- Is anything past the board edge, and is it meant to be? Name each
  intended overhang in the checks config `overhang` with its reason.
- Does each connector sit on an edge with its mating face pointing off the
  board?
- Does any via join nothing, or sit mid-route instead of at a pad?
- Does any route wander, double back or take a layer its plan did not give
  it?
- Is any block crowded or any part stranded far from what it connects to?
- Would a reviewer redo any of it? If so, redo it now or list it.

## Done

- `connectivity`, `vias`, `sanity` and `pad_exits` met; `pin_selection`
  met for each routed pool, unmeasurable only without `route_ends`;
  `stale_labels` empty; no blocked route.
- `issues_all`: no error-severity issue and every category complete; for
  SI designs every skew, delay and loss check met with margins, and every
  differential pair coupled on its structure.
- No overlapping parts; each pour one piece.
- Report each check with the command that ran it, and each one you did not
  run with the reason.
