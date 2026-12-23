---
name: jitx-design-session
description: "Use when running Python against a live JITX design through jitx design session and jitx design exec: starting a session in the background with its pid on file, waiting for it with --ready, writing a script exec can run (def main(rd), the event loop, nothing left running, no StopIteration), running exec under a time limit, an exec that fails with message could not be delivered or never returns, a session that drops on a large batch, and restarting or stopping a session without touching another design's. Placing and routing with rd.layout requests belong to jitx-interactive-layout; reading the layout back and checking it to jitx-layout-checks; installing the runtime and matching its version to jitx-install; builds, viewers and the rest of the jitx CLI to the base jitx skill; a session failure no skill explains to jitx-bug-report."
---

# JITX design session

A design session holds a design loaded in the runtime so that scripts run
against it with `jitx design exec`. `jitx-interactive-layout` and
`jitx-layout-checks` run every script through one; this skill starts it,
keeps it answering, restarts it and stops it. Invoke the base `jitx` skill
and, for setup, `jitx-install` first.

## Limitations

Work around these and say where they affected the result.

- One copy of a thing loaded at a time: a second load breaks the
  session's Python state. If `exec` starts failing unexplained, restart the
  session. A failure that a restart and this skill do not explain:
  `jitx-bug-report`.
- A batch can stall the session until it loses its connection to the
  runtime (below): a thousand deletes can, and on a large design
  so can ten per batch with a `sync` between, or one batch of envelope
  changes. No safe size is known: keep batches to tens, and after a drop
  restart and read back before resending; the runtime keeps the batch.
- Building the design while its session is up can drop the session
  (seen twice with `jitx build` on a board with a 1,369-ball FPGA, jitx
  4.8.1, runtime 4.8.0). Stop the session before any build of the
  design, `check.py --build` and `jitx build-all` included, and start it
  again after.

## Session

```bash
mkdir -p .jitx
jitx design build my_pkg.main.MyDesign        # if exec reports the board outdated: stop the session first
# One command line: the session in the background, its pid kept for a restart.
jitx design session my_pkg.main.MyDesign > .jitx/my_pkg.main.MyDesign.log 2>&1 & echo $! > .jitx/my_pkg.main.MyDesign.pid
jitx design session --ready my_pkg.main.MyDesign              # under a time limit; ready: True once scripts can run
jitx design exec my_pkg.main.MyDesign scripts/place.py        # runs main(rd)
jitx design exec my_pkg.main.MyDesign scripts/place.py -f fix # runs fix(rd)
jitx design session --stop my_pkg.main.MyDesign
```

- Needs `jitx runtime start --background`. One session per design.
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
- `rd.root` is the design tree, `rd.layout` takes requests, `rd.query(T)`
  yields `(trace, obj)`, `rd.nets.find(pad)` gives a net, `rd.issues()` the
  report. The return value prints as JSON; keep it small.
- `exec` does not put the script's folder on the import path; add it with
  `sys.path.insert`.
- A script that only reads the board to answer a question is a probe:
  keep it in `.jitx/probes/`, outside the code checks and the review
  (base `jitx` skill, Writing good code).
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
    Restart, read back what the runtime kept, send the rest in smaller requests, and if it still drops,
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
