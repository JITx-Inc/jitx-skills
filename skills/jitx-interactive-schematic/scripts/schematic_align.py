"""Finds, aligns and turns things on the schematic of a design held by `jitx design session`.

Call the functions from your own script run by ``jitx design exec``:

    import runpy
    globals().update(runpy.run_path("<skill>/scripts/schematic_align.py"))

    def main(d):
        align(d, "x", "C14", "C15", step=6)   # a column under C14, 6 grid units apart
        align(d, "y", "C3", "C4", "C5")       # a row at C3's height
        rotate(d, "R11", "R12", angle=90)
        decap_rows(d, "U2", "C34", "C1*")     # a row per rail under U2, ground down
        decap_rows(d, "U1", "C3", "C4", at=(120, 80))  # a row where you say
        at_pins(d, "U2/1", "R8", "R9")        # each on a stub at the U2 pin it serves
        fan(d, "U2/1", "R11", "R12", "R15")   # dense pins: a row of upright parts
        divider(d, "U1", "R2", "R3", "C13")   # a column at U1's FB pin, R2 on top, C13 beside it
        join_labels(d)                        # nearby labels of one net joined under one
        untangle(d, "J1", "R12")              # flipped or turned where that crosses less
        rail_labels(d, "R2", "C13")           # their rail and ground pins as labels
        label_ends(d, "V3V3", "R8", "R9")     # their V3V3 ends as labels
        undo(d)                               # symbols back to the report before last
        return names(d)                       # what can be named, with positions

or from the shell, which writes that script for you:

    python <skill>/scripts/schematic_align.py <module.path.DesignClass> ls
    python <skill>/scripts/schematic_align.py <module.path.DesignClass> align x C14 C15 --step 6
    python <skill>/scripts/schematic_align.py <module.path.DesignClass> rotate R11 R12 --angle 90

Things are named like this:

- A symbol by its reference designator (``U2``), with ``/<unit>`` for a unit
  past the first (``U2/1``), or by its component path when it has none.
- A group by its path, like ``phy.ldo``; the top-level group holding the
  design's own parts is ``<root>``. Groups that share a path (a group
  made by ``split_symbols`` keeps its source's name) get ``@`` and the first
  symbol in them, ICs first, like ``phy@U2`` or ``phy@U2/1``.
- A net label or net symbol by its net's name; more than one on a net get
  ``#2``, ``#3``, … in the order they are read, like ``GND#2``.
- An annotation by its group and its number in it, like ``phy/annotation1``.

A name can be a pattern (``'C3*'``). Everything named in one call must be on
one sheet.

The first thing named is the anchor and stays put. ``align x`` gives the rest
the anchor's x (a column), ``align y`` its y (a row). ``step`` also spaces them
evenly along the line, in the order they are in now. Positions are each
thing's origin; for a group that is its SW corner. ``rotate`` gives the rest
the anchor's rotation, or turns all of them to ``angle``.

When something lands on a group, the runtime pushes that group out of the way,
which can move the anchor: read the result back.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any


ROOT = "<root>"


@dataclass
class Item:
    kind: str
    name: str
    obj: Any
    xy: tuple[int, int]
    rotation: int
    sheet: int
    text: str = ""


def _answered(fn: Callable[..., Any]) -> Callable[..., Any]:
    # Edits wait until the last report's undo or stop has an answer.
    @wraps(fn)
    def run(d: Any, *args: Any, **kwargs: Any) -> Any:
        _report()["require_answered"](str(d.name))
        return fn(d, *args, **kwargs)

    return run


def keep(d: Any, reason: str) -> str:
    """Keeps the last step although the report said ``undo``, and records
    ``reason`` in the step log. A ``stop`` (the netlist changed) cannot be
    kept."""
    report = _report()
    report["answer"](report["_out_dir"](str(d.name)) / "steps.jsonl", "keep", reason)
    return f"kept: {reason}"



def capture_schematic(d: Any) -> None:
    """Captures the design's schematic. With a py-jitx that can, the layout's
    copper is left out, which is much faster on a large routed board."""
    import inspect

    if "copper" in inspect.signature(d.capture).parameters:
        d.capture(copper=False)
    else:
        d.capture()


def items(d: Any) -> list[Item]:
    """Captures the schematic and returns everything on it that can be moved."""
    from jitx.component import Component
    from jitx.inspect import visit
    from jitx.schematic import NetLabel, NetSymbol, Schematic
    from jitx._translate.symbol import SymbolComponent, SymbolUnitIndex

    capture_schematic(d)
    schematic = Schematic.of(d)
    if schematic is None:
        raise RuntimeError("the runtime sent no schematic")
    paths = {id(c): str(t.path) for t, c in visit(d.root, Component)}
    found: list[Item] = []
    used: set[str] = set()

    def add(kind: str, name: str, obj: Any, page: Any, sheet: int, text: str = ""):
        unique, n = name, 1
        while unique in used:
            n += 1
            unique = f"{name}#{n}"
        used.add(unique)
        x, y = page.translation
        found.append(
            Item(kind, unique, obj, (int(x), int(y)), int(page.rotation) % 360, sheet, text)
        )

    groups: list[tuple[str, Any, Any, int, str]] = []

    def walk(g: Any, parent: Any, path: tuple[str, ...], sheet: int, top: bool = False):
        page = parent * g.transform
        if top or path:
            # A top-level group with no name holds the design's own parts.
            groups.append((".".join(path) or ROOT, g, page, sheet, first_ref(g)))
        for sym in g.symbols:
            assigned = SymbolComponent.get(sym)
            comp = assigned.component if assigned else None
            unit = SymbolUnitIndex.get(sym)
            index = unit.index if unit else 0
            base = (comp.reference_designator if comp else None) or paths.get(id(comp), "?")
            add("symbol", base if index == 0 else f"{base}/{index}", sym, page * sym.transform, sheet)
        prefix = ".".join(path) + "/" if path else ""
        for n, a in enumerate(g.annotations, start=1):
            text = a.text.strip().splitlines()[0] if a.text.strip() else ""
            add("annotation", f"{prefix}annotation{n}", a, page * a.transform, sheet, text)
        for cluster in g.clusters:
            net = d.nets.find(cluster)
            name = (net and net.name) or "?"
            ends = [e for w in cluster.wires for e in (w.start, w.end)]
            if cluster.label is not None:
                ends.append(cluster.label)
            seen: set[int] = set()
            for e in ends:
                if isinstance(e, NetLabel | NetSymbol) and id(e) not in seen:
                    seen.add(id(e))
                    kind = "label" if isinstance(e, NetLabel) else "net_symbol"
                    # A label on a wire moves with the wire: it can be merged
                    # but not placed.
                    add(kind, name, e, page * e.transform, sheet, "on_wire" if e is cluster.label else "")
        for child in g.groups:
            walk(child, page, path + child.name, sheet)

    def first_ref(g: Any) -> str:
        # An IC names a group better than its passives: U before the rest.
        refs = []
        for sym in g.symbols:
            assigned = SymbolComponent.get(sym)
            if assigned and assigned.component.reference_designator:
                unit = SymbolUnitIndex.get(sym)
                index = unit.index if unit else 0
                ref = assigned.component.reference_designator
                refs.append(ref if index == 0 else f"{ref}/{index}")
        refs += [r for child in g.groups if (r := first_ref(child))]
        return min(refs, key=lambda r: (not r.startswith("U"), natural(r)), default="")

    for sheet in schematic.sheets:
        for child in sheet.frame.groups:
            walk(child, sheet.frame.transform, child.name, sheet.index, True)
    # Groups that share a name are told apart by the first reference
    # designator in them, so a name keeps meaning the same group when
    # others move between sheets.
    counts = Counter(name for name, *_ in groups)
    for name, g, page, sheet, ref in groups:
        add("group", f"{name}@{ref}" if counts[name] > 1 and ref else name, g, page, sheet)
    return found


def natural(text: str) -> tuple[Any, ...]:
    """Sort key that puts C9 before C10."""
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text))


def find(d: Any, *names: str, order: str | None = None) -> list[Item]:
    """Returns the items the names match, in the order named.

    The matches of one pattern are sorted along ``order``: "x" left to right,
    "y" top to bottom.
    """
    everything = items(d)
    picked: list[Item] = []
    for name in names:
        matches = [i for i in everything if fnmatchcase(i.name, name)]
        if not matches:
            raise ValueError(f"nothing named {name!r}; names(d) lists them")
        if order == "x":
            matches.sort(key=lambda i: i.xy[0])
        elif order == "y":
            matches.sort(key=lambda i: -i.xy[1])
        picked += [i for i in matches if i not in picked]
    return picked


def names(d: Any) -> list[str]:
    """Lists everything that can be named, one line each."""
    return [
        f"{i.kind:10} {i.name:24} sheet {i.sheet} {i.xy} {i.rotation}"
        + (f" {i.text[:30]!r}" if i.text else "")
        for i in items(d)
    ]


def line_up(
    anchor: tuple[int, int], count: int, axis: str, step: int | None, current: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Returns where ``count`` items go to line up with ``anchor``.

    A column (axis "x") runs down from the anchor and a row (axis "y") to the
    right. Without ``step`` each item keeps its other coordinate.
    """
    ax, ay = anchor
    out = []
    for n in range(1, count + 1):
        x, y = current[n - 1]
        if axis == "x":
            out.append((ax, ay - n * step if step else y))
        else:
            out.append((ax + n * step if step else x, ay))
    return out


