---
name: jitx-bug-report
description: "Use when the user asks to report a JITX bug, file a ticket with JITX, request a feature, contact JITX support, or send a support or diagnostics bundle, and when a jitx command, the runtime or a design session fails in a way no JITX skill explains. Writes a short report (type, description, trying, expected, observed, steps to reproduce, versions), asks before anything is sent, and files it with jitx support request. A build error, blocked route or failed check a JITX skill explains goes to that skill."
---

# JITX bug reports

Write a short report, show it to the user, and file it only on their answer.

## First, rule out the known causes

The skill that owns the failure may already explain it: the base `jitx` skill for builds (Running designs); `jitx-install` for the runtime and version mismatches (Runtime, Supported versions); `jitx-design-session` for sessions and lost connections (Session, Limitations); `jitx-interactive-layout` for blocked routes; `jitx-code-layout` for copper that did not realize, or that was laid inside its clearance from a sketch that was not a legal route (Route.Sketch). If its fix works, there is nothing to report. With no project in reach to check, ask the user whether they already checked that the build is current, that the runtime is running at jitx's version, and that the session had finished starting.

## The report

The Description is the report: one sentence, two at most, naming what the product does wrong or slowly, on what, and what that costs the user. For example: "Looking up the pins of each port in the schematic reverse flow takes so long on large components that the interactive session disconnects on a timeout." The other fields take one line each, the whole report stays under 150 words, and nothing else goes in:

```
Title: <the failure in a few words>
Description: <the sentence above>
Type: bug | feature request
Trying to: <what the user was doing>
Expected: <what should have happened>
Observed: <the exact error text, or the one measured number>
Reproduce: <the smallest project and command that still show it>
Versions: jitx <jitx --version>, runtime <"version" from jitx runtime introspect>
```

- One report per cause. A timeout, a dropped connection or a command that did not take effect is often what a slow or failed step costs. Name that step in the Description, with the consequence as a clause, only when a measurement, a traceback or a log line shows it; otherwise describe what was slow or failed as the user met it. Never guess a cause. A second symptom of the same cause adds at most a clause to the Description, never a second report.
- Read the product's output literally before calling it wrong: `stopped: False` says the session was not stopped. The report is then about why it could not be stopped, or about documentation that says otherwise, and the Description says which.
- Expected is something the product can do in general. "A session keeps its connection whatever its scripts do" is not: a session that stops answering is dropped, because a busy one looks the same as a stuck one. When that is the only expectation you can write, write it about the step that was slow or failed (it completes, or completes in a time the user gave or you measured), or write a feature request.
- Type: behaviour that contradicts the documentation or the docstring is a bug. Behaviour that matches them and is still in the way is a feature request.
- Leave out the source-code tour, run counts, timings beyond the one number, history, theories and what you ruled out. Evidence goes in the bundle or stays with the user, not in the text.
- Reproduce: cut the project down to what still shows the failure, run it once more, and give the command and the one line of its output that shows the failure. With no project in reach, write the user's own steps as they gave them.
- Fill each field from the conversation or from a command you ran. Ask the user for what is left, in the same message as the bundle question below; never invent it. A report you show or file carries no placeholder and no notes about your own process.

## The bundle

`jitx support bundle` zips the project folder, with the saved layout under `designs/` and `.jitx/` (it leaves out `.git`, virtual environments, caches, directories named `build` or `dist`, `.env` and key files, files over 50 MB, and names listed in `exclude` under `[tool.jitx]` in `pyproject.toml`); the runtime's state and config; environment variables including `HOME`, `USER`, `PATH` and `SHELL`, and OS details; and the user's JITX account name, email, team name and device id.

Always offer a bundle. In one message, show the report, say in a sentence what a bundle holds, and ask the user to choose, with the first marked as the default:

1. File it with the bundle uploaded to JITX (`--submit --project <project root>`).
2. File it, and build the bundle on this machine for the user to send over their own secure channel (`--project <project root>`, no `--submit`). The ticket text then also gives the bundle's local path.
3. File the report text only (neither flag).

The message says that uploading a bundle is not an ITAR-compliant process, and that the report text is sent to JITX in every choice. The default is a recommendation: a reply that names no choice ("yes, file it") gets the question again.

Only the user's answer to this message counts, also when they agreed to a bundle or to filing earlier in the conversation. Until they answer, run no `jitx support` command except with `--help`. File only report text the user has seen: when their answer adds or changes a fact, put it in, show the finished report, and file on their yes to that text; the bundle choice they gave stands. File with the flags of their choice:

```bash
jitx support request --title "<title>" --description-stdin --yes < report.txt
```

`--yes` answers the CLI's own confirmation, which an agent cannot reach; the user's answer is that confirmation. Tell the user what the command printed.

## Older jitx

If `jitx support request --help` does not list all of `--submit`, `--project`, `--description-stdin` and `--yes`, or there is no `jitx support`, run no `jitx support` command at all, because that `jitx` can upload a bundle without asking: give the user the report text to send to JITX support themselves.
