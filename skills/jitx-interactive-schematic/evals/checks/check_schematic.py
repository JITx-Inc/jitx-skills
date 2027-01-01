"""Deterministic checks for jitx-interactive-schematic eval cases.

    python3 check_schematic.py <output> <check>

<output> is a case's output directory. The harness writes into it, outside
the runner's control: ``start-state.json`` (``schematic_report.py``'s
``state.json`` before the run) and ``state.json`` and ``checks.json`` (the
same report after it). Exit 0 when the check holds, 1 when it does not, 2 on
a usage error or a missing file.

Checks:

    netlist      every net reaches the same pins after the run as before
    rules        no mirrored transistor, turned net symbol, unlabelled piece
                 of a net, or wire through a symbol
    fits         no top-level group overlaps another or reaches past its frame
    titled       every sheet has a title
    support      no support part is on a sheet without its IC
    four_way     no four-way junction is left
    unchanged    no symbol moved, turned, flipped or changed sheet
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def load(output: Path, name: str) -> Any:
    path = output / name
    if not path.exists():
        print(f"missing {path}", file=sys.stderr)
        sys.exit(2)
    return json.loads(path.read_text())


def report(failures: list[str]) -> int:
    for line in failures[:40]:
        print(line)
    return 1 if failures else 0


def netlist(output: Path) -> list[str]:
    start = load(output, "start-state.json")["netlist"]
    end = load(output, "state.json")["netlist"]
    out = []
    for net in sorted(set(start) | set(end)):
        a, b = set(start.get(net, [])), set(end.get(net, []))
        if a != b:
            out.append(f"{net}: lost {sorted(a - b)}, gained {sorted(b - a)}")
    return out


def rules(output: Path) -> list[str]:
    c = load(output, "checks.json")
    out = [f"mirrored transistor {r}" for r in c["mirrored_transistors"]]
    out += [f"turned net symbol {s['net']} on sheet {s['sheet']}" for s in c["turned_net_symbols"]]
    out += [f"unlabelled piece of {p['net']}" for p in c["unlabelled_pieces"]]
    out += [f"wire of {w['net']} through {w['symbol']}" for w in c["wires_through_symbols"]]
    return out


def fits(output: Path) -> list[str]:
    c = load(output, "checks.json")
    out = [f"{g['groups']} overlap on sheet {g['sheet']}" for g in c["group_overlaps"]]
    # A symbol bigger than the sheet cannot be fixed from the schematic.
    out += [
        f"{g['group']} past the frame of sheet {g['sheet']}"
        for g in c["off_frame"]
        if not g.get("larger_than_sheet")
    ]
    return out


def titled(output: Path) -> list[str]:
    return [
        f"sheet {s['index']} has no title"
        for s in load(output, "state.json")["sheets"]
        if not (s["title"] or "").strip()
    ]


def support(output: Path) -> list[str]:
    return [
        f"{p['ref']} on sheet {p['sheet']}, its ICs on {p['ics']}"
        for p in load(output, "checks.json")["support_off_sheet"]
    ]


def four_way(output: Path) -> list[str]:
    return [
        f"{p['net']} at {p['at']} on sheet {p['sheet']}"
        for p in load(output, "checks.json")["four_way"]
    ]


def unchanged(output: Path) -> list[str]:
    def key(s: dict[str, Any]) -> str:
        return f"{s['ref'] or s['path']}#{s['unit']}"

    fields = ("at", "rotation", "mirrored", "sheet")
    start = {key(s): s for s in load(output, "start-state.json")["symbols"]}
    end = {key(s): s for s in load(output, "state.json")["symbols"]}
    return [
        f"{k} changed {[f for f in fields if start[k][f] != end[k][f]]}"
        for k in sorted(start)
        if k in end and any(start[k][f] != end[k][f] for f in fields)
    ]


CHECKS = {
    "netlist": netlist,
    "rules": rules,
    "fits": fits,
    "titled": titled,
    "support": support,
    "four_way": four_way,
    "unchanged": unchanged,
}


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[2] not in CHECKS:
        print(__doc__, file=sys.stderr)
        return 2
    return report(CHECKS[argv[2]](Path(argv[1])))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
