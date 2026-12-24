---
name: jitx-install
description: "Install and set up JITX for Python PCB design: the supported versions, the venv and pip installs of jitx, jitxlib-standard, jitxlib-parts and jitxexamples, a new or existing project (jitx project layout init, the parts provider chain, approved parts, the parts lock and parts gates), auth and license (jitx auth show, login, refresh, install-token), installing the runtime and matching its version to jitx, and starting and verifying it. Use to install JITX, set up a project or its environment, move a project to the supported release, fix NoChainConfigured, ResolutionImpossible, a LauncherError, a runtime version mismatch or jitx find reporting import failed, or ask which versions the skills support. Once the environment works, the CLI, builds, viewers, code quality and introspection go to jitx; a whole board to jitx-project-builder; JLCPCB packages to jitx-jlcpcb; mechanical CAD packages to jitx-mechanical; a failure no skill explains to jitx-bug-report."
---

# JITX install

Set up here before any other JITX skill: they assume a working runtime and the versions below. Invoke the base `jitx` skill as well: its code rules hold for every JITX skill, and it owns the CLI, builds and viewers.

## Supported versions

Bundle 2.1.0 targets JITX 4.8. This table is the only place the skills name supported versions; the install commands below apply them, and the other skills assume them.

| Package | Release | Install with |
|---|---|---|
| `jitx` (framework and CLI) | 4.8.0 | `"jitx>=4.8,<4.9"` (Step 1) |
| JITX runtime | 4.8.0 | `jitx runtime install` (Step 4); its major.minor must match `jitx` |
| `jitxlib-standard` | 4.8.0 | `jitxlib-standard` (Step 1); it requires `jitx>=4.8,<4.9` |
| `jitxlib-parts` | 2.1.0 | `"jitxlib-parts>=2,<3"` (Step 1) |
| `jitxlib-jlcpcb`, JLCPCB boards only | 4.1.0 | `"jitxlib-jlcpcb>=4,<5"` (`jitx-jlcpcb`, once the user chooses JLCPCB) |
| `jitxexamples` | 2.3.0 | `--no-deps "jitxexamples>=2.3,<2.4"` (Step 1) |
| `jitxlib-mechanical`, mechanical CAD only | 0.3.0 | `pip install "jitxlib-mechanical==0.3.0"` (`jitx-mechanical`) |
| `jitxlib-step`, board STEP export only | 0.2.0 | `pip install "jitxlib-step==0.2.0"` (`jitx-mechanical`) |
| `jitxlib-layout-tools`, interactive layout only | 0.1.0 | `pip install "jitxlib-layout-tools>=0.1,<0.2"` (`jitx-interactive-layout`); it requires `jitx>=4.8.1,<4.9`, so installing it moves `jitx` to 4.8.1 (the runtime stays 4.8.0) |

- Every name the skills tell you to import resolves on these package releases, and every docs.jitx.com URL they give returned a page when checked for this bundle.
- Observed results in the skills (measured values, messages, what a build realized or rejected) come from pre-release builds or earlier releases and were not re-run on these releases, so your install can behave differently.
- Where the installed package differs from these pages, follow the package and verify every import with `pyright`.

Commands are bash. In Windows PowerShell: use `python` for `python3`, activate with `.\.venv\Scripts\Activate.ps1`, write the `[ ... ] ||` guards as `if (-not (Test-Path ...))` and `grep -q` as `Select-String -Quiet`, and clear a `$env:VAR=` setting with `Remove-Item Env:VAR` when it should apply to one command.

## Install

### Step 1: CLI and packages

In an existing project, activate its venv, read `jitx --version` (with no venv, the `jitx` bound in its `pyproject.toml`), and ask before moving it to another line. On a yes, first change the bounds an earlier bundle wrote there to the table's (`jitx>=4.6,<4.7` to `jitx>=4.8,<4.9`, and the `jitxexamples` bound where its `dependencies` list one): Step 2's install fails with `ResolutionImpossible` while either stands, and until it runs pip may report that the project requires the old `jitx`.

```bash
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate          # Git Bash on Windows: .venv/Scripts/activate
python -c 'import sys; assert sys.version_info >= (3, 12), sys.version'
pip install "jitx>=4.8,<4.9" jitxlib-standard "jitxlib-parts>=2,<3" ruff pyright
pip install --no-deps --upgrade "jitxexamples>=2.3,<2.4"
pip install "eseries>=1.2.1,<2"   # jitxexamples imports it; the lines above don't bring it
jitx --version
```

