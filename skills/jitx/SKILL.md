---
name: jitx
description: "Base skill for JITX Python PCB design: the jitx CLI and runtime commands, builds, viewers, exports, code quality (ruff, pyright, annotations, check.py, grep gates), and design introspection (jitx.inspect, jitx.query, runtime submit). Use to build or find a design, run the runtime, open the viewer, fix a build error, or query a design. Route install, setup, auth and versions to jitx-install, design sessions to jitx-design-session, a whole board to jitx-project-builder, code self-review to jitx-code-review, components to jitx-component-modeler, wiring and passives to jitx-circuit-builder, stackups to jitx-substrate-modeler, code layout and realized geometry to jitx-code-layout, open-layout place and route to jitx-interactive-layout, checking a live layout to jitx-layout-checks, design rules, stitching, fencing, structures by tag to jitx-layout-constraints, SI constraints to jitx-interconnect-constraints, pin flexibility to jitx-pin-assignment, mechanical CAD to jitx-mechanical, and JLCPCB to jitx-jlcpcb."
---

# JITX

Set up with `jitx-install` first: it owns install, the project, auth, the runtime and the supported versions, and every sub-skill assumes a working runtime.

Commands are bash (Windows PowerShell forms: `jitx-install` [Supported versions](../jitx-install/SKILL.md#supported-versions)). On Windows, in PowerShell or Git Bash, the `&`, `pkill` and `pgrep` steps have no verified form: ask the user to run long-lived commands in their own terminal and to close viewers themselves.

## CLI

| Task | Command |
|---|---|
| List designs | `jitx find` |
| Build one / all | `jitx build <module.path.DesignClass>` / `jitx build-all` |
| Runtime | `jitx runtime start --background`, `status`, `stop`, `introspect`, `cleanup` (leaked runtimes; reports unless `--kill`) |
| Viewers | `jitx ui open --board` / `--schematic` `[--design <module.path.DesignClass>]` |
| Export | `jitx design export <plugin> <module.path.DesignClass>` |
| Script the open layout | `jitx design session <design> > .jitx/<design>.log 2>&1 & echo $! > .jitx/<design>.pid` on one command line, then `jitx design session --ready <design>` under a time limit sized to the load (`ready: True` once scripts can run), then `jitx design exec <design> script.py` (runs `main(design)`; paths start `root.`). On a traceback, report what `.jitx/<design>.log` says. End with `jitx design session --stop <design>`. `ready: False` or a passed limit (the session may still be loading), `--stop`'s result and restarting: [`jitx-design-session`](../jitx-design-session/SKILL.md#session) |
| Dependencies | `jitx project dependencies check` |
| Support | `jitx support bundle` builds a diagnostics bundle and uploads it only with `--submit`; `jitx support request` sends the report text to JITX. Ask first. A failure no skill explains: `jitx-bug-report` |

`jitx --format json <command>` gives JSON.

## Running designs

`jitx build` prints `status: ok` or a traceback and `status: error`. Results land in `designs/<module.path.DesignClass>/`: `cache/design-explorer.json` (the module tree, nets kept per module: check connectivity with tests, `jitx-circuit-builder` "Asserting connectivity in tests", not by parsing it), and `design-info/` (interactive placements). Never delete `designs/<design>` casually. A cryptic `No field with key '$_...'` after a version change means `design-info/` is unreadable by the new pairing: restore it from git and restart the runtime.

- **`--dry` is not a build.** With no runtime, `jitx build` exits 1 and offers `--dry`, which then reports `status: ok`. It misses failures such as `Public name already in use`, and never satisfies a step that asks for a build.
- **Dependency check.** Do not run the `jitx project dependencies upgrade` a build suggests: it can leave the supported versions.
- **Parameterized designs.** `jitx find` lists a `Design` whose `__init__` takes required arguments, but building it fails with `Design is parameterized but no parameters were provided`. Add a thin module-scope subclass with concrete values and build that.
- **Rebuild prompts.** Some rebuilds ask before deleting stale instances. Without a terminal the build prints `input is disabled without a terminal`, reads no piped answer, and leaves the answer to the JITX UI. The answer is the user's: relay the output; they confirm in the JITX UI while a build waits, or run `jitx build <design>` in a terminal.
- **Stalled build.** Run long builds with `PYTHONUNBUFFERED=1`. If a build shows no output and little CPU for a minute, check `jitx runtime status` in every other open JITX project, `pgrep -fl interactive-client` for accumulated clients, and what `jitx runtime cleanup` reports. Ask before stopping anything.
- **`status: ok` is not routed copper.** Realization is silent: verify geometry from Python (Introspection, `jitx-code-layout`).
- **Exports.** Exported files are fab and CAD handoffs, not verification. Other packages add exporters: `jitxlib-mechanical` adds `dxf` and `jitxlib-step` adds `step` (`jitx-mechanical`).

### Build safety: don't parallelize same-design work

Stop a design's session before building it: a build with the session up can drop it (`jitx-design-session`, Limitations).

Concurrent builds of one design share cache and output: sequence them. Different designs in one project are generally safe: the runtime serializes them.

## Visualizers

`jitx ui open --board` or `--schematic` opens the `jitx-ui` viewer on the running runtime (no runtime: exit 1). Pass `--design` from a script, and background it: it runs until the window closes. Killing the backgrounded `jitx ui open` leaves the window up: close only the viewer you opened, matched by the runtime port (`jitx runtime status`) and design, `pkill -f "jitx-ui .* <port> design/<module.path.DesignClass>$"`. Never a bare `pkill -f jitx-ui`: another viewer is an interactive editor and may hold unsaved edits.

## Writing good code

These hold for every JITX skill, on all the project's code except probes and the scripts copied from this skill. A probe, a script run against a session only to read the board back, goes in `.jitx/probes/` and gets none of them. Run the checks when a piece of work's code is written (in `jitx-project-builder`, at each task and gate), not after each edit.

- **Annotate every function's parameters and return type**, including test methods (`-> None`). No `# type: ignore` and no `# pyright:` comments: narrow, assert or annotate instead.
- **Run pyright inside the project's environment.** Without `jitx` in the interpreter, pyright reports `Import "jitx" could not be resolved`: never "fix" the imports. From outside the venv, point pyright at it with `[tool.pyright] venvPath`/`venv` or `pyright --pythonpath`.
- **Commit a ruff config and run ruff from the project root.** Exclude `.jitx` in it (`extend-exclude = [".jitx"]`). Set `line-length` explicitly if the project emits Python. `RUF012` flags class-body port arrays (`GND = [Port() for _ in range(n)]`): silence it per file in `[tool.ruff.lint.per-file-ignores]` with a comment. Moving the ports into `__init__` breaks the component.
- **Copy `scripts/check.py` and `scripts/grep_gates.py` from this skill into the project's `scripts/`** and run `python scripts/check.py <ns>/` before calling work done, and `python scripts/check.py scripts/` when the project keeps session scripts there. It runs ruff, ruff format, pyright, the grep gates and, with `--build`, a build. How to disposition a gate hit: `jitx-project-builder` [`references/completion-blocks.md`](../jitx-project-builder/references/completion-blocks.md).
- **Review by the size of the work.** Run `jitx-code-review` on complete-board tasks and on single-task work the user asks to review, or that models a component, generates design objects from a file or table, or spans modules. Review other work against the Don'ts below, after `check.py` passes, and say so in the completion.
- **Tests are scaffolding.** Test freely in `jitx.test.TestCase` (`python -m unittest discover -s tests`), with expected values from a datasheet, report, standard, requirement or formula, never the code; test designs set `parts_lock = Lock(mode=LockMode.OFF)`. Finally, delete your scaffolding tests and report what they checked and that they passed. User-requested or pre-existing tests and `TestDesign` harnesses stay. The checks that stay are `check.py`, every design build (`jitx build-all`) and a generator's `--check`.

### Don'ts

Worked counter-examples for each: `references/architectural-patterns.md`.

- **Don't key design state by hand-built strings.** `dict[str, X]` indexed by `f"TX_b{i}"` means the structural object is missing. Use lists, `@dataclass(frozen=True)`, or dicts keyed by Ports and structural objects. `@provide` mappings keyed by Port are the framework's contract, not a parallel model.
- **Don't reflect on `self` by name to find your own children.** Declare a `list` or `dict` attribute up front: `self.lanes: list[DiffPair] = [...]`.
- **Don't build an intermediate `list[dict[str, Any]]` "spec" model and iterate it to emit JITX calls.** Construct JITX objects directly.
- **Don't mutate a circuit from a free function.** Compose a `Container` or `Circuit` subclass and assign it as a member.
- **Don't restate data or logic owned by a structural object.** Query the owner: `self.substrate.signal_via[layer]`, `lp.get_pad(row, col)`.
- **Don't reinvent framework code in design code.** A banned pattern inside the framework class that owns the invariant doesn't license it on your side. Use the public API, or a public adapter on a subclass over a protected method.
- **Don't generate lookup tables or populate mutable globals at module-import time.** Class-body structural collections are fine.
- **Don't hand-assign what JITX assigns automatically**: reference designators and layer-derived names. Net names come from the field that stores the net, or `name=` (`jitx-circuit-builder`, Nets).
- **No `setattr` / `getattr`, no `type(...)` to build classes, no JITX subclass defined inside a function.** These break instantiation tracking.
- **No `type()` for type checks** (use `isinstance`), no double-underscore members, and no leading-underscore names from elsewhere; a method may call another method on its own class.

## Introspection

The design tree exists only inside an instantiation context: a `jitx.test.TestCase`, or a design submitted to the runtime. Outside one, `MyDesign()` is an `Instantiable` placeholder whose traversal yields nothing: an empty result there isn't evidence.

```python
from jitx.copper import Copper
from jitx.inspect import decompose, extract, visit
from jitx.net import Port
from jitx.query import query
from jitx.test import TestCase


class Find(TestCase):
    def test_find(self) -> None:
        design = MyDesign()   # MyDesign, MyResistor: your own classes
        for trace, port in visit(design, Port):   # str(trace.path) == "circuit.r1.p1"
            ...
        ports = list(extract(design.circuit, Port))
        p1, p2 = decompose(MyResistor(), Port)
        top = [c for _, c in query(design, Copper, filter=lambda c: c.layer == 0)]
```

- **`visit`** yields each structural match with its `Trace` (`path`, `transform`). `extract` is `visit` without the trace. `decompose` stops at direct children, traversing lists and dicts.
- **`jitx.query.query`** takes keyword-only `through`, `opaque`, `refs` and `filter` and converts objects through registered transformers, such as `Pad -> Copper`, `Via -> Copper`, `Via -> Cutout` and `Route -> Copper`; a `Pour` is already `Copper`. Results are in the source's local frame: compose `trace.transform`.
- **What the runtime knows:** `with jitx.runtime as r: rd = r.submit(MyDesign)` gives `rd.root`, `rd.query(...)`, `rd.nets.find(element)` (the `Net` the runtime assigned, or `None`) and `rd.layers`. Realized routes and pours need `r.capture(...)`. Capture semantics, verification loop: `jitx-code-layout` "Verification".

## Sub-skills

Invoke it before writing that code.

| Work | Skill |
|---|---|
| Install, project setup, auth, the runtime install and version match, supported versions | `jitx-install` |
| A whole board from requirements: PLAN.md, phases, gates, sub-agents | `jitx-project-builder` |
| A component from a datasheet, part number, pin file or footprint | `jitx-component-modeler` |
| Wiring, nets, typed ports and bundles, hierarchy, placement, passives | `jitx-circuit-builder` |
| Stackup, materials, vias, routing structures, fab rules | `jitx-substrate-modeler` |
| Pours, copper, shapes, code placement, code-placed vias and routes, realized-geometry checks | `jitx-code-layout` |
| Run a design session: start, `--ready`, `exec` scripts that keep it answering, restart, stop | `jitx-design-session` |
| Place and route in the open layout from scripts (session and exec), editable in the board editor | `jitx-interactive-layout` |
| Check a live layout: route status, connectivity, issues and margins, placement audit | `jitx-layout-checks` |
| Design rules, clearances, classes of nets by tag, power widths, pour and relief rules, stitching and fencing, routing structures applied by tag, fanout step-down | `jitx-layout-constraints` |
| Topology, SI constraints, diff pairs, protocol constraints | `jitx-interconnect-constraints` |
| provide/require, pin muxing, lane and polarity swapping | `jitx-pin-assignment` |
| Self-review of JITX code against the rules above | `jitx-code-review` |
| DXF/IDF/STEP import and export, board outlines, 3D models | `jitx-mechanical` |
| JLCPCB substrates, parts and order packet, once chosen | `jitx-jlcpcb` |
| A bug report or feature request for JITX, with or without a support bundle | `jitx-bug-report` |

One artifact goes to its sub-skill; a buildable board, to `jitx-project-builder`.

## Documentation lookup

JITX docs live at `https://docs.jitx.com/en/latest/` (LLM index: `https://docs.jitx.com/llms.txt`). For anything unfamiliar, find its page in `references/docs-index.md`, fetch and apply it. If it doesn't resolve, say so rather than proceed from memory.