@_answered
def align(d: Any, axis: str, *names_: str, step: int | None = None) -> list[str]:
    """Lines things up with the first one named. Returns what moved where."""
    if axis not in ("x", "y"):
        raise ValueError(f"axis must be x or y, got {axis!r}")
    picked = find(d, *names_, order="y" if axis == "x" else "x")
    if len({i.sheet for i in picked}) > 1:
        raise ValueError(f"those are on different sheets: {sorted({i.sheet for i in picked})}")
    anchor, rest = picked[0], picked[1:]
    targets = line_up(anchor.xy, len(rest), axis, step, [i.xy for i in rest])
    with d.schematic.batch() as b:
        for item, xy in zip(rest, targets):
            _batch_move(b, item, xy, None)
    return [f"{i.name} -> {xy}" for i, xy in zip(rest, targets)]


@_answered
def rotate(d: Any, *names_: str, angle: int | None = None) -> list[str]:
    """Turns things to ``angle``, or to the first one's rotation."""
    picked = find(d, *names_)
    if angle is None:
        angle, picked = picked[0].rotation, picked[1:]
    with d.schematic.batch() as b:
        for item in picked:
            _batch_move(b, item, None, angle)
    return [f"{i.name} -> {angle}" for i in picked]


def turn(p: tuple[int, int], angle: int) -> tuple[int, int]:
    """Turns a point counterclockwise about the origin by a multiple of 90."""
    x, y = p
    for _ in range((angle // 90) % 4):
        x, y = -y, x
    return x, y


def stub_place(
    pin_end: tuple[int, int],
    out: tuple[int, int],
    ends: tuple[tuple[int, int], tuple[int, int]],
    reach: int,
) -> tuple[tuple[int, int], int]:
    """Returns where a two-pin symbol goes, and its rotation, to sit on a
    straight stub ``reach`` grid units out from an IC pin.

    ``pin_end`` is where the IC pin's wire starts on the page and ``out`` the
    unit vector pointing away from the IC. ``ends`` are the two-pin symbol's
    own pin ends, the first one to face the IC.
    """
    (ax, ay), (bx, by) = ends
    for angle in (0, 90, 180, 270):
        if turn((bx - ax, by - ay), angle)[0] * out[0] + turn((bx - ax, by - ay), angle)[1] * out[1] > 0:
            break
    else:
        raise ValueError("the symbol's two pins are at one point")
    tx, ty = pin_end[0] + out[0] * reach, pin_end[1] + out[1] * reach
    rx, ry = turn((ax, ay), angle)
    return (tx - rx, ty - ry), angle


def columns(offsets: list[int], pitch: int) -> list[int]:
    """Returns a column for each part along one side of an IC, so that parts
    in one column are at least ``pitch`` apart. ``offsets`` are the parts'
    positions along the side, in the order they are placed."""
    taken: list[list[int]] = []
    out = []
    for o in offsets:
        for k, col in enumerate(taken):
            if all(abs(o - p) >= pitch for p in col):
                col.append(o)
                out.append(k)
                break
        else:
            taken.append([o])
            out.append(len(taken) - 1)
    return out


@_answered
def at_pins(
    d: Any, ic: str, *parts: str, reach: int = 3, pitch: int = 3, step: int = 8, label_gap: int = 4
) -> list[str]:
    """Puts each two-pin part on a straight stub out from the IC pin it shares
    a net with. Returns what moved where.

    Use it for pull-ups, straps and series resistors; ``divider`` draws a
    divider. A label on a part's outer pin goes ``label_gap`` past it.
    A part that shares a rail with several pins takes the first one no other
    part has taken; when all are taken, parts share a pin, side by side.
    Parts closer than ``pitch`` along a side are put in columns ``step`` grid
    units apart, and a part whose spot is on another symbol moves out a
    column at a time. Ground is never the shared
    net. The IC and the parts must be on one sheet.
    """
    from jitx.inspect import visit
    from jitx.symbol import Direction, Pin
    from jitx.transform import IDENTITY

    vec = {Direction.Left: (-1, 0), Direction.Right: (1, 0), Direction.Up: (0, 1), Direction.Down: (0, -1)}

    def pin_ends(sym: Any, transform: Any) -> list[tuple[Any, tuple[int, int], tuple[int, int]]]:
        out = []
        for trace, pin in visit(sym, Pin, transform=transform):
            dx, dy = vec[pin.direction]
            t = trace.transform
            assert t is not None  # visit tracks transforms when given one
            at = t * pin.at
            end = t * (pin.at[0] + dx * pin.length, pin.at[1] + dy * pin.length)
            out.append((pin, (round(at[0]), round(at[1])), (round(end[0]), round(end[1]))))
        return out

    def net_of(pin: Any) -> str | None:
        net = d.nets.find(pin)
        return net.name if net is not None else None

    every = items(d)
    chip = next((i for i in every if i.kind == "symbol" and i.name == ic), None)
    if chip is None:
        raise ValueError(f"no symbol named {ic!r}; names(d) lists them")
    chip_page = _page(d, chip)
    chip_pins = []
    for pin, at, end in pin_ends(chip.obj, chip_page):
        out = (_sign(end[0] - at[0]), _sign(end[1] - at[1]))
        chip_pins.append((net_of(pin), end, out))
    picked = [
        i for name in parts for i in every if i.kind == "symbol" and fnmatchcase(i.name, name)
    ]
    if any(i.sheet != chip.sheet for i in picked):
        raise ValueError(f"those are not all on {ic}'s sheet {chip.sheet}")
    used: set[int] = set()
    sharing: dict[int, int] = {}
    plan = []
    for part in picked:
        local = pin_ends(part.obj, IDENTITY)
        if len(local) != 2:
            raise ValueError(f"{part.name} has {len(local)} pins, not two")
        nets = [net_of(p) for p, _, _ in local]
        # A free pin first; when every pin on the net is taken, share one
        # (a feedback divider's two resistors both meet the FB pin).
        choice = None
        for free in (True, False):
            for side, net in enumerate(nets):
                if net is None or re.search(r"GND|VSS", net, re.I):
                    continue
                for k, (n, end, out) in enumerate(chip_pins):
                    if n == net and (k not in used or not free):
                        choice = (k, side, end, out)
                        break
                if choice:
                    break
            if choice:
                break
        if choice is None:
            raise ValueError(f"{part.name} shares no net with a pin of {ic}")
        k, side, end, out = choice
        # A second part on one pin sits beside the first, not behind it,
        # so its wire does not run through the first part.
        n = sharing.get(k, 0)
        sharing[k] = n + 1
        end = (end[0] - out[1] * pitch * n, end[1] - out[0] * pitch * n)
        used.add(k)
        ends = (local[side][2], local[1 - side][2])
        plan.append((part, end, out, ends))
    # Parts on one side of the IC whose pins are too close go in columns.
    reaches = {}
    for out in {p[2] for p in plan}:
        group = [p for p in plan if p[2] == out]
        along = [p[1][1] if out[0] else p[1][0] for p in group]
        for p, col in zip(group, columns(along, pitch)):
            reaches[id(p[0])] = reach + col * step
    # A spot on top of another symbol moves out along its stub, a column
    # at a time, until it is clear.
    mine = {id(p.obj) for p in picked}
    taken = [_body(d, i) for i in every if i.kind == "symbol" and i.sheet == chip.sheet and id(i.obj) not in mine]
    moved = []
    turned: dict[str, tuple[tuple[int, int], int]] = {}
    with d.schematic.batch() as b:
        for part, end, out, ends in plan:
            r = reaches[id(part)]
            for _ in range(8):
                xy, angle = stub_place(end, out, ends, r)
                spot = _grow(_box([(xy[0] + x, xy[1] + y) for x, y in (turn(e, angle) for e in ends)]), 1)
                if not any(_hit(spot, t) for t in taken):
                    break
                r += step
            taken.append(spot)
            b.place(part.obj, xy, angle)
            turned[part.name] = (xy, angle)
            moved.append(f"{part.name} -> {xy} {angle}")
    _follow_labels(d, turned, label_gap)
    return moved


def stairs(ys: list[int], ups: list[bool], lift: int) -> tuple[list[int], list[int]]:
    """Returns each part's column (0 is nearest the IC) and the height its
    IC-side pin end goes to, for parts whose IC pins are at heights ``ys``.

    Pull-ups (``ups`` true) stand in a row ``lift`` above the highest
    pull-up pin, pull-downs in a row ``lift`` below the lowest pull-down pin.
    In each row the part whose pin is nearest the row takes the nearest
    column, so the wires of one row never cross. The two rows take the
    column order whose wires cross least.
    """
    up = sorted((i for i, u in enumerate(ups) if u), key=lambda i: -ys[i])
    down = sorted((i for i, u in enumerate(ups) if not u), key=lambda i: ys[i])
    rows = [0] * len(ys)
    if up:
        top = max(ys[i] for i in up) + lift
        for i in up:
            rows[i] = top
    if down:
        bottom = min(ys[i] for i in down) - lift
        for i in down:
            rows[i] = bottom

    def crossings(order: list[int]) -> int:
        col = {i: k for k, i in enumerate(order)}
        # The wire of a runs out level with its pin to its column, then
        # along the column to its row; it crosses b's column when b is
        # nearer the IC and a's pin is between b's pin and b's row.
        return sum(
            1
            for a in order
            for b in order
            if col[b] < col[a] and min(ys[b], rows[b]) < ys[a] < max(ys[b], rows[b])
        )

    best = min((up + down, down + up), key=crossings)
    columns = [0] * len(ys)
    for k, i in enumerate(best):
        columns[i] = k
    return columns, rows


def stubs(ys: list[int], ups: list[bool]) -> list[bool]:
    """Returns, for parts whose IC pins are at heights ``ys``, which go on a
    short stub at their pin instead of in a row: a pull-down whose pin is
    above every pull-up's, or a pull-up whose pin is below every
    pull-down's. In a row, such a part's wire would run past every part of
    the other kind. When every pull-down is above every pull-up, only the
    kind with fewer parts goes on stubs (the pull-downs on a tie)."""
    up_ys = [y for y, u in zip(ys, ups) if u]
    down_ys = [y for y, u in zip(ys, ups) if not u]
    downs = [not u and bool(up_ys) and y > max(up_ys) for y, u in zip(ys, ups)]
    ups_ = [u and bool(down_ys) and y < min(down_ys) for y, u in zip(ys, ups)]
    # When every pull-down is above every pull-up, both kinds are past the
    # other: stubbing one kind clears the way for the other's row.
    if any(downs) and any(ups_):
        if sum(ups_) < sum(downs):
            downs = [False] * len(ys)
        else:
            ups_ = [False] * len(ys)
    return [a or b for a, b in zip(downs, ups_)]


def ic_side(nets: list[str | None], on_chip: Counter[str]) -> int | None:
    """Returns the index of the net in ``nets`` (a two-pin part's) that runs
    to the IC pin it serves, or None when neither does. That is a signal
    the IC has, not ground; a rail only when the other net is not on the IC
    at all; of two, the one on fewer IC pins."""
    sides = [k for k, n in enumerate(nets) if n and n in on_chip and not _is_ground(n)]
    if not sides:
        return None
    return min(sides, key=lambda k: (bool(RAIL.match(nets[k] or "")), on_chip[nets[k] or ""]))


@_answered
def fan(
    d: Any, ic: str, *parts: str, reach: int = 4, pitch: int = 6, lift: int = 4, label_gap: int = 3
) -> list[str]:
    """Stands pull-up and pull-down resistors in rows beside the IC pins they
    serve, for pins too close together for ``at_pins``. Returns what moved
    where.

    Each part stands upright in its own column, ``pitch`` grid units apart,
    starting ``reach`` out from the pins. Pull-ups make a row above the
    pins, rail at the top; pull-downs a row below, ground at the bottom
    (``stairs`` orders the columns). The wire from each pin runs out to its
    column and turns up or down to its part. A pull-down above every
    pull-up, or a pull-up below every pull-down, goes on a short stub at
    its pin instead (``stubs``), with the rows starting past it. The label on each part's rail
    or ground pin is placed ``label_gap`` past it. The parts must serve pins
    on one side of the IC, left or right, and be on the IC's sheet. When
    other parts are in the rows' way, the rows go further out and the last
    line returned names those parts.
    """
    from jitx.symbol import Pin
    from jitx.inspect import visit

    every = items(d)
    chip = next((i for i in every if i.kind == "symbol" and i.name == ic), None)
    if chip is None:
        raise ValueError(f"no symbol named {ic!r}; names(d) lists them")
    chip_pins = []
    for pin, at, end in _pin_ends(chip.obj, _page(d, chip)):
        chip_pins.append((_net_name(d, pin), end, (_sign(end[0] - at[0]), _sign(end[1] - at[1]))))
    on_chip = Counter(n for n, _, _ in chip_pins if n)
    picked = [i for name in parts for i in every if i.kind == "symbol" and fnmatchcase(i.name, name)]
    if any(i.sheet != chip.sheet for i in picked):
        raise ValueError(f"those are not all on {ic}'s sheet {chip.sheet}")
    plan = []
    for part in picked:
        local = [(_net_name(d, p), _pin_end(p)) for _, p in visit(part.obj, Pin)]
        if len(local) != 2:
            raise ValueError(f"{part.name} has {len(local)} pins, not two")
        k = ic_side([n for n, _ in local], on_chip)
        if k is None:
            raise ValueError(f"{part.name} shares no signal net with a pin of {ic}")
        net, far_net = local[k][0], local[1 - k][0]
        end, out = next((e, o) for n, e, o in chip_pins if n == net)
        if out[1] != 0:
            raise ValueError(f"{part.name}'s pin on {ic} is on its top or bottom; use at_pins")
        plan.append((part, end, out, local[k][1], local[1 - k][1], not _is_ground(far_net), far_net))
    if len({p[2] for p in plan}) > 1:
        raise ValueError("those parts serve pins on both sides of the IC: call fan once per side")
    if not plan:
        return []
    out = plan[0][2]
    edge = max(p[1][0] * out[0] for p in plan) * out[0]
    on_stub = stubs([p[1][1] for p in plan], [p[5] for p in plan])
    stubbed = [p for p, st in zip(plan, on_stub) if st]
    plan = [p for p, st in zip(plan, on_stub) if not st]
    # Stubs on pins close together go out in steps, each past the one
    # before, so their bodies don't overlap.
    stub_reach: list[int] = []
    last: tuple[int, int] | None = None
    for part, end, _, near, far, _, _ in sorted(stubbed, key=lambda p: p[1][1]):
        length = abs(far[0] - near[0]) + abs(far[1] - near[1])
        sr = 3 if last is None or abs(end[1] - last[0]) >= 4 else last[1] + length + 3
        stub_reach.append(sr)
        last = (end[1], sr)
    stubbed = sorted(stubbed, key=lambda p: p[1][1])
    # Rows start past the stubs and their labels.
    if stubbed:
        reach += max(
            sr + abs(p[4][0] - p[3][0]) + abs(p[4][1] - p[3][1]) for sr, p in zip(stub_reach, stubbed)
        ) + 6
    cols, heights = stairs([p[1][1] for p in plan], [p[5] for p in plan], lift)
    mine = {id(p[0].obj) for p in plan}
    others = [i for i in every if i.kind == "symbol" and i.sheet == chip.sheet and id(i.obj) not in mine]
    taken = [_body(d, i) for i in others]
    r = reach
    blockers: set[str] = set()
    spots: list[tuple[Item, tuple[int, int], int, tuple[int, int, int, int]]] = []
    for _ in range(8):
        spots = []
        for (part, end, _, near, far, up, _), col, row in zip(plan, cols, heights):
            # Upright: the rail end above the IC-side end for a pull-up,
            # below it for a pull-down.
            angle = upright((far, near)) if up else upright((near, far))
            nx, ny = turn(near, angle)
            xy = (edge + out[0] * (r + col * pitch) - nx, row - ny)
            box = _grow(_box([(xy[0] + x, xy[1] + y) for x, y in (turn(near, angle), turn(far, angle))]), 1)
            spots.append((part, xy, angle, box))
        hits = {o.name for o, t in zip(others, taken) for s in spots if _hit(s[3], t)}
        if not hits:
            break
        blockers |= hits
        r += pitch
    for (part, end, out_, near, far, _, _), sr in zip(stubbed, stub_reach):
        xy, angle = stub_place(end, out_, (near, far), sr)
        spots.append((part, xy, angle, (0, 0, 0, 0)))
    turned: dict[str, tuple[tuple[int, int], int]] = {}
    with d.schematic.batch() as b:
        for part, xy, angle, _ in spots:
            b.place(part.obj, xy, angle)
            turned[part.name] = (xy, angle)
    _follow_labels(d, turned, label_gap, only={p[0].name: p[6] for p in plan + stubbed})
    moved = [f"{name} -> {xy} {angle}" for name, (xy, angle) in turned.items()]
    if blockers:
        moved.append(
            f"rows pushed {r - reach} units further out, past {', '.join(sorted(blockers, key=natural))}: "
            "move those away and run fan again"
        )
    return moved


def _report() -> dict[str, Any]:
    import runpy

    return runpy.run_path(str(Path(__file__).with_name("schematic_report.py")))


@_answered
def join_labels(d: Any, sheet: int | None = None, share: float | None = None) -> list[str]:
    """Joins each cluster of labels the report lists in ``near_labels`` with
    wire, so the cluster keeps one label. Returns the clusters joined.

    ``sheet`` limits it to one sheet. ``share`` overrides how near counts,
    as a share of the frame's width. A cluster the runtime refuses to join
    is listed with the reason and left as it is. Run the report after: a
    join can add crossings, which ``undo`` cannot take back; ``split_net``
    on the new wire can.
    """
    from jitx.run.layout import RequestRejected

    report = _report()
    state = report["read"](d)
    kwargs = {"share": share} if share is not None else {}
    clusters = report["near_labels"](state["labels"], state["groups"], state["sheets"], **kwargs)
    done = []
    for c in clusters:
        if sheet is not None and c["sheet"] != sheet:
            continue
        # Joining renumbers labels: find this cluster's labels again by
        # net, sheet and position.
        spots = {tuple(p) for p in c["at"]}
        kind = "label" if c["kind"] == "label" else "net_symbol"
        objs = [
            i.obj
            for i in items(d)
            if i.kind == kind and i.sheet == c["sheet"] and i.name.split("#")[0] == c["net"] and i.xy in spots
        ]
        if len(objs) < 2:
            continue
        try:
            d.schematic.merge_nets(objs)
            done.append(f"{c['net']} on sheet {c['sheet']}: {len(objs)} labels joined into one")
        except RequestRejected as e:
            done.append(f"{c['net']} on sheet {c['sheet']}: not joined ({e})")
    return done


@_answered
def untangle(d: Any, *names: str, sheet: int | None = None) -> list[str]:
    """Tries each named symbol or group mirrored or turned, and keeps a
    change when it lowers the wire crossings on its sheet without raising
    the layout cost, ``ground_not_below`` or ``turned_net_symbols``. With ``sheet=`` it tries every group, box symbol and
    sideways two-pin part on that sheet (``sheet`` as the report numbers
    sheets, from 0). Returns each one tried, its crossings before and after,
    and whether the change was kept.

    A box symbol (an IC or connector) or a group is tried mirrored left to
    right and top to bottom (mirrored and turned 180); its pin names stay
    upright. A two-pin part lying on its side is tried turned
    end for end, which keeps a rail on top and ground below. Upright two-pin
    parts and drawn symbols (transistors, diodes) are left as they are.
    Each try reads the schematic back, so a sheet of many parts takes a
    while.
    """
    from jitx.inspect import visit
    from jitx.symbol import Pin

    report = _report()

    def measure(sh: int) -> tuple[int, float, int, int]:
        state = report["read"](d)
        cross = report["crossings"](state["wires"])
        found = {"crossings": cross, "jagged_symbols": report["jagged_symbols"](state["symbols"])}
        turned = sum(1 for lab in state["labels"] if lab["kind"] == "net_symbol" and lab["rotation"] != 0)
        return (
            sum(1 for c in report["tangled"](cross) if c["sheet"] == sh),
            report["layout_cost"](state, found)["total"],
            len(report["ground_not_below"](state["symbols"])),
            turned,
        )

    def better(new: tuple[int, float, int, int], old: tuple[int, float, int, int]) -> bool:
        return new[0] < old[0] and all(n <= o for n, o in zip(new[1:], old[1:]))

    def now(name: str) -> Item:
        return next(i for i in items(d) if i.name == name)

    def set_to(name: str, how: tuple[tuple[int, int], int, bool | None, bool]) -> None:
        item = now(name)
        xy, angle, flip, group = how
        if group:
            # A group move turns by ``angle`` and toggles the flip, so each
            # group try undoes itself when sent again.
            d.schematic.move_group(item.obj, item.xy, angle or None, flip=True)
        else:
            d.schematic.place(item.obj, xy, angle, flip=flip)

    if sheet is not None:
        chosen = [i for i in items(d) if i.sheet == sheet and i.kind in ("symbol", "group")]
        # Groups first: a flipped group moves everything in it.
        chosen.sort(key=lambda i: i.kind != "group")
    else:
        chosen = [i for i in find(d, *names) if i.kind in ("symbol", "group")]
    out = []
    for name in [i.name for i in chosen]:
        item = now(name)
        tries: list[tuple[tuple[int, int], int, bool | None, bool]] = []
        if item.kind == "group":
            tries.append((item.xy, 0, None, True))
            tries.append((item.xy, 180, None, True))
        else:
            pins = len(list(visit(item.obj, Pin)))
            mirrored = _page(d, item).trs[2][0] < 0
            if re.match(r"^(U|J|P|CN)\d", name) and pins > 3:
                tries.append((item.xy, item.rotation, not mirrored, False))
                tries.append((item.xy, (item.rotation + 180) % 360, not mirrored, False))
            elif pins == 2 and item.rotation in (90, 270):
                tries.append((item.xy, (item.rotation + 180) % 360, None, False))
        if not tries:
            continue
        # flip=None would keep a flip just tried: put the mirroring back
        # explicitly. Read it before the next capture makes item stale.
        original = (item.xy, item.rotation, item.kind == "symbol" and _page(d, item).trs[2][0] < 0, False)
        base = best = measure(item.sheet)
        keep = None
        for how in tries:
            set_to(name, how)
            m = measure(item.sheet)
            if better(m, best):
                best, keep = m, how
            # A group try is undone by sending it again; a symbol by placing
            # it back.
            set_to(name, how if how[3] else original)
        if keep is not None:
            set_to(name, keep)
            best = measure(item.sheet)
        out.append(f"{name}: {base[0]} -> {best[0]} crossings" + (" (kept the change)" if keep else ""))
    return out


@_answered
def tidy(d: Any, sheet: int | None = None, slack: float = 0.0) -> dict[str, Any]:
    """Fixes what the report lists in ``sideways_pins`` and ``unaligned_rows``,
    one part at a time, keeping each change that helps.

    A part with a sideways pin is tried turned a quarter turn each way. A
    part outside its row (or column) is tried moved onto the row's line,
    keeping its other coordinate. A change is kept when it lowers the count
    of sideways pins plus parts outside their row, the layout cost rises by
    at most ``slack``, ``label_clash``, ``wires_through_symbols``,
    ``group_overlaps`` and ``parallel_wires`` don't rise, and no rail is drawn
    worse (``rails_worse``). When a change helps but leaves a rail worse, the
    part is nudged one and two grid units each way along its row (or both
    ways for a turn) and the first nudge that passes is kept. ``sheet``
    limits it to one sheet.

    Returns each try with the counts before and after, and the cost.
    """
    import time

    report = _report()
    watched = ("label_clash", "wires_through_symbols", "group_overlaps", "parallel_wires")
    started = time.time()

    def measure() -> dict[str, Any]:
        state = report["read"](d)
        found = report["checks"](state)
        side = [p for p in found["sideways_pins"] if sheet is None or p["sheet"] == sheet]
        rows = [r for r in found["unaligned_rows"] if sheet is None or r["sheet"] == sheet]
        return {
            "state": state,
            "sideways": side,
            "rows": rows,
            "issues": len(side) + sum(len(r["outside"]) for r in rows),
            "cost": report["layout_cost"](state, found)["total"],
            "watched": tuple(len(found[k]) for k in watched),
            "rails": found["rail_shape"],
        }

    def helps(new: dict[str, Any], old: dict[str, Any]) -> bool:
        return (
            new["issues"] < old["issues"]
            and new["cost"] <= old["cost"] + slack
            and all(n <= o for n, o in zip(new["watched"], old["watched"]))
        )

    def better(new: dict[str, Any], old: dict[str, Any]) -> bool:
        return helps(new, old) and not report["rails_worse"](old["rails"], new["rails"])

    def now(name: str) -> Item:
        return next(i for i in items(d) if i.name == name)

    def centre(state: dict[str, Any], ref: str) -> tuple[float, float]:
        b = next(s["body"] for s in state["symbols"] if s["ref"] == ref)
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    def attempt(
        name: str, tries: list[tuple[tuple[int, int], int]], what: str, nudges: list[tuple[int, int]]
    ) -> None:
        nonlocal base
        item = now(name)
        original = (item.xy, item.rotation)
        best, keep = base, None
        for xy, angle in tries:
            d.schematic.place(item.obj, xy, angle)
            m = measure()
            if better(m, best):
                best, keep = m, (xy, angle)
            elif helps(m, best):
                # The runtime rerouted a rail badly: try small nudges.
                for dx, dy in nudges:
                    moved = ((xy[0] + dx, xy[1] + dy), angle)
                    d.schematic.place(now(name).obj, *moved)
                    m = measure()
                    if better(m, best):
                        best, keep = m, moved
                        break
            d.schematic.place(now(name).obj, *original)
        if keep is not None:
            d.schematic.place(now(name).obj, *keep)
            best = measure()
        log.append({
            "part": name, "try": what, "kept": keep is not None,
            "issues": [base["issues"], best["issues"]], "cost": [base["cost"], best["cost"]],
        })
        if keep is not None:
            base = best
        else:
            # Put back puts the part where it was, but the runtime may route
            # wires differently: measure again so the next try starts from now.
            base = measure()

    log: list[dict[str, Any]] = []
    base = start = measure()
    for ref in dict.fromkeys(p["symbol"] for p in start["sideways"]):
        if not any(p["symbol"] == ref for p in base["sideways"]):
            continue
        item = now(ref)
        tries = [(item.xy, (item.rotation + a) % 360) for a in (90, 270)]
        attempt(ref, tries, "turn", [(1, 0), (-1, 0), (0, 1), (0, -1)])
    for r in list(base["rows"]):
        line = "row" if "row" in r else "column"
        anchor = centre(base["state"], r[line][0])
        for ref in r["outside"]:
            item, (cx, cy) = now(ref), centre(base["state"], ref)
            x, y = item.xy
            if line == "row":
                xy = (x, y + round(anchor[1] - cy))
            else:
                xy = (x + round(anchor[0] - cx), y)
            along = [(1, 0), (-1, 0), (2, 0), (-2, 0)] if line == "row" else [(0, 1), (0, -1), (0, 2), (0, -2)]
            attempt(ref, [(xy, item.rotation)], f"onto {line} with {r[line][0]}", along)
    return {
        "issues": [start["issues"], base["issues"]],
        "cost": [start["cost"], base["cost"]],
        "kept": [t["part"] + ": " + t["try"] for t in log if t["kept"]],
        "not_kept": [t["part"] + ": " + t["try"] for t in log if not t["kept"]],
        "secs": round(time.time() - started),
    }


def _label(found: list[Item], spec: Any) -> Item:
    """Finds a label by its name from ``items`` (``GND#2``) or by its net and
    position (``("GND", x, y)``)."""
    labels = [i for i in found if i.kind in ("label", "net_symbol")]
    if isinstance(spec, str):
        hit = [i for i in labels if i.name == spec]
    else:
        net, x, y = spec
        hit = [i for i in labels if i.name.split("#")[0] == net and i.xy == (x, y)]
    if not hit:
        raise ValueError(f"no label {spec!r}")
    return hit[0]


def _wire_at(d: Any, net: str, xy: tuple[int, int]) -> Any:
    """Captures the schematic and returns the wire of ``net`` that runs
    through the page point ``xy``."""
    from jitx.schematic import Schematic

    capture_schematic(d)
    schematic = Schematic.of(d)
    if schematic is None:
        raise RuntimeError("the runtime sent no schematic")

    def walk(g: Any, parent: Any) -> Any:
        page = parent * g.transform
        for cluster in g.clusters:
            found = d.nets.find(cluster)
            if not found or found.name != net:
                continue
            for w in cluster.wires:
                pts = [tuple(int(v) for v in (page * p)) for p in w.points]
                for a, b in zip(pts, pts[1:]):
                    if min(a[0], b[0]) <= xy[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= xy[1] <= max(a[1], b[1]):
                        return w
        for child in g.groups:
            hit = walk(child, page)
            if hit is not None:
                return hit
        return None

    for sheet in schematic.sheets:
        for child in sheet.frame.groups:
            hit = walk(child, sheet.frame.transform)
            if hit is not None:
                return hit
    raise ValueError(f"no wire of {net} through {xy}")


@_answered
def apply(d: Any, *ops: tuple[Any, ...]) -> list[str]:
    """Applies a list of edits, as few captures as they allow, and returns
    what each did. Each op is a tuple:

    * ``("place", name, (x, y), rotation)``, or with ``flip`` as a fifth item;
    * ``("label", label, (x, y))``, or with ``rotation`` as a fourth item;
    * ``("merge", label)``: draw the label's piece as wire to the nearest
      piece of its net;
    * ``("split", net, (x, y))``: break the wire of ``net`` through that
      point into two labelled pieces.

    ``name`` is a name from ``items``; ``label`` is a label's name
    (``GND#2``) or its net and position (``("GND", x, y)``), as it is
    after the places. Places go in one batch, then label moves in a second
    batch from a fresh capture. Merges and splits follow, in order, each
    from a capture of its own, since they renumber the schematic's ids.
    """
    moves = [op for op in ops if op[0] in ("place", "label")]
    rest = [op for op in ops if op[0] in ("merge", "split")]
    unknown = [op for op in ops if op[0] not in ("place", "label", "merge", "split")]
    if unknown:
        raise ValueError(f"unknown ops: {unknown}")
    done: list[str] = []
    places = [op for op in moves if op[0] == "place"]
    labels = [op for op in moves if op[0] == "label"]
    if places:
        by_name = {i.name: i for i in items(d)}
        with d.schematic.batch() as b:
            for op in places:
                item = by_name[op[1]]
                if len(op) > 4:
                    b.place(item.obj, op[2], op[3], flip=op[4])
                else:
                    b.place(item.obj, op[2], op[3])
                done.append(f"placed {op[1]} at {op[2]}")
    if labels:
        # Placing a part gives its labels new ids: look labels up afterwards,
        # by the position each has once the parts have moved.
        found = items(d)
        with d.schematic.batch() as b:
            for op in labels:
                lab = _label(found, op[1])
                if lab.text == "on_wire":
                    raise ValueError(f"{lab.name} sits on a wire and moves with it; merge it or move the wire's parts")
                b.place_label(lab.obj, op[2], op[3] if len(op) > 3 else None)
                done.append(f"label {lab.name} to {op[2]}")
    for op in rest:
        if op[0] == "merge":
            lab = _label(items(d), op[1])
            d.schematic.merge_nets(lab.obj)
            done.append(f"merged {lab.name}")
        else:
            d.schematic.split_net(_wire_at(d, op[1], op[2]))
            done.append(f"split {op[1]} at {op[2]}")
    return done


def undo(d: Any) -> dict[str, list[str]]:
    """Puts every symbol back where the report before last found it: the
    position, rotation and mirroring in ``state-prev.json``. Run the report
    after each step, so that file holds the state before the step.

    Labels are not put back, and the runtime may keep new wire routes: run
    the report again. A symbol that changed sheet is
    listed under ``not_undone``; move it back with ``place(..., sheet=)``.
    """
    import json

    prev = Path(".jitx/interactive-schematic") / str(d.name) / "state-prev.json"
    if not prev.exists():
        raise ValueError(f"no {prev}: run schematic_report.py before and after the step")
    old = {
        (s["ref"] or s["path"] or "?") + (f"/{s['unit']}" if s["unit"] else ""): s
        for s in json.loads(prev.read_text())["symbols"]
    }
    done, skipped = [], []
    with d.schematic.batch() as b:
        for item in items(d):
            s = old.get(item.name)
            if item.kind != "symbol" or s is None:
                continue
            if s["sheet"] != item.sheet:
                skipped.append(item.name)
                continue
            mirrored = _page(d, item).trs[2][0] < 0
            if tuple(s["at"]) != item.xy or s["rotation"] != item.rotation or s["mirrored"] != mirrored:
                b.place(item.obj, (int(s["at"][0]), int(s["at"][1])), s["rotation"], flip=s["mirrored"])
                done.append(item.name)
    report = _report()
    report["answer"](report["_out_dir"](str(d.name)) / "steps.jsonl", "undo")
    return {"undone": done, "not_undone": skipped}


def _pin_ends(sym: Any, transform: Any) -> list[tuple[Any, tuple[int, int], tuple[int, int]]]:
    """Returns each pin of a symbol with where it meets the body and where
    its wire starts, under ``transform``."""
    from jitx.inspect import visit
    from jitx.symbol import Pin

    out = []
    for trace, pin in visit(sym, Pin, transform=transform):
        t = trace.transform
        assert t is not None  # visit tracks transforms when given one
        at, end = t * pin.at, t * _pin_end(pin)
        out.append((pin, (round(at[0]), round(at[1])), (round(end[0]), round(end[1]))))
    return out


def _net_name(d: Any, obj: Any) -> str | None:
    net = d.nets.find(obj)
    return net.name if net is not None else None


def _is_ground(net: str | None) -> bool:
    return bool(net and re.search(r"GND|VSS", net, re.I))


def _body(d: Any, item: Item) -> tuple[int, int, int, int]:
    """Returns the box round a symbol's pins on the page, one grid unit wider
    on each side."""
    from jitx.inspect import visit
    from jitx.symbol import Pin

    page = _page(d, item)
    return _grow(_box([(round((page * p.at)[0]), round((page * p.at)[1])) for _, p in visit(item.obj, Pin)]), 1)


def _box(points: list[tuple[int, int]]) -> tuple[int, int, int, int]:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


def _grow(b: tuple[int, int, int, int], n: int) -> tuple[int, int, int, int]:
    return b[0] - n, b[1] - n, b[2] + n, b[3] + n


def _hit(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def upright(ends: tuple[tuple[int, int], tuple[int, int]]) -> int:
    """Returns the rotation that puts a two-pin symbol's first pin end
    directly above its second."""
    (ax, ay), (bx, by) = ends
    for angle in (0, 90, 180, 270):
        dx, dy = turn((ax - bx, ay - by), angle)
        if dx == 0 and dy > 0:
            return angle
    raise ValueError("the symbol's two pins are not on one line")


def rows(
    top_left: tuple[int, int], counts: list[int], step: int, pitch: int
) -> list[list[tuple[int, int]]]:
    """Returns where each part's top pin end goes, row by row: rows run
    right from ``top_left``, ``step`` apart, and each row sits ``pitch``
    below the one before."""
    x0, y0 = top_left
    return [[(x0 + i * step, y0 - r * pitch) for i in range(n)] for r, n in enumerate(counts)]


@_answered
def decap_rows(
    d: Any,
    unit: str,
    *caps: str,
    gap: int = 10,
    step: int = 6,
    pitch: int = 12,
    label_gap: int = 4,
    at: tuple[int, int] | None = None,
) -> list[str]:
    """Puts decoupling capacitors in rows under an IC unit, one row per rail,
    each capacitor upright with its rail pin at the top and ground at the
    bottom. Returns what moved where.

    Rows follow the order the rails first appear in ``caps``, and each row
    keeps the order its capacitors are named in: name them in reference
    designator order.
    The first row's top is ``gap`` below the lowest pin end of the unit, and
    starts at its left pin ends; ``at`` puts the first row's top-left there
    instead (a regulator's output capacitors right of its inductor). Rows
    that would land on another symbol move down ``pitch`` at a time. A label or net symbol wired to a capacitor
    pin is placed ``label_gap`` above its rail pin or below its ground pin.
    """
    from jitx.inspect import visit
    from jitx.symbol import Direction, Pin
    from jitx.transform import IDENTITY

    vec = {Direction.Left: (-1, 0), Direction.Right: (1, 0), Direction.Up: (0, 1), Direction.Down: (0, -1)}

    def ends(sym: Any, transform: Any) -> list[tuple[Any, tuple[int, int]]]:
        out = []
        for trace, pin in visit(sym, Pin, transform=transform):
            t = trace.transform
            assert t is not None  # visit tracks transforms when given one
            dx, dy = vec[pin.direction]
            e = t * (pin.at[0] + dx * pin.length, pin.at[1] + dy * pin.length)
            out.append((pin, (round(e[0]), round(e[1]))))
        return out

    every = items(d)
    chip = next((i for i in every if i.kind == "symbol" and i.name == unit), None)
    if chip is None:
        raise ValueError(f"no symbol named {unit!r}; names(d) lists them")
    chip_ends = [e for _, e in ends(chip.obj, _page(d, chip))]
    left = min(x for x, _ in chip_ends)
    top = min(y for _, y in chip_ends) - gap
    if at is not None:
        left, top = at
    picked = [i for name in caps for i in every if i.kind == "symbol" and fnmatchcase(i.name, name)]
    if any(i.sheet != chip.sheet for i in picked):
        raise ValueError(f"those are not all on {unit}'s sheet {chip.sheet}")
    by_rail: dict[str, list[tuple[Item, int, tuple[int, int]]]] = {}
    for cap in picked:
        local = ends(cap.obj, IDENTITY)
        nets = [(n.name if (n := d.nets.find(p)) is not None else None) for p, _ in local]
        grounds = [bool(n and re.search(r"GND|VSS", n, re.I)) for n in nets]
        if len(local) != 2 or grounds.count(True) != 1:
            raise ValueError(f"{cap.name} is not a capacitor between a rail and ground")
        rail_end, gnd_end = (local[1][1], local[0][1]) if grounds[0] else (local[0][1], local[1][1])
        angle = upright((rail_end, gnd_end))
        rail = nets[1] if grounds[0] else nets[0]
        by_rail.setdefault(rail or "?", []).append((cap, angle, turn(rail_end, angle)))
    # Rows that would land on another symbol (another unit of the IC, a
    # part of another circuit) move down a row pitch at a time.
    mine = {id(c.obj) for c in picked} | {id(chip.obj)}
    taken = [_body(d, i) for i in every if i.kind == "symbol" and i.sheet == chip.sheet and id(i.obj) not in mine]
    spots: list[list[tuple[int, int]]] = []
    for _ in range(8):
        spots = rows((left, top), [len(v) for v in by_rail.values()], step, pitch)
        boxes = [
            _grow(_box([(x, y), (x, y - 4)]), 1)
            for places in spots
            for x, y in places
        ]
        if not any(_hit(bx, t) for bx in boxes for t in taken):
            break
        top -= pitch
    moved = []
    turned: dict[str, tuple[tuple[int, int], int]] = {}
    with d.schematic.batch() as b:
        for row, places in zip(by_rail.values(), spots):
            for (cap, angle, rail_end), (x, y) in zip(row, places):
                xy = (x - rail_end[0], y - rail_end[1])
                b.place(cap.obj, xy, angle)
                turned[cap.name] = (xy, angle)
                moved.append(f"{cap.name} -> {xy} {angle}")
    _follow_labels(d, turned, label_gap)
    return moved


def _follow_labels(
    d: Any,
    turned: dict[str, tuple[tuple[int, int], int]],
    label_gap: int,
    only: dict[str, str] | None = None,
) -> None:
    """Places each label wired to a pin of a two-pin part just moved
    ``label_gap`` past that pin's new end, straight out from the part: for
    an upright capacitor, its rail label above and its ground label below.
    ``turned`` gives each part's new position and rotation. With ``only``,
    a part's labels are placed only on the pin on the net it names."""
    from jitx.inspect import visit
    from jitx.symbol import Pin

    # Turning a part leaves the labels on its pins where they were, and
    # label ids change after each edit, so this reads a new capture.
    now = [i for i in items(d) if i.kind == "symbol" and i.name in turned]
    labels = _pin_labels(d, now)
    if not labels:
        return
    with d.schematic.batch() as b:
        for part in now:
            xy, angle = turned[part.name]
            ends = {id(p): turn(_pin_end(p), angle) for _, p in visit(part.obj, Pin)}
            if len(ends) != 2:
                continue
            for pin, label in labels.get(id(part.obj), []):
                if only is not None and _net_name(d, pin) != only.get(part.name):
                    continue
                (tx, ty), (ox, oy) = ends[id(pin)], next(e for k, e in ends.items() if k != id(pin))
                out = (_sign(tx - ox), _sign(ty - oy))
                b.place_label(label, (xy[0] + tx + out[0] * label_gap, xy[1] + ty + out[1] * label_gap), 0)


def _pin_end(pin: Any) -> tuple[int, int]:
    """Returns a pin's wire end in its symbol's own coordinates."""
    from jitx.symbol import Direction

    dx, dy = {Direction.Left: (-1, 0), Direction.Right: (1, 0), Direction.Up: (0, 1), Direction.Down: (0, -1)}[pin.direction]
    return round(pin.at[0] + dx * pin.length), round(pin.at[1] + dy * pin.length)


@_answered
def divider(
    d: Any,
    ic: str,
    top: str,
    bottom: str,
    *beside: str,
    reach: int = 4,
    step: int = 8,
    label_gap: int = 4,
    wire: bool = True,
    labels: bool = False,
) -> list[str]:
    """Draws a resistor divider as a column beside the IC pin it feeds: ``top``
    above, ``bottom`` below, joined by a short wire level with the pin,
    ``reach`` grid units out from it. Labels on the column's outer ends go above and
    below it. Returns what moved where.

    The pin is the one on the net the two resistors share. When the
    resistors are in another top-level group than the IC, that group is
    merged into the IC's first; the merged group can land past the frame,
    so ``pack`` the sheet after. A spot on top of another symbol moves out
    ``step`` grid units at a time. With ``wire``, labels of the shared net
    on the sheet are merged so it is drawn as a wire. ``beside`` names
    parts across ``top`` (a feed-forward capacitor), each stood upright in
    a column of its own beside it. With ``labels``, the column's rail and
    ground ends each get a label of their own (``rail_labels``), for a rail
    wire that would otherwise cross the group.
    """
    from jitx.inspect import visit
    from jitx.symbol import Pin

    every = items(d)

    def one(name: str) -> Item:
        found = next((i for i in every if i.kind == "symbol" and i.name == name), None)
        if found is None:
            raise ValueError(f"no symbol named {name!r}; names(d) lists them")
        return found

    chip, hi, lo = one(ic), one(top), one(bottom)
    if not hi.sheet == lo.sheet == chip.sheet:
        raise ValueError(f"{top}, {bottom} and {ic} are not on one sheet")
    # The shared net is drawn as a wire only inside one group: merge the
    # divider's group into the IC's first.
    tops = {id(g): g for g in (_top_of(d, i) for i in (chip, hi, lo))}
    merged = None
    if len(tops) > 1:
        d.schematic.merge_groups(list(tops.values()))
        merged = f"merged {len(tops)} groups into one; pack or move it, the runtime may have put it past the frame"
        every = items(d)
        chip, hi, lo = one(ic), one(top), one(bottom)

    def net_of(pin: Any) -> str | None:
        n = d.nets.find(pin)
        return n.name if n is not None else None

    hi_pins = [(net_of(p), _pin_end(p)) for _, p in visit(hi.obj, Pin)]
    lo_pins = [(net_of(p), _pin_end(p)) for _, p in visit(lo.obj, Pin)]
    shared = {n for n, _ in hi_pins} & {n for n, _ in lo_pins} - {None}
    if len(hi_pins) != 2 or len(lo_pins) != 2 or len(shared) != 1:
        raise ValueError(f"{top} and {bottom} are not two resistors sharing one net")
    mid = shared.pop()
    page = _page(d, chip)
    pin_at = None
    for trace, pin in visit(chip.obj, Pin, transform=page):
        if net_of(pin) == mid:
            t = trace.transform
            assert t is not None  # visit tracks transforms when given one
            at, end = t * pin.at, t * _pin_end(pin)
            pin_at = ((round(end[0]), round(end[1])), (_sign(end[0] - at[0]), _sign(end[1] - at[1])))
            break
    if pin_at is None:
        raise ValueError(f"{ic} has no pin on {mid}")
    (ex, ey), out = pin_at
    # Each resistor stands upright: the shared end at the bottom of the top
    # one and at the top of the bottom one.
    hi_mid = next(e for n, e in hi_pins if n == mid)
    hi_far = next(e for n, e in hi_pins if n != mid)
    lo_mid = next(e for n, e in lo_pins if n == mid)
    lo_far = next(e for n, e in lo_pins if n != mid)
    a_hi, a_lo = upright((hi_far, hi_mid)), upright((lo_mid, lo_far))
    mine = {id(hi.obj), id(lo.obj)} | {id(one(n).obj) for n in beside}
    taken = [_body(d, i) for i in every if i.kind == "symbol" and i.sheet == chip.sheet and id(i.obj) not in mine]
    r = reach
    for _ in range(8):
        jx, jy = ex + out[0] * r, ey + out[1] * r
        hx, hy = turn(hi_mid, a_hi)
        lx, ly = turn(lo_mid, a_lo)
        # The two resistors' shared ends sit a grid unit above and below the
        # tap, so a wire joins them there; ends on one point would touch
        # with no wire, and the pin would not be drawn on the net.
        hi_xy, lo_xy = (jx - hx, jy + 1 - hy), (jx - lx, jy - 1 - ly)
        spots = [
            _grow(_box([(hi_xy[0] + x, hi_xy[1] + y) for x, y in (turn(hi_far, a_hi), turn(hi_mid, a_hi))]), 1),
            _grow(_box([(lo_xy[0] + x, lo_xy[1] + y) for x, y in (turn(lo_mid, a_lo), turn(lo_far, a_lo))]), 1),
        ]
        if not any(_hit(sp, t) for sp in spots for t in taken):
            break
        r += step
    placed = {top: (hi_xy, a_hi), bottom: (lo_xy, a_lo)}
    rail = next(n for n, _ in hi_pins if n != mid)
    for column, name in enumerate(beside, start=1):
        part = one(name)
        ends = {net_of(p): _pin_end(p) for _, p in visit(part.obj, Pin)}
        if set(ends) != {mid, rail}:
            raise ValueError(f"{name} is not across {top}")
        a = upright((ends[rail], ends[mid]))
        px, py = turn(ends[mid], a)
        # A column out from the top resistor, its lower end just above the
        # divider's middle, moved further out while it lands on a symbol.
        for k in range(column, column + 8):
            xy = (jx + out[0] * step * k - px, jy + 3 - py)
            spot = _grow(_box([(xy[0] + x, xy[1] + y) for x, y in (turn(e, a) for e in ends.values())]), 1)
            if not any(_hit(spot, t) for t in taken + spots):
                break
        taken.append(spot)
        placed[name] = (xy, a)
    with d.schematic.batch() as b:
        for name, (xy, a) in placed.items():
            b.place(one(name).obj, xy, a)
    _follow_labels(d, placed, label_gap)
    done = [f"{name} -> {xy} {a}" for name, (xy, a) in placed.items()] + ([merged] if merged else [])
    if wire:
        # Item names of a repeated net carry a "#n" suffix.
        mids = [i.obj for i in items(d) if i.kind == "label" and i.sheet == chip.sheet and i.name.split("#")[0] == mid]
        if len(mids) > 1:
            from jitx.run.layout import RequestRejected

            try:
                d.schematic.merge_nets(mids)
            except RequestRejected as e:
                raise ValueError(
                    f"placed {top} and {bottom}, but could not draw {mid} as a wire: {e}"
                ) from e
            done.append(f"{mid}: {len(mids)} labels merged into a wire")
    if labels:
        done += [f"label at {p}" for p in rail_labels(d, *placed, label_gap=label_gap)]
    return done


RAIL = re.compile(r"^(\+|V|VCC|VDD|VIN|VBAT|AVDD|DVDD|P\d)", re.I)


@_answered
def rail_labels(d: Any, *parts: str, label_gap: int = 4) -> list[str]:
    """Gives each rail or ground pin of the named parts a label of its own,
    placed ``label_gap`` straight out from the pin, instead of a wire to the
    rest of the rail. Returns the pins it did this for.

    A rail is a net named like ``V3V3``, ``VCC``, ``+5V`` or ``VIN``. Use it
    on parts whose rail wire runs across the group to reach the rest of the
    rail. A pin already on a piece of its own is left as it is.
    """
    from jitx.inspect import visit
    from jitx.schematic import Schematic
    from jitx.symbol import Pin

    done = []
    names = [i.name for n in parts for i in items(d) if i.kind == "symbol" and fnmatchcase(i.name, n)]
    for name in names:
        # A split renumbers the wires, so each pin reads a new capture.
        part = next(i for i in items(d) if i.name == name)
        for k in range(len(list(visit(part.obj, Pin)))):
            pin = list(visit(part.obj, Pin))[k][1]
            net = _net_name(d, pin)
            if not net or not (_is_ground(net) or RAIL.match(net)):
                continue
            schematic = Schematic.of(d)
            wire = None
            for sheet in schematic.sheets if schematic else []:
                for cluster in _clusters(sheet.frame):
                    for w in cluster.wires:
                        if (w.start is pin or w.end is pin) and len(cluster.wires) > 1:
                            wire = w
            if wire is not None:
                d.schematic.split_net(wire)
                done.append(f"{name}:{net}")
                part = next(i for i in items(d) if i.name == name)
    now = {i.name: (i.xy, i.rotation) for i in items(d) if i.kind == "symbol" and i.name in names}
    _follow_labels(d, now, label_gap)
    return done


def _top_of(d: Any, item: Item) -> Any:
    """Returns the top-level group a symbol is in."""
    from jitx.schematic import Schematic

    def holds(g: Any) -> bool:
        return any(sym is item.obj for sym in g.symbols) or any(holds(c) for c in g.groups)

    schematic = Schematic.of(d)
    for sheet in schematic.sheets if schematic else []:
        for g in sheet.frame.groups:
            if holds(g):
                return g
    raise ValueError(f"{item.name} is not on the schematic")


def _pin_labels(d: Any, parts: list[Item]) -> dict[int, list[tuple[Any, Any]]]:
    """Returns, per part, each pin wired straight to a label or net symbol
    that can be placed, with that label."""
    from jitx.inspect import visit
    from jitx.schematic import NetLabel, NetSymbol, Schematic
    from jitx.symbol import Pin

    pins = {id(p): (part, p) for part in parts for _, p in visit(part.obj, Pin)}
    out: dict[int, list[tuple[Any, Any]]] = {}
    schematic = Schematic.of(d)
    for sheet in schematic.sheets if schematic else []:
        for cluster in _clusters(sheet.frame):
            for w in cluster.wires:
                for a, z in ((w.start, w.end), (w.end, w.start)):
                    if id(a) in pins and isinstance(z, NetLabel | NetSymbol) and z is not cluster.label:
                        part, pin = pins[id(a)]
                        out.setdefault(id(part.obj), []).append((pin, z))
    return out


@_answered
def label_ends(d: Any, net: str, *parts: str) -> list[str]:
    """Draws net ``net`` as a label at each part's pin instead of a wire to
    the rest of the net. Returns the parts it did this for.

    Use it after ``at_pins`` so a row of pull-ups each ends in a rail label
    rather than in a wire that runs past the others. A part whose pin on
    ``net`` is already a piece of its own is skipped.
    """
    from jitx.inspect import visit
    from jitx.schematic import Schematic
    from jitx.symbol import Pin

    done = []
    for name in [i.name for n in parts for i in items(d) if i.kind == "symbol" and fnmatchcase(i.name, n)]:
        # A split renumbers the wires, so each part reads a new capture.
        part = next(i for i in items(d) if i.name == name)
        pins = [p for _, p in visit(part.obj, Pin) if (n := d.nets.find(p)) is not None and n.name == net]
        schematic = Schematic.of(d)
        wire = None
        for sheet in schematic.sheets if schematic else []:
            for cluster in _clusters(sheet.frame):
                for w in cluster.wires:
                    if any(w.start is p or w.end is p for p in pins) and len(cluster.wires) > 1:
                        wire = w
        if wire is not None:
            d.schematic.split_net(wire)
            done.append(name)
    return done


def _clusters(g: Any) -> list[Any]:
    out = list(g.clusters)
    for child in g.groups:
        out += _clusters(child)
    return out


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def _page(d: Any, item: Item) -> Any:
    """Returns a symbol's transform on the page."""
    from jitx.schematic import Schematic

    def walk(g: Any, parent: Any) -> Any:
        page = parent * g.transform
        for sym in g.symbols:
            if sym is item.obj:
                return page * sym.transform
        for child in g.groups:
            if (t := walk(child, page)) is not None:
                return t
        return None

    schematic = Schematic.of(d)
    for sheet in schematic.sheets if schematic else []:
        for child in sheet.frame.groups:
            if (t := walk(child, sheet.frame.transform)) is not None:
                return t
    raise ValueError(f"{item.name} is not on the schematic")


def _batch_move(b: Any, item: Item, xy: tuple[int, int] | None, angle: int | None) -> None:
    from jitx.circuit import Annotation
    from jitx.schematic import NetLabel, NetSymbol, SchematicGroupLayout
    from jitx.symbol import Symbol

    match item.obj:
        case Symbol() as o:
            b.place(o, xy, angle)
        case SchematicGroupLayout() as o:
            b.move_group(o, xy or item.xy, angle)
        case NetLabel() | NetSymbol() as o:
            b.place_label(o, xy, angle)
        case Annotation() as o:
            b.place_annotation(o, xy, angle)


def _cli() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Aligns and turns things on a schematic.")
    parser.add_argument("design", help="module.path.DesignClass, as given to jitx design session")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ls", help="list what can be named")
    p = sub.add_parser("align", help="line things up with the first one")
    p.add_argument("axis", choices=["x", "y"])
    p.add_argument("names", nargs="+")
    p.add_argument("--step", type=int)
    p = sub.add_parser("rotate", help="turn things to the first one's rotation")
    p.add_argument("names", nargs="+")
    p.add_argument("--angle", type=int, choices=[0, 90, 180, 270])
    args = parser.parse_args()
    if args.cmd == "ls":
        call = "names(d)"
    elif args.cmd == "align":
        call = f"align(d, {args.axis!r}, *{args.names!r}, step={args.step!r})"
    else:
        call = f"rotate(d, *{args.names!r}, angle={args.angle!r})"
    script = (
        "import runpy\n"
        f"globals().update(runpy.run_path({str(Path(__file__).resolve())!r}))\n"
        "def main(d):\n"
        f"    return {call}\n"
    )
    run = subprocess.run(
        [sys.executable, "-m", "jitx", "design", "exec", args.design, "-c", script],
        check=False,
    )
    return run.returncode


if __name__ == "__main__":
    sys.exit(_cli())
