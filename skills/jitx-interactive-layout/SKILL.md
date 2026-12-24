---
name: jitx-interactive-layout
description: "Use when the user asks to place components, route nets, drop vias, add pair insertions or route points, or draw pours in the open board layout from a script, so the result stays editable in the board editor: place and route a board or circuit, fan out a BGA, route DDR byte lanes, change a layout the user edited by hand, fix blocked routes or failed checks. Runs Python through jitx design exec with the rd.layout requests (place, route, via, route_point, pair_insertion, region, modify, delete). Assumes the layout constraints are in the design. Running the session belongs to jitx-design-session; reading the layout back and checking it (route status, connectivity, issues, skew margins) to jitx-layout-checks; design rules, net classes, tags and escape-width rules in code to jitx-layout-constraints; decoupling modules to jitx-circuit-builder; copper, code-placed vias, code Route objects and control points in code to jitx-code-layout; topology, timing and skew constraints to jitx-interconnect-constraints."
---

# JITX Interactive Layout

Place and route from a script, as edits to the open layout. Everything made
here (placements, routes, vias, control points, pours, keepouts) is an
ordinary layout object the user can edit in the board editor; a `Route` in
the design's Python is not, since its code sets it. The runtime saves the
layout under `designs/<design>/design-info/`: that is the work, so commit
it with the source.

Most work alternates between Build (a board, circuit or interface to lay
out) and Edit (a change on top of the user's own edits in the board
editor), both below.

## Scope

| Task | Skill |
|---|---|
| Place, route, vias, pair insertions, route points, pours, keepouts in the open layout; floorplan and routing solvers | this skill |
| Start, wait for, restart and stop the design session; scripts that keep it answering | `jitx-design-session` |
| Read back and check the layout: route status, connectivity, issues and margins, placement sanity | `jitx-layout-checks` |
| Design rules, net classes, tags, power widths, escape widths | `jitx-layout-constraints` |
| Decoupling modules | `jitx-circuit-builder` |
| Copper, code vias, code `Route`s, control points in code; drawing the realized geometry | `jitx-code-layout` |
| Topology, timing, skew, loss constraints | `jitx-interconnect-constraints` |
| provide/require pools, swapping | `jitx-pin-assignment` |
| Stackup, via definitions, routing structures | `jitx-substrate-modeler` |

Invoke the base `jitx` skill and, for setup, `jitx-install` first.
`jitx.run` is experimental: check a refused call's signature with
`help(jitx.run.layout.SyncLayout)`.

## Limitations

Work around these and say where they affected the result.

- `route_ends`, `tag`, `untag`, `tags` and `constraints` are not in every
  `jitx`: test `hasattr(rd.layout, "route_ends")`. Otherwise take pads
  from `provide`/`require`, rules from the source, and list routes to tag.
- Length matching can stall the session when many routes meander at
  once: give envelopes only where `references/si-pnr.md` puts sections,
  and send them in batches of tens.

## Session

Every script runs through a design session: start it, wait for `--ready`,
write and run each script, and restart or stop it as
[`jitx-design-session`](../jitx-design-session/SKILL.md#session) says.
Send large work in batches of tens of objects, deletes included; even
those can drop the session (`jitx-design-session`, Limitations).

- With a user watching, have the board view open before the first batch,
  so they can follow the layout: `jitx ui open --board --design <design> &`
  (base `jitx` skill, Visualizers), unless you or the caller that
  delegated the layout already opened one. Leave it open when you finish.

## Requests

Board-absolute mm and degrees CCW; layer 0 is top, `-1` is bottom.

| Request | Does |
|---|---|
| `place(comp, (x, y), rot, on=Side.Top)` | Move a component |
| `route(a, b, layer, turns=, width=, space=, pour=)` | Route two endpoints; `turns=None` autoroutes, a list guides it, `[]` is a straight sketch |
| `via(defn, pad, (x, y), layer, force=False)` | Via routed from `pad`, nudged to a free spot unless `force` |
| `route_point(origin, (x, y), layer)` | Control point routed from `origin` |
| `pair_insertion((p, n), (x, y), rot, layer)`, `drop_pair_insertion`, `pair_point` | Diff-pair merge point and coupled continuation |
| `region(Pour(ConvexHull([...], expand=), layer, rank=), net=)` | Pour, keepout, cutout |
| `modify`, `update_via`, `update_control`, `update_region`, `delete` | Change or remove |
| `route_ends(start)` | Pads `start` can route to; `[]` once routed |
| `tag(objs, MyTag())`, `untag`, `tags(obj, layer)`; `constraints(ConstraintQuery(obj, layer, other=))` | Tags; rules; width, clearance in force |
| `sync(timeout)` | Wait for routing and checks to settle |

- Endpoints: a pad, a single-pad port, a via, a control point.
- `place` and `delete` do not wait; `sync` after them. `tag` and `untag`
  take no `wait`. The other requests that change the layout wait for the
  router by default with no limit of yours: where routing can run long,
  pass `wait=False`, follow with `sync(timeout=...)`, and read its False
  as still routing.
- `with rd.layout.batch() as b:` applies in order, all or nothing. A via or
  control point made in a batch can be used from the next batch.
- A refused request raises `RequestRejected`; read its `message`.

Signatures, handles, rejection kinds, tree paths: [`references/api.md`](references/api.md).

## Layout tools

`jitxlib-layout-tools` makes these requests for you, as Python calls and
the `jitx-layout` command. Install it in the project's venv
(`jitx-install`, Supported versions) and read its README before
planning. If it does not install, make the requests yourself as this
skill describes.

- `jitx-layout ends DESIGN --nets 'NET*'` gives the keys a route starts
  and ends at, and `jitx-layout pair-end DESIGN CP --to CP` the end of a
  pair point to continue from. Use them rather than reading the board dump.
  The keys they print for points, vias and routes the session made
  (`DQS0@1.65,-6.4`) hold from one step to the next; one printed with `#n`
  holds only within the step that read it, and a moved point takes a new
  key, so read `ends` again. Write a plan with the keys they print: a
  runtime tree key (`_Links__session...`, `_Capture__link...`) is refused
  unless it is the key they print.
- Write the plan from your sketches in the README's format (`plan` turns
  routes already laid into one). `size` sizes its sections from length
  estimates, `lay` lays it, and `evaluate` measures once. Pass `--chunk N`
  to `lay` and `relay`, keeping to tens as above: without it `lay` sends
  each phase as one batch. `evaluate` reports `ok` only when every
  constraint group on the nets given to `--nets` is met (a missing
  connection counts as not met), no route on those nets is blocked, and
  at least one group is in scope. Run the check below after `lay`, as after any batch.
