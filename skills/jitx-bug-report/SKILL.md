---
name: jitx-bug-report
description: "Use when the user asks to report a JITX bug, file a ticket with JITX, request a feature, contact JITX support, or send a support or diagnostics bundle, and when a jitx command, the runtime or a design session fails in a way no JITX skill explains. Writes a short report (type, description, trying, expected, observed, steps to reproduce, versions), asks before anything is sent, and files it with jitx support request. A build error, blocked route or failed check a JITX skill explains goes to that skill."
---

# JITX bug reports

Write a short report, show it to the user, and file it only on their answer.

## First, rule out the known causes

The skill that owns the failure may already explain it: the base `jitx` skill for builds, the runtime and version mismatches (Running designs, Supported versions); `jitx-interactive-layout` for sessions, blocked routes and lost connections (Session, Limitations); `jitx-code-layout` for copper that did not realize. If its fix works, there is nothing to report. With no project in reach to check, ask the user whether they already checked that the build is current, that the runtime is running at jitx's version, and that the session had finished starting.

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
Versions: jitx <jitx --version>, runtime <"version" from jitx runtime introspect>
```

- Type: behaviour that contradicts the documentation or the docstring is a bug. Behaviour that matches them and is still in the way is a feature request.
- Description: no source-code tour, run counts, history or theories. For example: "Looking up the pins of each port in the schematic reverse flow takes so long on large components that the interactive session disconnects on a timeout."
- Reproduce: cut the project down to what still shows the failure, run it once more, and paste what that run printed. With no project in reach, write the user's own steps as they gave them.
- Fill each field from the conversation or from a command you ran. Ask the user for what is left, in the same message as the bundle question below; never invent it. A report you show or file carries no placeholder and no notes about your own process.

## The bundle

`jitx support bundle` zips the project folder, with the saved layout under `designs/` and `.jitx/` (it leaves out `.git`, virtual environments, caches, directories named `build` or `dist`, `.env` and key files, files over 50 MB, and names listed in `exclude` under `[tool.jitx]` in `pyproject.toml`); the runtime's state and config; environment variables including `HOME`, `USER`, `PATH` and `SHELL`, and OS details; and the user's JITX account name, email, team name and device id.

Always offer a bundle. In one message, show the report, say in a sentence what a bundle holds, and ask the user to choose:

1. File it with the bundle uploaded to JITX (`--submit --project <project root>`).
2. File it, and build the bundle on this machine for the user to send over their own secure channel (`--project <project root>`, no `--submit`). The ticket text then also gives the bundle's local path.
3. File the report text only (neither flag).

The message says that uploading a bundle is not an ITAR-compliant process, and that the report text is sent to JITX in every choice.

Only the user's answer to this message counts, also when they agreed to a bundle or to filing earlier in the conversation. Until they answer, run no `jitx support` command except with `--help`. File only report text the user has seen: when their answer adds or changes a fact, put it in, show the finished report, and file on their yes to that text; the bundle choice they gave stands. File with the flags of their choice:

```bash
jitx support request --title "<title>" --description-stdin --yes < report.txt
```

`--yes` answers the CLI's own confirmation, which an agent cannot reach; the user's answer is that confirmation. Tell the user what the command printed.

## Older jitx

If `jitx support request --help` does not list all of `--submit`, `--project`, `--description-stdin` and `--yes`, or there is no `jitx support`, run no `jitx support` command at all, because that `jitx` can upload a bundle without asking: give the user the report text to send to JITX support themselves.
