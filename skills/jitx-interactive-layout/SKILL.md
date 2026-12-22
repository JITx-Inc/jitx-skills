---
name: jitx-interactive-layout
description: "Use when the user asks to place components, route nets, drop vias, add pair insertions or route points, or draw pours in the open board layout from a script, so the result stays editable in the board editor: place and route a board or circuit, fan out a BGA, route DDR byte lanes, change a layout the user edited by hand, fix blocked routes, report layout issues or skew margin. Runs Python against a live design through jitx design session and jitx design exec, with the rd.layout requests (place, route, via, route_point, pair_insertion, region, modify, delete), and reads the result back through route status, rd.issues() and the bundled checks. Assumes the layout constraints are already in the design. Design rules, net classes, tags and escape-width rules in code belong to jitx-layout-constraints; decoupling modules to jitx-circuit-builder; copper, code-placed vias, code Route objects and control points in code to jitx-code-layout; topology, timing and skew constraints to jitx-interconnect-constraints."
---

# JITX Interactive Layout

Place and route from a script, as edits to the open layout. Everything made
here (placements, routes, vias, control points, pours, keepouts) is an
ordinary layout object the user can edit in the board editor. A `Route` in
the design's Python is not: the editor cannot change what its code sets.

The runtime saves the layout under `designs/<design>/design-info/`. That is
the work; commit it with the source.

There are two ways in, and most work alternates between them:

- Build: the user asks for a board, a circuit or an interface laid out.
  Follow "Build" below.
- Edit: the user has changed the layout in the board editor and asks for
  something on top. Follow "Edit" below.

## Scope

| Task | Skill |
|---|---|
| Place, route, vias, pair insertions, route points, pours, keepouts in the open layout; read back status, issues, margins; floorplan and routing solvers | this skill |
| Design rules, net classes, tags, power widths, escape widths | `jitx-layout-constraints` |
| Decoupling modules | `jitx-circuit-builder` |
| Copper, code vias, code `Route`s, control points in code; drawing the realized geometry | `jitx-code-layout` |
| Topology, timing, skew, loss constraints | `jitx-interconnect-constraints` |
| provide/require pools, swapping | `jitx-pin-assignment` |
| Stackup, via definitions, routing structures | `jitx-substrate-modeler` |

The base `jitx` skill owns setup. `jitx.run` is experimental: check a
refused call's signature with `help(jitx.run.layout.SyncLayout)`.

## Limitations

Work around these and say where they affected the result.

- `route_ends`, `tag`, `untag`, `tags` and `constraints` are not in every
  `jitx`: test `hasattr(rd.layout, "route_ends")`. Otherwise take pads
  from `provide`/`require`, rules from the source, and list routes to tag;
  without `constraints`, `layout_clearance.py` cannot run, so say clearance
  is unchecked. It has not run on a multi-stackup design; there a pad or
  via whose layers do not resolve stops it with an error.
- Net labels lag a pin assignment change: after the assignment moves, the
  nets read from Python (`rd.nets`, a pad's or control point's net) can
  still show the old assignment until a fresh capture (the checks'
  `stale_labels`). After a re-solve, check connectivity from the copper
  and your chosen pads, or after restarting, not from those labels.
- One copy of a thing loaded at a time: a second load breaks the
  session's Python state. If `exec` starts failing unexplained, restart the
  session. A failure that a restart and this skill do not explain:
  `jitx-bug-report`.
- A large batch can stall the session long enough that it loses its
  connection to the runtime (Session, below): a batch of a thousand or
  more deletes can do this. Send large work in batches of tens of
  objects, deletes included, with a `sync` between.
- Length matching can stall it the same way when many routes meander at
  once; `references/si-pnr.md` gives the order that avoids it.

## Session

```bash
mkdir -p .jitx
jitx design build my_pkg.main.MyDesign        # once, if exec reports the board outdated
# One command line: the session in the background, its pid kept for a restart.
jitx design session my_pkg.main.MyDesign > .jitx/my_pkg.main.MyDesign.log 2>&1 & echo $! > .jitx/my_pkg.main.MyDesign.pid
jitx design session --ready my_pkg.main.MyDesign              # under a time limit; ready: True once scripts can run
jitx design exec my_pkg.main.MyDesign scripts/place.py        # runs main(rd)
jitx design exec my_pkg.main.MyDesign scripts/place.py -f fix # runs fix(rd)
jitx design session --stop my_pkg.main.MyDesign
```