- `relay DESIGN PLAN --lines NAME...` repairs laid lines: it deletes every
  route and point the runtime made on each line's chain, routes and points
  the user drew in the board editor included, lays the lines again from
  the plan and reads them back. `--drop` only deletes, and `--dry-run`
  lists the keys it would delete and sends nothing. On a board the user
  has edited, run `--dry-run` first, compare its keys with what your own
  `lay` and `relay` results made, and ask before deleting anything else
  (Edit, below). `relay` cannot spare one object: a line whose hand-drawn
  part the user wants kept, repair with your own requests.
- `lay` refuses the whole plan, sending nothing, when a line that names no
  `route` is already laid (a session route joins its ends, or a point
  already sits at its section ends); relay those lines. A line that names
  a `route`, as `plan` writes them, keeps that route.
- Read the exit code before the output, and the last line on stderr (a
  JSON status) for why:
  - 5: `ok` is false; `reasons` says why, for example a line refused or
    not laid, a group not met, or another line's route the new copper left
    blocked. When it names section ends an earlier relay left
    (`carried_missing`), look with `ends` for any still on the board and
    delete it, rather than running the relay again.
  - 4 (the session dropped) or 3 (time limit): `jitx-layout` restarts the
    session. Run the same `relay` again, and it finishes what the cut-off
    call left; after `lay`, `relay` the plan's lines instead of laying
    them again. A session can drop during any relay.
  - 6: no session is running. 1: the step raised; `error` names it.
- `session`, `exec`, `report`, `clearance` and `render` start and run the
  session, read the layout back and draw a region.

## Check after every batch

Accepted is not done: after every batch and every repair, read the
layout back and check it with `jitx-layout-checks` in the same session.
Run a scorer of your own every batch for anything else you optimize.

## Build

1. Write down what you plan against, each with its source: widths,
   clearances, routing structures, `ShortTrace` pairs, topologies, bounds,
   vias, stackup, power nets. With `constraints`, check it against
   the width and clearance in force on each class's first requested route
   (blocked or not). If the constraints a task needs are missing, hand
   off to `jitx-layout-constraints` or
   `jitx-interconnect-constraints`. `ideal_parts` in the report (`jitx-layout-checks`): tell the
   user and place around them only if they agree. A plane pour the stackup
   leaves open is the user's call; if you cannot ask, add one and say so.
2. Floorplan by blocks, connectors on their edges facing out
   (`general-pnr.md`, Floorplan by blocks). Place the circuit before its
   parts: give each block's circuit a placement in the source (`.at(x, y)`
   at its region's origin) and rebuild, with the session stopped
   (`jitx-design-session`, Limitations). A component in a circuit with no
   placement of its own (`.at(floating=True)`) has no frame, and its
   placement and the user's moves are lost when the session restarts. Say
   which circuits you placed.
3. Via plan: each non-pool connection's layer and its 0, 1 or 2 vias,
   each at the end pad it serves (`general-pnr.md`, Via plan). For an interface
   under SI constraints, one pin assignment for the whole interface first
   (`si-pnr.md`).
4. Block by block: place; once a pool's ends are placed, select its pins
   (`general-pnr.md`; `-f pin_ends` from `jitx-layout-checks`) and plan its vias, before routing any of it; route
   tight connections and plane vias, then pours and local routes; check
   the block (`scope` in the checks config) before the next.
5. Placement review, then between blocks, then bulk (`general-pnr.md`, Routing).
6. The sanity pass and the Done checks of `jitx-layout-checks`.

## Edit

The user's changes are the brief. Treat everything they placed, moved,
routed or deleted as fixed unless they ask otherwise.

1. Restart (`jitx-design-session`) a session that was open while the user edited (it can read
   positions, route ends and pour pieces that are not the board's), or
   start one. Read it back (`jitx-layout-checks`): `changed` and the
   checks show what the user did and what it broke.
2. Change only what was asked, plus what the request forces (a route
   blocked by a part the user moved). Do not rerun the build scripts: they
   would undo the user's work. Write a small script for the change.
3. Do not delete or move objects you did not make in this task: ask.
4. Read back, and tell the user what changed, what their
   edit broke that you did not fix, and any check that got worse.

## Done

- Every item of `jitx-layout-checks` Done met.
- Report shortfalls first. Do not say done while anything the user asked
  for is unrouted, unmeasured or failing; say what is left and what blocks
  it. Then: the rules planned against with their files, requests that set a
  width or space, pads that share a via, what each pour joins and why,
  ideal parts the user accepted, routes tagged or left to tag, tag
  rules, limitations that applied, and what you
  checked and what you did not.

Write rules and `Tag` classes through `jitx-layout-constraints`, not
from here; tag layout objects here.