`jitx` brings the framework and CLI but no `jitxlib`: `jitxlib-standard` gives `jitxlib.landpatterns`, `.symbols`, `.protocols`, `.bundles`, `.via_structures` and `.physics`; `jitxlib-parts` the `Resistor`/`Capacitor`/`Inductor` queries; `jitxlib-jlcpcb`, only once the user chooses JLCPCB (`jitx-jlcpcb`), its substrates and parts. `jitxexamples` holds the worked patterns, example components and example parts CSV the other skills point at; `--no-deps` keeps its own pins off the project's packages. pip may then report that `jitxexamples` requires a `jitxlib-jlcpcb` that is not installed: expected, so install nothing for it. It is a project dependency only when the design imports it (`jitx-layout-constraints`); listed there, it installs `jitxlib-jlcpcb`, whose parts chain answers the queries of a project that names none (Step 2).

If the assertion fails, recreate `.venv` with Python 3.12 or newer.

### Step 2: Project

```bash
[ -f pyproject.toml ] && grep -q jitx pyproject.toml || jitx project layout init   # ask first if files other than .venv exist
pip install -e . "jitx>=4.8,<4.9" jitxlib-standard "jitxlib-parts>=2,<3"
python -c "import jitxlib.landpatterns, jitxlib.parts"
```

`jitx project layout init` writes a flat `<ns>/` package (not `src/<ns>/`) and `pyproject.toml`. Change its `jitx>=4.4.0,<5` to `jitx>=4.8,<4.9`; add `jitxlib-parts>=2,<3` to `dependencies`. Without `pip install -e .`, `jitx find` exits 0 listing no designs (`import failed: ModuleNotFoundError`).

Name a provider chain in `pyproject.toml`: without one, queries raise `NoChainConfigured`, unless an installed package publishes one (as `jitxlib-jlcpcb` does). Commit `parts/approved-parts.csv` (user-approved parts only) and the build-written `parts.lock.json` (never hand-made). If the user has none, copy in the example CSV from `jitxexamples` (`jitx-project-builder` Phase 0), telling them it is not an approval:

```toml
[tool.jitx.parts]
chain = ["csv:parts/approved-parts.csv", "ideal"]
```

`ideal`, last, synthesizes unorderable `IDEAL-...` parts so the design builds before approval, silently answering most queries the CSV cannot. Before calling it done, pass `jitx build <design>` and `jitx design export parts-check <design> --fail all`, and check that no MPN starts with `IDEAL-`: the parts check passes an ideal part. Take an `IDEAL-` part to the user; change a value or rating only with their sign-off. On the stand-in, the user approves the final build's MPNs or supplies a list. Read parts and `IDEAL-` MPNs from the design, never from the lock. Run the base `jitx` skill's [`prune_lock.py`](../jitx/scripts/prune_lock.py), excluding test designs, after removing a component or running tests, and before committing the lock. Never delete the whole lock once parts are placed, routed or approved without the user's say-so. Lock care: [`parts-lock.md`](../jitx/references/parts-lock.md). Docs: https://docs.jitx.com/en/latest/essentials/design/parts.html

The scaffold skips `git init` (do it and say so). Its `.gitignore` keeps the built design directory tracked on purpose: do not broaden it.

### Step 3: Auth

`jitx auth show` prints `Authorized: yes | no`. On `no` with a token on disk, `jitx auth refresh` renews it headlessly. With no account on disk, stop and ask the user to sign in: `jitx auth login` (opens a browser), the VSCode JITX sidebar, `jitx auth login --email <email> --password-stdin` for password accounts, or `jitx auth install-token` for a token a team admin exported. `LauncherError: no JITX runtime found` means none is installed: do Step 4's install, then return. `LauncherError: ... did not produce valid JSON` usually means `JITX_ROOT` points at a dev build: unset it, retry, and tell the user.

### Step 4: Runtime

Each project runs its own runtime daemon (socket: `.socket.jitx`).

```bash
jitx runtime introspect | grep '"version"'; jitx --version     # major.minor must match
grep jitx_version .jitx/runtime.json 2>/dev/null               # the running daemon, if any
```

A mismatch fails like a code bug. If `introspect` fails or any major.minor differs, ask first: the switch applies to every project on the machine. Honor a pin in `$JITX_RUNTIME_VERSION`, a `jitx.version` file or `mise.toml` with `--version`, then run `jitx runtime install`. A pre-release `X.Y.ZrcN` needs `--version X.Y.Z-rc.N --testing`, or it can get a production runtime. Install doesn't touch a running daemon: `jitx runtime stop` here (other projects need it too: tell the user), then repeat the check. Start only once it passes; if it cannot, report a blocker:

```bash
jitx runtime status | grep -q reachable || jitx runtime start --background
```

`jitx runtime status` exits 0 either way: read its text (`reachable at ws://...` or `not running`).

### Step 5: Verify

`jitx runtime status` reads `reachable`, and `jitx find` lists the designs with no `import failed` line. On later runs, repeat Step 4's check and gated start, then this check.

**Missing-dependency rule.** If the runtime won't start, `jitx find` errors, or a required import is missing, stop and report a blocker. Never drop or substitute a design requirement to get past it.