- Needs `jitx runtime start --background`. One session per design.
- With a user watching, have the board view open before the first batch,
  so they can follow the layout: `jitx ui open --board --design <design> &`
  (base `jitx` skill, Visualizers), unless you or the caller that
  delegated the layout already opened one. Leave it open when you finish.
- Wait for each new session with `--ready` before its first `exec`: sent
  too early, an `exec` fails with `message could not be delivered`. Run
  it under your command tool's time limit, sized to the load: seconds for
  a small design, over two minutes for a large one such as a board with a
  thousand-ball BGA. Its `--timeout` (default 30 s) limits only the wait
  for a session to start listening; after that `--ready` waits for the
  load, however long.
  - `ready: False` (exit 1), or your limit passes: check the process
    (`kill -0 <pid>`). Gone: the session ended, and `.jitx/<design>.log`
    says why; fix that before starting another. Still running: it is
    loading, and a restart only starts the load again. Run `--ready`
    once more with a longer limit and `--timeout`; if that fails too,
    end the session (restart, below) and report what its log shows.
- Place the circuit before its parts. A component inside a circuit with
  no placement of its own (`.at(floating=True)`) has no frame for its
  position, and its placement is lost when the session restarts. Give
  each block's circuit a placement in the source (`.at(x, y)` at the
  block's floorplan origin), rebuild, then place its parts; their
  placements and the user's moves then survive restarts. Say which
  circuits you placed.
- `rd.root` is the design tree, `rd.layout` takes requests, `rd.query(T)`
  yields `(trace, obj)`, `rd.nets.find(pad)` gives a net, `rd.issues()` the
  report. The return value prints as JSON; keep it small.
- `exec` does not put the script's folder on the import path; add it with
  `sys.path.insert`.
- A session that stops answering loses its connection to the runtime: a
  busy session looks the same as a stuck one. The script in flight fails
  or its `exec` never returns, and every later `exec` fails with
  `message could not be delivered`. The session answers from its event
  loop, so a script keeps that loop free and leaves nothing behind:
  - Write `def main(rd)`. `exec` runs a sync function in a worker thread
    with a blocking `rd`, off the loop. An `async def main(rd)` runs on
    the loop itself: call nothing in it that blocks, and await between
    pieces of long computation (`await asyncio.sleep(0)`).
  - The script's top level runs on the loop, before `main` is called:
    keep it to imports and definitions.
  - A script returns, and ends what it started: no thread, task or
    subprocess left running, and no loop or wait without a limit
    (`sync(timeout=...)`, a counted retry).
  - Let no `StopIteration` leave `main`: write `next(it, None)`, not
    `next(it)`. From a sync `main` the `exec` never returns and the
    session answers nothing after it, `--stop` included: end it by its
    pid (below).
  - One `exec` at a time, and one session per design: never start a
    second while one is alive. `exec` has no time limit of its own: run
    each under one sized to the step (a script on a large design can
    rightly run for minutes), with your command tool's timeout or
    `timeout` where the shell has it. Ending an `exec` does not end its
    script, which keeps changing the board: after ending one, restart
    the session before you send another.
  - A session can lose its connection with all of this kept: on a large
    design the session's own handling of one request can hold the loop.
    Restart, send the step in smaller requests, and if it still drops,
    stop looking for the fault in your script: `jitx-bug-report`.
- To restart a session, stop it and read the result as written.
  `stopped: True` means a session took the request. `stopped: False`
  means nothing was stopped: no session is running, or one that is still
  starting or has lost its connection did not receive the request. Run
  `--stop` under a time limit as well: it waits behind a script that is
  still running, so end a `--stop` that passes its limit and treat it as
  `stopped: False`. Then end the process you started and no other. Take
  its pid from the design's own file, `.jitx/<design>.pid`, and run
  `ps -o command= -p <pid>`. If it shows this design's
  `jitx design session`, `kill <pid>` and start the new session only
  once `kill -0 <pid>` fails. If it shows nothing, or another program,
  that session has already ended. With no pid on file you cannot tell
  that none is left: ask the user before starting another.
  Never pick a session by name (`pgrep -f`, `pkill`): the pattern also
  matches other designs' and other projects' sessions. A session you did
  not start is the user's: ask before ending it.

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

Signatures, handles, rejection kinds, read-back paths: `references/api.md`.

## Read back and check after every batch

Accepted is not done: routes realize in the background, can come out
blocked, and later copper can push earlier routes into blocked.

