---
name: jitx-bug-report
description: "Use when the user asks to report a JITX bug, file a ticket with JITX, request a feature, contact JITX support, or send a support or diagnostics bundle, and when a jitx command, the runtime or a design session fails in a way no JITX skill explains. Writes a short report (type, description, trying, expected, observed, steps to reproduce, versions), asks before anything is sent, and files it with jitx support request. A build error, blocked route or failed check a JITX skill explains goes to that skill."
---

# JITX bug reports

Write a short report, show it to the user, and file it only on their yes.

## First, rule out the known causes

The skill that owns the failure may already explain it: the base `jitx` skill for builds, the runtime and version mismatches (Running designs, Supported versions); `jitx-interactive-layout` for sessions, blocked routes and lost connections (Session, Limitations); `jitx-code-layout` for copper that did not realize. If its fix works, there is nothing to report.

## The report

These fields and nothing more:

```
Title: <the failure in a few words>
Type: bug | feature request
Description: <one or two plain sentences: the problem as the user met it>
Trying to: <what the user was doing>
Expected: <what should have happened>
Observed: <the exact error text, or the measured number>
Reproduce: <the smallest project and command that still show it>
Versions: jitx <jitx --version>, runtime <jitx_version in .jitx/runtime.json>
```

- Type: behaviour that contradicts the documentation or the docstring is a bug. Behaviour that matches them and is still in the way is a feature request.
- Description: no source-code tour, run counts, history or theories. For example: "Looking up the pins of each port in the schematic reverse flow takes so long on large components that the interactive session disconnects on a timeout."
- Reproduce: cut the project down to what still shows the failure, run it once more, and paste what that run printed.

## The bundle

`jitx support bundle` zips the project folder (without `.git`, virtual environments, caches, build output, `.env` and key files, files over 50 MB, and names listed in `exclude` under `[tool.jitx]` in `pyproject.toml`), the runtime's state and config, the environment variables JITX reads, and the user's JITX account name and email.

Always offer a bundle. In one message, show the report and ask the user to choose:

1. File it with the bundle uploaded to JITX (`--submit`).
2. File it, and build the bundle on this machine for the user to send over their own secure channel (`--project <project root>`, no `--submit`; the command prints the path).
3. File the report text only (neither flag).

The ask always says: "Uploading a bundle is not an ITAR-compliant process. If the design is export-controlled, choose 2 or 3."

Never run `jitx support request`, and never pass `--submit` to any command, before the user answers in this conversation. Then file with their choice of flag:

```bash
jitx support request --title "<title>" --description-stdin --yes < report.txt
```

`--yes` answers the CLI's own confirmation, which an agent cannot reach; the user's answer is that confirmation. Tell the user what the command printed.

## Older jitx

Check `jitx --version` first. `jitx support` arrived in 4.2.0. On 4.2.0 only, `jitx support request` uploads a bundle unless given `--no-bundle`, and `jitx support bundle` uploads unless given `--no-submit --out <path>`: pass those unless the user chose option 1. Before 4.2.0 there is no `jitx support`: give the user the report to send to JITX support themselves.
