---
name: jitx-interactive-layout
description: "Use when the user asks to place components, route nets, drop vias, add pair insertions or route points, or draw pours in the open board layout from a script, so the result stays editable in the board editor: place and route a board or circuit, fan out a BGA, route DDR byte lanes, change a layout the user edited by hand, fix blocked routes or failed checks. Runs Python against a live design through jitx design session and jitx design exec, with the rd.layout requests (place, route, via, route_point, pair_insertion, region, modify, delete). Assumes the layout constraints are already in the design. Reading the layout back and checking it (route status, connectivity, issues, skew margins) belongs to jitx-layout-checks; design rules, net classes, tags and escape-width rules in code to jitx-layout-constraints; decoupling modules to jitx-circuit-builder; copper, code-placed vias, code Route objects and control points in code to jitx-code-layout; topology, timing and skew constraints to jitx-interconnect-constraints."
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
| Read back and check the layout: route status, connectivity, issues and margins, placement sanity | `jitx-layout-checks` |
| Design rules, net classes, tags, power widths, escape widths | `jitx-layout-constraints` |
| Decoupling modules | `jitx-circuit-builder` |
| Copper, code vias, code `Route`s, control points in code; drawing the realized geometry | `jitx-code-layout` |
| Topology, timing, skew, loss constraints | `jitx-interconnect-constraints` |
| provide/require pools, swapping | `jitx-pin-assignment` |
| Stackup, via definitions, routing structures | `jitx-substrate-modeler` |

`jitx-install` owns setup. `jitx.run` is experimental: check a
refused call's signature with `help(jitx.run.layout.SyncLayout)`.

## Limitations

Work around these and say where they affected the result.

- `route_ends`, `tag`, `untag`, `tags` and `constraints` are not in every
  `jitx`: test `hasattr(rd.layout, "route_ends")`. Otherwise take pads
  from `provide`/`require`, rules from the source, and list routes to tag.
- One copy of a thing loaded at a time: a second load breaks the
  session's Python state. If `exec` starts failing unexplained, restart the
  session. A failure that a restart and this skill do not explain:
  `jitx-bug-report`.
- A large batch, such as a thousand deletes, can stall the session until
  it loses its connection to the runtime (Session): send large work in
  batches of tens of objects, deletes included, with a `sync` between.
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

- Needs `jitx runtime start --background`.
- With a user watching, open the board view before the first batch so
  they can follow the layout (`jitx ui open --board --design <design> &`,
  base `jitx` skill, Visualizers), unless you or the caller that delegated
  the layout already opened one, and leave it open.
- Wait for each new session with `--ready` before its first `exec`: an
  `exec` sent too early fails with `message could not be delivered`. Run
  `--ready` under your command tool's time limit, sized to the load:
  seconds for a small design, over two minutes for a board with a
  thousand-ball BGA. Its `--timeout` (default 30 s) limits only the wait
  for the session to start listening, not the load.
  - `ready: False` (exit 1), or your limit passes: check the process
    (`kill -0 <pid>`). Gone: the session ended, and `.jitx/<design>.log`
    says why; fix that before starting another. Still running: it is
    loading, and a restart only starts the load again, so run `--ready`
    once more with a longer limit and `--timeout`; if that fails too, end
    the session (restart, below) and report what its log shows.
- `rd.root` is the design tree, `rd.layout` takes requests, `rd.query(T)`
  yields `(trace, obj)`, `rd.nets.find(pad)` gives a net, `rd.issues()` the
  report. The return value prints as JSON; keep it small.
- `exec` does not put the script's folder on the import path; add it with
  `sys.path.insert`.
- A session that stops answering loses its connection to the runtime, and
  a busy session looks the same as a stuck one: the script in flight
  fails or its `exec` never returns, and every later `exec` fails with
  `message could not be delivered`. The session answers from its event
  loop, so a script keeps that loop free and leaves nothing behind:
  - Write `def main(rd)`: `exec` runs a sync function in a worker thread,
    off the loop, with a blocking `rd`. An `async def main(rd)` runs on
    the loop: call nothing in it that blocks, and await between pieces of
    long computation (`await asyncio.sleep(0)`).
  - Keep the script's top level to imports and definitions: it runs on
    the loop before `main`.
  - A script returns and ends what it started: no thread, task or
    subprocess left running, and no loop or wait without a limit
    (`sync(timeout=...)`, a counted retry).
  - Let no `StopIteration` leave `main`: write `next(it, None)`, not
    `next(it)`. From a sync `main` the `exec` never returns and the
    session answers nothing after it, `--stop` included: end it by its
    pid (below).
  - One `exec` at a time, and one session per design: never start a
    second while one is alive. `exec` has no time limit of its own: run
    each under your command tool's limit, sized to the step (a script on
    a large design can rightly run for minutes). Ending an `exec` does
    not end its script, which keeps changing the board: restart the
    session before you send another.
  - A session can lose its connection with all of this kept: on a large
    design its own handling of one request can hold the loop. Restart and
    send the step in smaller requests; if it still drops, the fault is not
    in your script: `jitx-bug-report`.
- To restart a session, stop it and read the result as written:
  `stopped: True` means a session took the request; `stopped: False`
  means nothing was stopped (no session is running, or one still starting
  or disconnected did not receive it). `--stop` waits behind a running
  script, so run it under a time limit and treat one that passes it as
  `stopped: False`. Then end the process you started and no other: take
  its pid from `.jitx/<design>.pid` and run `ps -o command= -p <pid>`. If
  it shows this design's `jitx design session`, `kill <pid>`, and start
  the new session only once `kill -0 <pid>` fails; if it shows nothing or
  another program, that session has already ended. With no pid on file
  you cannot tell that none is left: ask the user before starting
  another. Never pick a session by name (`pgrep -f`, `pkill`): the
  pattern also matches other designs' and projects' sessions. A session
  you did not start is the user's: ask before ending it.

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

## Check after every batch

Accepted is not done: after every batch and every re-tune, read the
layout back and check it with `jitx-layout-checks` in the same session.
Run a scorer of your own every batch for anything else you optimize.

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
   (`general-pnr.md`, Floorplan by blocks). Place the circuit before its
   parts: give each block's circuit a placement in the source (`.at(x, y)`
   at its region's origin) and rebuild. A component in a circuit with no
   placement of its own (`.at(floating=True)`) has no frame, and its
   placement and the user's moves are lost when the session restarts. Say
   which circuits you placed.
3. Via plan: each non-pool connection's layer and its 0, 1 or 2 vias,
   each at the end pad it serves (`general-pnr.md`, Via plan). For an interface
   under SI constraints, one pin assignment for the whole interface first
   (`si-pnr.md`).
4. Block by block: place; once a pool's ends are placed, select its pins
   (`general-pnr.md`) and plan its vias, before routing any of it; route
   tight connections and plane vias, then pours and local routes; check
   the block (`scope` in the checks config) before the next.
5. Placement review, then between blocks, then bulk (`general-pnr.md`, Routing).
6. The sanity pass and the Done checks of `jitx-layout-checks`.

## Edit

The user's changes are the brief. Treat everything they placed, moved,
routed or deleted as fixed unless they ask otherwise.

1. Restart a session that was open while the user edited (it can read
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