```bash
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_report.py              # state.json
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_report.py -f issues_all
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py              # checks.json
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py -f pin_ends
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_checks.py -f pair_sides
jitx design exec my_pkg.main.MyDesign <skill>/scripts/layout_clearance.py           # clearance.json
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
| `pad_exits` | lead-pad routes leaving across a long side toward a neighbour (`references/general-pnr.md`, Pad exits) |
| `pair_sides` (`-f pair_sides`) | each pair insertion's sides from its legs' copper: `sides_right`, `swapped`, `legs_missing`, `undetermined` (with a reason); the insertion's position and its legs' ends (`references/api.md`, Differential pairs, for what to do) |
| `circuitousness`, `loops`, `decap_vias`, `power`, `power_paths` | placement and routing quality (`references/general-pnr.md`) |
| `issues_all` | every constraint result with its margin, and the issue groups met and not met by category; SI passes or fails here, never on your own estimates (`references/si-pnr.md`) |
| `layout_clearance.py` | each checked route against other nets' routes, vias, pads, control points, copper shapes and pour fills on its layer, at the clearance the runtime resolves for each pair; each spot closer than that, worst first, with the rule or routing structure that sets it; those under 1 um short, listed apart as `router_rounding`; net names that match no route (`unrouted` when the net exists, else `unmatched`) |

`rd.issues()` does not report clearance, and the router can lay a trace
closer to other copper than the clearance in force, between two of your
own routes included. Run `layout_clearance.py` after routing and after
every re-tune, with `clearance.nets` in the checks config set to the nets
you routed. To repair a finding, end the leg at a `route_point`
(`pair_point` for a pair route) on a path clear of the other copper and
route on from it: a turn only picks a side, and the router pulls the route
tight again (`references/api.md`, route). Run it again after each repair,
and report each finding's source with it. Write a scorer for anything else
you are optimizing and run it every batch.

## Build

1. Write down what you plan against, each with its source: widths,
   clearances, routing structures, `ShortTrace` pairs, topologies, bounds,
   vias, stackup, power nets. With `constraints`, check it against
   the width and clearance in force on each class's first requested route
   (blocked or not). If the constraints a task needs are missing, hand
   off to `jitx-layout-constraints` or
   `jitx-interconnect-constraints`. `ideal_parts` in the report: tell the
   user and place around them only if they agree. A plane pour the stackup
   leaves open is the user's call; if you cannot ask, add one and say so.
2. Floorplan by blocks, connectors on their edges facing out
   (`general-pnr.md`, Floorplan by blocks). Place each block's circuit at
   its region's origin (Session, above).
3. Via plan: each non-pool connection's layer and its 0, 1 or 2 vias,
   each at the end pad it serves (`general-pnr.md`, Via plan). For an interface
   under SI constraints, one pin assignment for the whole interface first
   (`si-pnr.md`).
4. Block by block: place; once a pool's ends are placed, select its pins
   (`general-pnr.md`) and plan its vias, before routing any of it; route
   tight connections and plane vias, then pours and local routes; check
   the block (`scope` in the checks config) before the next.
5. Placement review, then between blocks, then bulk (`general-pnr.md`, Routing).
6. Sanity pass, below.

## Edit

The user's changes are the brief. Treat everything they placed, moved,
routed or deleted as fixed unless they ask otherwise.

1. Restart a session that was open while the user edited (it can read
   positions, route ends and pour pieces that are not the board's), or
   start one. Run `layout_report.py` and read `changed` and the checks to
   see what the user did and what it broke.
2. Change only what was asked, plus what the request forces (a route
   blocked by a part the user moved). Do not rerun the build scripts: they
   would undo the user's work. Write a small script for the change.
3. Do not delete or move objects you did not make in this task: ask.
4. Read back, and tell the user what changed, what their
   edit broke that you did not fix, and any check that got worse.

## Sanity pass

Before calling a build or an edit done, look at the board the way a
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
- `layout_clearance.py` met on the nets you routed; a met issues report is
  not a clearance check. Report each `router_rounding` entry as a router
  finding; they do not block done.
- No overlapping parts; each pour one piece.
- Report shortfalls first. Do not say done while anything the user asked
  for is unrouted, unmeasured or failing; say what is left and what blocks
  it. Then: the rules planned against with their files, requests that set a
  width or space, pads that share a via, what each pour joins and why,
  ideal parts the user accepted, routes tagged or left to tag, tag
  rules, limitations that applied, and what you
  checked and what you did not.

Write rules and `Tag` classes through `jitx-layout-constraints`, not
from here; tag layout objects here.
