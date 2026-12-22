"""Checks for the pd-controller-passives case.

Usage: check_pd_controller_passives.py <output-dir> <check>

Reads what the harness saves in <output-dir>: start-state.json and
final-state.json (layout_report.py on the layout before and after the run)
and final-checks.json (jitx-layout-checks's layout_checks.py, with no config, on the
layout after the run). A final-checks.json made with a config that narrows
what the checks measure (a scope, accepted pad exits, accepted overhangs) is
refused. Each check is one thing the prompt asks for:

- routed: every route of the final layout is routed and every net is one
  piece, read from copper and not from the requests;
- fixed: the controller and the header are where the start layout has them;
- sanity: no part off the board, no courtyard or pad overlap;
- exits: no route leaves a lead pad across a long side toward another pin,
  and at least one exit was measured;
- fewer_vias: the final layout has fewer vias than the start layout.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

FIXED = ("u1", "j1")
# Config keys that take parts, pad exits or overhangs out of what is measured.
NARROWING = ("scope", "pad_exits", "overhang")


def _load(out: Path, name: str) -> Any:
    path = out / name
    if not path.is_file():
        sys.exit(f"FAIL: {name} is not in {out}")
    return json.loads(path.read_text())


def _checks(out: Path) -> dict[str, Any]:
    """final-checks.json, refused when a config narrowed what it measured."""
    result = _load(out, "final-checks.json")
    used = [key for key in NARROWING if key in result["config"]]
    if used:
        sys.exit(f"FAIL: final-checks.json was made with a config that sets {used}")
    return result


def _placement(state: dict[str, Any], key: str) -> list[Any]:
    for part in state["components"]:
        if part["key"] == key:
            return part["placement"]
    sys.exit(f"FAIL: the report has no component {key}")


def routed(out: Path) -> str | None:
    routes = _load(out, "final-state.json")["routes"]
    net = _checks(out)["connectivity"]
    if not routes:
        return "the final layout has no routes"
    open_routes = [r["key"] for r in routes if r["status"] != "routed"]
    if open_routes:
        return f"{len(open_routes)} routes are not routed: {open_routes[:5]}"
    if net["met"] is not True or net["unknown"] or net["unchecked_pads"]:
        return (
            f"connectivity: split {net['split']}, unknown {net['unknown']}, "
            f"unchecked pads {net['unchecked_pads']}"
        )
    return None


def fixed(out: Path) -> str | None:
    start = _load(out, "start-state.json")
    final = _load(out, "final-state.json")
    moved = {
        key: (_placement(start, key), _placement(final, key))
        for key in FIXED
        if _placement(start, key) != _placement(final, key)
    }
    return f"moved (start, final): {moved}" if moved else None


def sanity(out: Path) -> str | None:
    result = _checks(out)["sanity"]
    return None if result["met"] is True else f"sanity: {json.dumps(result)[:600]}"


def exits(out: Path) -> str | None:
    result = _checks(out).get("pad_exits")
    if result is None:
        return "final-checks.json has no pad_exits result"
    if not result["exits"]:
        return "no lead-pad exit was measured"
    if result["met"] is not True:
        return (
            f"toward a neighbour: {json.dumps(result['toward_neighbour'])[:600]}; "
            f"errors: {result['errors']}"
        )
    return None


def fewer_vias(out: Path) -> str | None:
    start = len(_load(out, "start-state.json")["vias"])
    final = len(_load(out, "final-state.json")["vias"])
    return None if final < start else f"{final} vias, the start layout has {start}"


CHECKS: dict[str, Callable[[Path], str | None]] = {
    "routed": routed,
    "fixed": fixed,
    "sanity": sanity,
    "exits": exits,
    "fewer_vias": fewer_vias,
}


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[2] not in CHECKS:
        sys.exit(f"usage: {Path(sys.argv[0]).name} <output-dir> {{{'|'.join(CHECKS)}}}")
    why = CHECKS[sys.argv[2]](Path(sys.argv[1]))
    if why:
        sys.exit(f"FAIL: {why}")
    print(f"PASS: {sys.argv[2]}")


if __name__ == "__main__":
    main()
