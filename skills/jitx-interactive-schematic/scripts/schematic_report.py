"""Report the schematic of a design held by `jitx design session`, and check it.

Run against a running session, from the project root:

    jitx design exec <module.path.DesignClass> <this file>              # state and checks
    jitx design exec <module.path.DesignClass> <this file> -f baseline  # record the drawn netlist

Each writes JSON under ``.jitx/interactive-schematic/<design>/`` in the
directory the session was started in, and returns a short summary that
``exec`` prints. Coordinates are page positions in schematic grid units, from
the page's SW corner, the space ``d.schematic.place`` and ``move_group`` take.

``main`` writes ``state.json``:

* ``sheets``: index, title, frame position and size, symbol count.
* ``groups``: path, sheet, ``top`` (a group of the sheet's frame), page box
  ``[x0, y0, x1, y1]``.
* ``symbols``: reference designator, component path, unit, sheet, group path,
  position, rotation, ``mirrored``, the box its drawing covers (``body``),
  each pin's position (``pins``, where the pin meets the body) and net,
  where each pin's wire starts (``pin_ends``, ``pin.length`` further out:
  2 grid units on most IC symbols), and its texts (``ref``, ``value`` or
  other) with the box each takes.
* ``labels``: net, sheet, group, kind (``label`` or ``net_symbol``), position,
  rotation, ``on_wire`` (a label on a wire moves with it and cannot be placed),
  ``at_ic_pin`` (wired straight to a pin of a symbol with more than two pins).

and ``checks.json``, whose counts the summary carries:

* ``four_way``: points where four or more wire segments meet. The runtime
  removes these when it lays a sheet out, and warns when it cannot; this
  lists the ones left.
* ``mirrored``: drawn symbols (not box symbols) drawn mirrored. A box
  symbol, an IC or connector with more than three pins, may be mirrored,
  and so may a resistor, capacitor, inductor or ferrite bead.
  ``mirrored_transistors`` are those whose reference designator starts
  with ``Q``, ``M`` or ``T``.
* ``turned_net_symbols``: net symbols not at rotation 0. A ground or supply
  symbol is drawn pointing down or up at rotation 0.
* ``ground_not_below``: two-pin parts on ground drawn with ground not at the
  bottom (a capacitor level or upside down, a resistor upside down).
* ``wires_through_symbols``: wire segments that cross a symbol's body.
* ``group_overlaps``: top-level groups on one sheet whose boxes overlap.
* ``tight_gaps``: top-level groups on one sheet closer than 4 grid units.
* ``sheet_balance``: sheets whose groups sit off the frame's centre, or hold
  a group that lines up with no other, with the offset, the share of the
  frame the groups cover, and the groups that line up with nothing.
* ``sparse_sheets``: sheets whose groups cover less than a third of the
  frame, so the drawing prints small. The frame size comes from the
  design's paper size (a ``jitx.paper.Paper`` field on the design class),
  which only the design's code can change.
* ``near_labels``: labels or net symbols of one net, on one sheet and in
  one top-level group, within a tenth of the frame's width of each other,
  leaving out labels on an IC's or connector's own pins.
  A wire can join each cluster under one label.
* ``long_wires``: wires ending on a pin that run longer than a quarter of
  the frame's width, usually to a part drawn far from its pin.
* ``jagged_symbols``: symbols whose body centre lines up with no other
  symbol's on the sheet, across or down.
* ``unaligned_rows``: two-pin parts on the same pair of nets as others on
  their sheet that sit outside the largest row or column of them.
* ``sideways_pins``: pins of two-pin parts whose wire leaves sideways or
  back past the part; a quarter turn usually straightens it.
* ``off_frame``: top-level groups that reach past their sheet's frame, with
  ``larger_than_sheet`` naming any symbol in the group too big for the sheet.
* ``unlabelled_pieces``: nets drawn in more than one piece where a piece has
  no label or net symbol, so a reader cannot tell the pieces are joined.
* ``support_off_sheet``: two-pin parts (R, C, L, FB) none of whose ICs (U)
  has a unit on the part's sheet. A part's ICs are those in its own circuit,
  or, when its circuit has none, those it shares a non-ground net with.
* ``support_map``: for each support part, the IC units it reaches through a
  signal net; ``support_far``: those more than 30 grid units from all of them.
* ``crossings``: points where wires of two nets cross. The summary's
  ``crossing_nets`` names the nets in the most of them.
* ``rail_crossings``: per sheet, rail and ground nets whose wires cross
  other nets' wires, with the count and the two-pin parts on the
  connected pieces of wire that cross.
* ``label_clash``: labels whose text runs over another label or a symbol.
* ``text_clash``: a symbol's reference or value text that runs over another
  symbol's body or text, a label, a wire, or past the frame.
* ``crowded_labels``: labels with less than a grid unit of clear space to
  another label or a wire of another net.
* ``bent_label_wires``: wires ending at a label that bend, where moving the
  label in line would leave them straight.
* ``labels_near_wires``: labels close to a wire of their own net in another
  piece.
* ``tiny_jogs``: wire segments of 1 or 2 grid units between two bends.
* ``ground_runs``: ground wires that step down and across past their parts.
* ``heavy_wires``: one wire joining several pins of an IC to several
  two-pin parts over a long run; a label at each end reads better.
* ``tangled_crossings``: the ``crossings`` near a bend of either wire; only
  these count in the cost. The rest cross two straight runs.
* ``turned_boxes``: ICs, connectors, ESD parts and test points at a rotation
  other than 0.
* ``same_sheet_labels``: signal nets drawn with labels that never leave
  one sheet.
* ``label_balance``: per top-level group, wires, labels and net symbols.
* ``netlist``: the pins each drawn net reaches through its wires, compared with
  ``netlist-baseline.json`` (written by ``-f baseline``, or by the first
  ``main`` when none exists). ``netlist_changed`` lists nets that gained or
  lost a pin since the baseline.

The summary also compares this run with the one before:

* ``changed``: symbols that moved, turned, flipped or changed sheet since
  the previous ``state.json`` (kept as ``state-prev.json``, which
  ``schematic_align.py``'s ``undo`` reads).
* ``changed_sheets``: the sheets those symbols are on.
* ``since_last``: each check whose count rose (``worse``) or fell
  (``better``) since the previous ``checks.json``.
* ``cost``: the layout cost, a weighted sum of wire corners, net labels and
  net symbols (counted alike), jagged symbols, crossings, wire length (mm),
  sheets, the area the drawing covers (mm²), symbols past their frame and
  the frame area left empty (mm²). Lower is better. ``terms`` gives each
  weighted share, ``measures`` the raw values; ``COST_WEIGHTS`` holds the
  weights. ``cost_before`` is the previous run's total (``cost.json``).
* ``untangle_sheets``: each sheet with crossings, its count and the
  ``untangle`` call to run on it.
* ``next``: ``keep``, or ``undo`` naming the cost or check that rose since
  the run before (``stop`` when the drawn netlist changed). After a step
  that changed groups, sheets or labelled pieces, which ``undo`` cannot take
  back, a rise in cost alone is kept and a watched check that rose says
  ``fix``.
* ``step_log``: ``steps.jsonl``, one line per run with the cost before and
  after, the checks that got worse and better, the sheets and ``next``,
  and ``unanswered``: the run before's ``undo`` or ``stop`` when nothing
  answered it. ``schematic_align.py``'s ``undo`` and ``keep`` write the
  answers, and its editing helpers refuse to run while one is open.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

Box = tuple[float, float, float, float]
Point = tuple[float, float]
Segment = tuple[Point, Point]

GROUND = re.compile(r"(^|[^A-Z])(A|D|P|S|CHASSIS)?(GND|VSS|GROUND)", re.IGNORECASE)
TWO_PIN = re.compile(r"^(R|C|L|FB)\d")
IC = re.compile(r"^U\d")
CONNECTOR = re.compile(r"^(J|P|CN)\d")
TRANSISTOR = re.compile(r"^(Q|M|T)\d")
# Resistors, capacitors, inductors and ferrite beads look the same mirrored.
PASSIVE = re.compile(r"^(R|C|L|FB)\d")
# A box symbol: an IC or connector drawn as a box with pins. Mirroring one
# moves its pins to the other side and keeps its text upright.
BOX = re.compile(r"^(U|J|P|CN)\d")


def is_box(s: dict[str, Any]) -> bool:
    return bool(BOX.match(s["ref"] or "")) and len(s.get("pins", [])) > 3
LIST_LIMIT = 40


# --- Geometry and checks on plain data (no jitx needed) ---------------------


def segments(points: Sequence[Point]) -> list[Segment]:
    """Returns the straight pieces of a polyline, dropping zero-length ones."""
    return [(a, b) for a, b in zip(points, points[1:]) if a != b]


def four_way(wires: Iterable[Sequence[Point]]) -> list[Point]:
    """Returns the points where four or more segment ends meet.

    A polyline's end counts once at its point, a bend twice, and a point
    inside another segment twice (the segment passes through it). Pass the
    wires of one net: wires of different nets crossing without a junction
    are not joined.
    """
    degree: Counter[Point] = Counter()
    segs: list[Segment] = []
    for wire in wires:
        pieces = segments(wire)
        segs += pieces
        for a, b in pieces:
            degree[a] += 1
            degree[b] += 1
    for p in list(degree):
        for a, b in segs:
            if p != a and p != b and _on_segment(p, a, b):
                degree[p] += 2
    return sorted(p for p, n in degree.items() if n >= 4)


def _on_segment(p: Point, a: Point, b: Point) -> bool:
    (px, py), (ax, ay), (bx, by) = p, a, b
    if ax == bx == px:
        return min(ay, by) <= py <= max(ay, by)
    if ay == by == py:
        return min(ax, bx) <= px <= max(ax, bx)
    return False


def crosses_box(seg: Segment, box: Box) -> bool:
    """True if an axis-aligned segment passes through the inside of a box."""
    (ax, ay), (bx, by) = seg
    x0, y0, x1, y1 = box
    if ay == by:
        return y0 < ay < y1 and min(ax, bx) < x1 and max(ax, bx) > x0
    if ax == bx:
        return x0 < ax < x1 and min(ay, by) < y1 and max(ay, by) > y0
    return False


def overlaps(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def outside(inner: Box, outer: Box) -> bool:
    return (
        inner[0] < outer[0]
        or inner[1] < outer[1]
        or inner[2] > outer[2]
        or inner[3] > outer[3]
    )


def is_ground(net: str | None) -> bool:
    return bool(net) and bool(GROUND.search(net or ""))


def _circuit(path: str | None) -> str:
    return (path or "").rpartition(".")[0]


def support_off_sheet(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns two-pin parts whose ICs are all on other sheets.

    A part's ICs are those in its own circuit (the same parent in the design
    tree) and, when its circuit has none, those it shares a non-ground net
    with. It is listed only when none of them has a unit on the part's sheet
    (a unit with a pin on one of the part's nets, when there is one),
    and it shares no net with a connector on its sheet that no IC reaches.
    """
    net_refs: dict[str, set[str]] = defaultdict(set)
    for s in symbols:
        for n in s["pin_nets"]:
            if n:
                net_refs[n].add(s["ref"] or "")
    ic_sheets: dict[str, set[int]] = defaultdict(set)
    ic_nets: dict[str, set[str]] = defaultdict(set)
    # The sheets where each IC has a unit with a pin on each net.
    ic_net_sheets: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    ic_circuit: dict[str, str] = {}
    for s in symbols:
        if IC.match(s["ref"] or ""):
            ic_sheets[s["ref"]].add(s["sheet"])
            ic_nets[s["ref"]].update(n for n in s["pin_nets"] if n)
            for n in s["pin_nets"]:
                if n:
                    ic_net_sheets[s["ref"]][n].add(s["sheet"])
            ic_circuit[s["ref"]] = _circuit(s["path"])
    found = []
    seen: set[str] = set()
    for s in symbols:
        ref = s["ref"] or ""
        if not TWO_PIN.match(ref) or ref in seen:
            continue
        seen.add(ref)
        if any(
            not any(IC.match(r) for r in net_refs[n])
            and any(
                CONNECTOR.match(o["ref"] or "") and o["sheet"] == s["sheet"]
                for o in symbols
                if o["ref"] in net_refs[n]
            )
            for n in s["pin_nets"]
            if n and not is_ground(n)
        ):
            continue
        circuit = _circuit(s["path"])
        ics = sorted(ic for ic, c in ic_circuit.items() if c == circuit)
        if not ics:
            nets = {n for n in s["pin_nets"] if n and not is_ground(n)}
            ics = sorted(ic for ic, n in ic_nets.items() if nets & n)
        nets = {n for n in s["pin_nets"] if n and not is_ground(n)}
        # A part belongs with the units that have pins on its nets; when no
        # unit shares a net with it, with any unit of its ICs.
        home = {
            ic: set().union(*(ic_net_sheets[ic].get(n, set()) for n in nets)) or ic_sheets[ic]
            for ic in ics
        }
        if ics and not any(s["sheet"] in home[ic] for ic in ics):
            found.append(
                {
                    "ref": ref,
                    "sheet": s["sheet"],
                    "ics": {ic: sorted(home[ic]) for ic in ics},
                }
            )
    return found


def ground_not_below(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns two-pin parts drawn with ground not at the bottom.

    A capacitor with one pin on ground is listed when that pin is not below
    the other; a resistor, when it is above the other. A resistor drawn
    level, on a stub out from a pin, is fine.
    """
    found = []
    for s in symbols:
        ref = s["ref"] or ""
        pins, nets = s.get("pins") or [], s["pin_nets"]
        if not TWO_PIN.match(ref) or len(pins) != 2 or len(nets) != 2:
            continue
        grounds = [is_ground(n) for n in nets]
        if grounds.count(True) != 1:
            continue
        g, o = (pins[0], pins[1]) if grounds[0] else (pins[1], pins[0])
        if (ref.startswith("C") and g[1] >= o[1]) or (not ref.startswith("C") and g[1] > o[1]):
            found.append({"ref": ref, "sheet": s["sheet"], "ground_pin": g, "other_pin": o})
    return found


CHAR_W = 0.62  # grid units per label character, estimated
LABEL_H = 0.8
FAR = 30  # grid units between a support part and its unit before it is far


LATTICE_CLEAR = 2  # grid units between a lattice crossing and the nearest bend of either wire


def crossings(wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns the points where a horizontal wire of one net crosses a
    vertical wire of another on the same sheet, neither ending there.
    ``lattice`` marks a crossing of two straight runs, clear of bends."""
    hs, vs = [], []
    for w in wires:
        pts = simplify(w["points"])
        for k, (a, b) in enumerate(zip(pts, pts[1:])):
            # Which ends of the segment are bends, not the wire's own ends.
            bends = (k > 0, k < len(pts) - 2)
            if a[1] == b[1]:
                hs.append((w, a, b, bends))
            elif a[0] == b[0]:
                vs.append((w, a, b, bends))

    def room(lo: float, hi: float, at: float, a: float, bends: tuple[bool, bool]) -> float:
        # Distance from the crossing to the nearer bend at either end.
        first, second = (bends if a == lo else bends[::-1])
        gaps = [at - lo] if first else []
        gaps += [hi - at] if second else []
        return min(gaps, default=LATTICE_CLEAR)

    out = []
    for hw, ha, hb, hbend in hs:
        x0, x1 = sorted((ha[0], hb[0]))
        for vw, va, vb, vbend in vs:
            if hw["sheet"] != vw["sheet"] or hw["net"] == vw["net"]:
                continue
            y0, y1 = sorted((va[1], vb[1]))
            if x0 < va[0] < x1 and y0 < ha[1] < y1:
                clear = min(room(x0, x1, va[0], ha[0], hbend), room(y0, y1, ha[1], va[1], vbend)) >= LATTICE_CLEAR
                out.append({
                    "sheet": hw["sheet"],
                    "at": [va[0], ha[1]],
                    "nets": sorted((hw["net"], vw["net"])),
                    "clear": clear,
                })
    # A crossing well clear of both wires' bends is a crossing of two
    # straight runs, as in a lattice of pin wires and pull-up drops.
    for x in out:
        x["lattice"] = x.pop("clear")
    return out


def tangled(cross: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns the crossings that are not part of a lattice of straight wires."""
    return [x for x in cross if not x.get("lattice")]


def label_box(x: float, y: float, rotation: int, text: str) -> Box:
    """Returns the page box a label's text takes, anchored at (x, y)."""
    n = 0.4 + CHAR_W * len(text or "")
    h = LABEL_H / 2
    if rotation == 0:
        return (x, y - h, x + n, y + h)
    if rotation == 180:
        return (x - n, y - h, x, y + h)
    if rotation == 90:
        return (x - h, y, x + h, y + n)
    return (x - h, y - n, x + h, y)


def label_clash(
    labels: list[dict[str, Any]], symbols: list[dict[str, Any]], wires: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Returns labels whose text runs over another label's text, a symbol's
    body, a symbol's reference or value text, or a wire of another net, on
    the same sheet."""
    boxes = [(lab, label_box(lab["at"][0], lab["at"][1], lab["rotation"], lab["net"])) for lab in labels if lab["kind"] == "label"]
    out = []
    for i, (lab, box) in enumerate(boxes):
        hit = [o["net"] for j, (o, ob) in enumerate(boxes) if j != i and o["sheet"] == lab["sheet"] and overlaps(box, ob)]
        hit += [
            s["ref"] or "?"
            for s in symbols
            if s["sheet"] == lab["sheet"] and s["body"] and overlaps(box, _shrink(tuple(s["body"]), 0.4))
        ]
        hit += [
            f"{s['ref'] or '?'} {tx['kind']}"
            for s in symbols
            if s["sheet"] == lab["sheet"]
            for tx in s.get("texts", [])
            if tx["kind"] != "text" and overlaps(box, _shrink(tuple(tx["box"]), 0.1))
        ]
        hit += sorted({
            f"wire {w['net']}" for w in wires or []
            if w["sheet"] == lab["sheet"] and w["net"] != lab["net"]
            and any(crosses_box(seg, box) for seg in segments([tuple(q) for q in w["points"]]))
        })
        if hit:
            out.append({"net": lab["net"], "sheet": lab["sheet"], "at": lab["at"], "over": hit})
    return out


def text_clash(
    symbols: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    wires: list[dict[str, Any]],
    frames: dict[int, Box],
) -> list[dict[str, Any]]:
    """Returns symbols whose reference or value text runs over another
    symbol's body or text, a label, a wire, or past the sheet's frame."""
    label_boxes = [
        (lab, label_box(lab["at"][0], lab["at"][1], lab["rotation"], lab["net"]))
        for lab in labels
        if lab["kind"] == "label"
    ]
    out = []
    for s in symbols:
        for tx in s.get("texts", []):
            if tx["kind"] == "text":
                continue
            box = _shrink(tuple(tx["box"]), 0.1)
            hit = [
                o["ref"] or "?"
                for o in symbols
                if o is not s and o["sheet"] == s["sheet"] and o["body"] and overlaps(box, tuple(o["body"]))
            ]
            hit += [
                f"{o['ref'] or '?'} {ot['kind']}"
                for o in symbols
                if o is not s and o["sheet"] == s["sheet"]
                for ot in o.get("texts", [])
                if ot["kind"] != "text" and overlaps(box, tuple(ot["box"]))
            ]
            hit += [f"label {lab['net']}" for lab, lb in label_boxes if lab["sheet"] == s["sheet"] and overlaps(box, lb)]
            hit += sorted({
                f"wire {w['net']}"
                for w in wires
                if w["sheet"] == s["sheet"]
                and any(crosses_box(seg, box) for seg in segments([tuple(p) for p in w["points"]]))
            })
            if s["sheet"] in frames and outside(box, frames[s["sheet"]]):
                hit.append("frame")
            if hit:
                out.append({"symbol": s["ref"], "unit": s["unit"], "sheet": s["sheet"], "text": tx["kind"], "over": hit})
    return out


def _shrink(b: Box, d: float) -> Box:
    return (b[0] + d, b[1] + d, b[2] - d, b[3] - d)


def _gap(a: Box, b: Box) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return (dx * dx + dy * dy) ** 0.5


def support_far(symbols: list[dict[str, Any]], far: int = FAR) -> list[dict[str, Any]]:
    """Returns support parts more than ``far`` grid units from every unit
    ``support_map`` ties them to on their sheet."""
    body = {}
    for s in symbols:
        if IC.match(s["ref"] or "") and s["body"]:
            body[s["ref"] if s["unit"] == 0 else f"{s['ref']}/{s['unit']}"] = (s["sheet"], tuple(s["body"]))
    served = support_map(symbols)
    out = []
    for s in symbols:
        units = served.get(s["ref"] or "", []) if s["body"] else []
        near = [u for u in units if u in body and body[u][0] == s["sheet"]]
        if near and all(_gap(tuple(s["body"]), body[u][1]) > far for u in near):
            out.append({"ref": s["ref"], "sheet": s["sheet"], "units": near})
    return out


def tight_gaps(groups: list[dict[str, Any]], least: int = 4) -> list[dict[str, Any]]:
    """Returns pairs of top-level groups on one sheet that do not overlap
    but are closer than ``least`` grid units."""
    tops = [g for g in groups if g["top"]]
    return [
        {"sheet": a["sheet"], "groups": [a["path"], b["path"]], "gap": round(gap, 1)}
        for i, a in enumerate(tops)
        for b in tops[i + 1 :]
        if a["sheet"] == b["sheet"]
        and not overlaps(tuple(a["box"]), tuple(b["box"]))
        and (gap := _gap(tuple(a["box"]), tuple(b["box"]))) < least
    ]


def sheet_balance(
    groups: list[dict[str, Any]], sheets: list[dict[str, Any]], off: float = 0.2
) -> list[dict[str, Any]]:
    """Returns sheets whose top-level groups sit off the frame's centre, or
    hold a group that shares no edge or centre line with another group.

    ``offset`` is how far the groups' joint box's centre is from the frame's
    centre, as fractions of the frame's width and height; a sheet is listed
    when their sum is over ``off``. ``fill`` is the share of the frame that
    box covers.
    """
    out = []
    for sh in sheets:
        tops = [tuple(g["box"]) for g in groups if g["top"] and g["sheet"] == sh["index"]]
        names = [g["path"] for g in groups if g["top"] and g["sheet"] == sh["index"]]
        if not tops:
            continue
        fx0, fy0, fx1, fy1 = sh["frame"]
        w, h = fx1 - fx0, fy1 - fy0
        x0, y0 = min(b[0] for b in tops), min(b[1] for b in tops)
        x1, y1 = max(b[2] for b in tops), max(b[3] for b in tops)
        dx = abs((x0 + x1) / 2 - (fx0 + fx1) / 2) / w
        dy = abs((y0 + y1) / 2 - (fy0 + fy1) / 2) / h

        def lines(b: Box) -> list[tuple[str, float]]:
            return [("x", b[0]), ("x", b[2]), ("x", (b[0] + b[2]) / 2), ("y", b[1]), ("y", b[3]), ("y", (b[1] + b[3]) / 2)]

        unaligned = [
            names[i]
            for i, b in enumerate(tops)
            if len(tops) > 1
            and not any(
                k == k2 and abs(v - v2) <= 1
                for j, o in enumerate(tops)
                if j != i
                for k, v in lines(b)
                for k2, v2 in lines(o)
            )
        ]
        if dx + dy > off or unaligned:
            out.append({
                "sheet": sh["index"],
                "offset": [round(dx, 2), round(dy, 2)],
                "fill": round((x1 - x0) * (y1 - y0) / (w * h), 2),
                "unaligned": unaligned,
            })
    return out


NEAR = 0.1  # share of the frame's width within which labels of one net are near
LONG = 0.25  # share of the frame's width past which a wire to a pin is long


def _length(points: Sequence[Point]) -> float:
    return sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(points, points[1:]))


def long_wires(
    wires: list[dict[str, Any]], sheets: list[dict[str, Any]], share: float = LONG
) -> list[dict[str, Any]]:
    """Returns wires that end on a pin and are longer than ``share`` of their
    frame's width, with the pins they end on and their length. Such a wire
    usually reaches one part drawn far from the pin it serves."""
    width = {sh["index"]: sh["frame"][2] - sh["frame"][0] for sh in sheets}
    out = []
    for w in wires:
        pins = [e for e in w.get("ends", []) if e]
        length = _length([tuple(p) for p in w["points"]])
        if pins and length > share * width[w["sheet"]]:
            out.append({"net": w["net"], "sheet": w["sheet"], "pins": pins, "length": round(length)})
    return out


def near_labels(
    labels: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    sheets: list[dict[str, Any]],
    share: float = NEAR,
) -> list[dict[str, Any]]:
    """Returns clusters of two or more labels or net symbols of one net, on
    one sheet and in one top-level group, each within ``share`` of the
    frame's width of another. Labels wired straight to a pin of an IC or
    connector are left out: they name that pin. A wire inside the group can join them under
    one label (``schematic_align.py``'s ``join_labels``)."""
    width = {sh["index"]: sh["frame"][2] - sh["frame"][0] for sh in sheets}
    tops = sorted((g["path"] for g in groups if g["top"]), key=len, reverse=True)

    def top(group: str) -> str:
        return next((t for t in tops if group == t or group.startswith(t + ".")), group)

    by_key: dict[tuple[str, int, str, str], list[dict[str, Any]]] = defaultdict(list)
    for lab in labels:
        if not lab["on_wire"] and not lab.get("at_ic_pin"):
            by_key[(lab["net"], lab["sheet"], top(lab["group"]), lab["kind"])].append(lab)
    out = []
    for (net, sheet, group, kind), labs in sorted(by_key.items()):
        for cluster in cluster_points([tuple(lab["at"]) for lab in labs], share * width[sheet]):
            if len(cluster) > 1:
                out.append({"net": net, "sheet": sheet, "group": group, "kind": kind, "at": [list(labs[i]["at"]) for i in cluster]})
    return out


def cluster_points(points: Sequence[Point], within: float) -> list[list[int]]:
    """Returns the indexes of the points in groups where each point is
    within ``within`` (along x plus along y) of another in its group."""
    parent = list(range(len(points)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for i, a in enumerate(points):
        for j in range(i):
            b = points[j]
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) <= within:
                parent[root(i)] = root(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(points)):
        groups[root(i)].append(i)
    return list(groups.values())


SPARSE = 0.35  # share of the frame below which a sheet's drawing is small on the page


def sparse_sheets(
    groups: list[dict[str, Any]], sheets: list[dict[str, Any]], least: float = SPARSE
) -> list[dict[str, Any]]:
    """Returns sheets whose top-level groups' joint box covers less than
    ``least`` of the frame, with the share it covers and the frame size.
    The drawing on such a sheet prints small; the frame comes from the
    design's paper size, which only the design's code can change."""
    out = []
    for sh in sheets:
        tops = [g["box"] for g in groups if g["top"] and g["sheet"] == sh["index"]]
        if not tops:
            continue
        fx0, fy0, fx1, fy1 = sh["frame"]
        x0, y0 = min(b[0] for b in tops), min(b[1] for b in tops)
        x1, y1 = max(b[2] for b in tops), max(b[3] for b in tops)
        fill = (x1 - x0) * (y1 - y0) / ((fx1 - fx0) * (fy1 - fy0))
        if fill < least:
            out.append({"sheet": sh["index"], "fill": round(fill, 2), "frame": [fx1 - fx0, fy1 - fy0]})
    return out


# Weights of the layout cost. A lower cost is a better layout. Areas are in
# mm², wire length in mm.
COST_WEIGHTS = {
    "content_area": 5.81130100777393e-07,
    "corners": 0.06517038279507774,
    "crossings": 0.037546044589135956,
    "jagged_symbols": 0.0753690537206324,
    "net_symbols": 0.023849456750772838,
    "out_of_bounds": 50.0,
    "sheet_count": 1.0,
    "wasted_page_area": 1.684318872832248e-07,
    "wire_length": 0.00038021912037034287,
}


def corners(points: Sequence[Point]) -> int:
    """Counts the turns along a wire."""
    dirs = [(_sign(b[0] - a[0]), _sign(b[1] - a[1])) for a, b in segments(points) if a != b]
    return sum(1 for a, b in zip(dirs, dirs[1:]) if a != b)


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def jagged_symbols(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns symbols whose body centre lines up, across or down, with no
    other symbol's on the same sheet."""
    centres = [
        (s, ((s["body"][0] + s["body"][2]) / 2, (s["body"][1] + s["body"][3]) / 2))
        for s in symbols
        if s["body"]
    ]
    return [
        {"symbol": s["ref"], "unit": s["unit"], "sheet": s["sheet"]}
        for s, (x, y) in centres
        if not any(
            o is not s and o["sheet"] == s["sheet"] and (abs(ox - x) < 0.5 or abs(oy - y) < 0.5)
            for o, (ox, oy) in centres
        )
    ]


def _centre(s: dict[str, Any]) -> Point:
    b = s["body"]
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def unaligned_rows(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns two-pin parts that share both nets with other two-pin parts on
    their sheet but sit outside the largest row or column of them.

    Parts on the same pair of nets form a set. Of each set, the most parts
    whose body centres share one y (a row) or one x (a column) are in line;
    each entry names the set's nets, the parts in line and the rest.
    """
    sets: dict[tuple[int, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
    for s in symbols:
        nets = s["pin_nets"]
        if s["body"] and TWO_PIN.match(s["ref"] or "") and len(nets) == 2 and all(nets) and nets[0] != nets[1]:
            sets[(s["sheet"], tuple(sorted(nets)))].append(s)
    out = []
    for (sheet, nets), parts in sorted(sets.items()):
        if len(parts) < 2:
            continue
        lines: dict[tuple[str, float], list[str]] = defaultdict(list)
        for s in parts:
            x, y = _centre(s)
            lines[("row", round(y))].append(s["ref"])
            lines[("column", round(x))].append(s["ref"])
        (kind, _), in_line = max(lines.items(), key=lambda kv: len(kv[1]))
        rest = sorted(s["ref"] for s in parts if s["ref"] not in in_line)
        if rest:
            out.append({"sheet": sheet, "nets": list(nets), kind: sorted(in_line), "outside": rest})
    return out


def sideways_pins(symbols: list[dict[str, Any]], wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns pins of two-pin parts whose wire leaves sideways or doubles
    back past the part, instead of running straight out from the pin.

    Turning such a part a quarter turn usually lets its wires run straight.
    """
    ends: dict[tuple[int, Point], list[Point]] = defaultdict(list)
    for w in wires:
        pts = [tuple(p) for p in w["points"]]
        if len(pts) < 2:
            continue
        for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
            ends[(w["sheet"], a)].append(b)
    out = []
    for s in symbols:
        if not TWO_PIN.match(s["ref"] or "") or len(s["pins"]) != 2:
            continue
        (ax, ay), (bx, by) = (tuple(p) for p in s["pins"])
        for (px, py), (ox, oy), net in (((ax, ay), (bx, by), s["pin_nets"][0]), ((bx, by), (ax, ay), s["pin_nets"][1])):
            out_dir = (_sign(px - ox), _sign(py - oy))
            for nx, ny in ends.get((s["sheet"], (px, py)), []):
                step = (_sign(nx - px), _sign(ny - py))
                if step != out_dir:
                    out.append({"symbol": s["ref"], "sheet": s["sheet"], "net": net})
                    break
    return out


def over_part(seg: Segment, s: dict[str, Any]) -> bool:
    """True if an axis-aligned segment runs over a symbol's body.

    On a two-pin part a wire along one of its long sides also counts, since
    the drawing (a resistor's zigzag, a capacitor's plates) reaches that edge.
    The ends of a two-pin part are its pin tips, so a wire leaving a pin
    sideways does not count.
    """
    if not (TWO_PIN.match(s["ref"] or "") and len(s.get("pins", [])) == 2):
        return crosses_box(seg, tuple(s["body"]))
    (ax, ay), (bx, by) = seg
    x0, y0, x1, y1 = s["body"]
    (px, _), (qx, _) = s["pins"]
    upright = px == qx
    if ax == bx:
        inside_x = x0 <= ax <= x1 if upright else x0 < ax < x1
        return inside_x and min(ay, by) < y1 and max(ay, by) > y0
    if ay == by:
        inside_y = y0 < ay < y1 if upright else y0 <= ay <= y1
        return inside_y and min(ax, bx) < x1 and max(ax, bx) > x0
    return False


def parallel_wires(wires: list[dict[str, Any]], gap: float = 6, overlap: float = 4) -> list[dict[str, Any]]:
    """Returns pairs of parallel wire segments of one net on one sheet that
    run side by side, at most ``gap`` apart and alongside each other for more
    than ``overlap``, where each joins at least three wire ends along it.
    One net drawn as two parallel wires (a rail split in two above a row of
    capacitors) reads as two nets. Wires that drop side by side to separate
    parts join only their own two ends, and are left out."""
    by_key: dict[tuple[str, int], list[Segment]] = defaultdict(list)
    ends_of: dict[tuple[str, int], list[Point]] = defaultdict(list)
    for w in wires:
        pts = [tuple(p) for p in w["points"]]
        by_key[(w["net"], w["sheet"])] += segments(pts)
        ends_of[(w["net"], w["sheet"])] += [pts[0], pts[-1]]
    out = []
    for (net, sheet), segs in sorted(by_key.items()):
        ends = set(ends_of[(net, sheet)])

        # A rail is drawn as many short wires meeting at junctions: join the
        # pieces on one line before counting what meets it.
        flat = _merge([(a[1], min(a[0], b[0]), max(a[0], b[0])) for a, b in segs if a[1] == b[1] and a != b])
        tall = _merge([(a[0], min(a[1], b[1]), max(a[1], b[1])) for a, b in segs if a[0] == b[0] and a != b])
        flat = [(c, lo, hi) for c, lo, hi in flat if sum(1 for x, y in ends if y == c and lo <= x <= hi) >= 3]
        tall = [(c, lo, hi) for c, lo, hi in tall if sum(1 for x, y in ends if x == c and lo <= y <= hi) >= 3]
        for axis, lines in (("y", flat), ("x", tall)):
            seen = set()
            for i, (c, lo, hi) in enumerate(lines):
                for c2, lo2, hi2 in lines[i + 1 :]:
                    if 0 < abs(c - c2) <= gap and min(hi, hi2) - max(lo, lo2) > overlap:
                        key = (min(c, c2), max(c, c2))
                        if key not in seen:
                            seen.add(key)
                            out.append({"net": net, "sheet": sheet, axis: list(key)})
    return out


def _merge(lines: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Joins collinear spans ``(c, lo, hi)`` on the same ``c`` that touch or overlap."""
    out: list[tuple[float, float, float]] = []
    for c, lo, hi in sorted(lines):
        if out and out[-1][0] == c and lo <= out[-1][2]:
            out[-1] = (c, out[-1][1], max(out[-1][2], hi))
        else:
            out.append((c, lo, hi))
    return out


FAR_LABEL = 15  # grid units of wire between a label and its pin before it is far


def far_labels(wires: list[dict[str, Any]], labels: list[dict[str, Any]], reach: float = FAR_LABEL) -> list[dict[str, Any]]:
    """Returns labels and net symbols at the end of a wire, longer than
    ``reach``, whose other end is a pin. A label belongs next to its pin."""
    # A label that sits on its wire moves with it and cannot be placed.
    at = {(lab["sheet"], tuple(lab["at"])): lab for lab in labels if not lab.get("on_wire")}
    # How many wire ends of each net meet at a point. A label where two or more
    # meet sits on a run between pins, like a rail, not at the end of one wire.
    ends_at: dict[tuple[Any, ...], int] = defaultdict(int)
    for w in wires:
        for i in (0, -1):
            ends_at[(w["sheet"], w["net"], tuple(w["points"][i]))] += 1
    out = []
    for w in wires:
        pts = [tuple(p) for p in w["points"]]
        ends = w.get("ends") or [None, None]
        for i in (0, -1):
            lab = at.get((w["sheet"], pts[i]))
            pin = ends[1] if i == 0 else ends[0]
            if lab is not None and lab["net"] == w["net"] and pin and _length(pts) > reach and ends_at[(w["sheet"], w["net"], pts[i])] < 2:
                out.append({"net": w["net"], "sheet": w["sheet"], "label_at": list(pts[i]), "pin": pin, "length": round(_length(pts))})
    return out


def simplify(points: Sequence[Point]) -> list[Point]:
    """Returns a wire's points without repeated or in-line ones, so each
    remaining inner point is a bend."""
    out: list[Point] = []
    for p in points:
        p = tuple(p)
        if out and p == out[-1]:
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if (a[0] == b[0] == p[0]) or (a[1] == b[1] == p[1]):
                out[-1] = p
                continue
        out.append(p)
    return out


def _seg_dist(p: Point, a: Point, b: Point) -> float:
    """Distance from a point to an axis-aligned segment."""
    x = min(max(p[0], min(a[0], b[0])), max(a[0], b[0]))
    y = min(max(p[1], min(a[1], b[1])), max(a[1], b[1]))
    return ((p[0] - x) ** 2 + (p[1] - y) ** 2) ** 0.5


def wire_pieces(wires: list[dict[str, Any]]) -> list[list[int]]:
    """Groups wires (by index) into the connected pieces of each net on each
    sheet: wires that share an end, or whose end lies on another's run."""
    parent = list(range(len(wires)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_key: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for i, w in enumerate(wires):
        by_key[(w["sheet"], w["net"])].append(i)
    for idx in by_key.values():
        for n, i in enumerate(idx):
            wi = [tuple(p) for p in wires[i]["points"]]
            for j in idx[n + 1:]:
                wj = [tuple(p) for p in wires[j]["points"]]
                touch = any(_on(e, segments(wj)) for e in (wi[0], wi[-1])) or any(_on(e, segments(wi)) for e in (wj[0], wj[-1]))
                if touch:
                    parent[root(i)] = root(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(wires)):
        groups[root(i)].append(i)
    return list(groups.values())


BENT_REACH = 3  # grid units a label sits off its pin's line before moving it in line is no longer a nudge


def bent_label_wires(wires: list[dict[str, Any]], labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns wires ending at a label that bend, where the label sits close
    enough to the line of the wire's other end that moving it in line would
    leave the wire straight. Labels at an IC's pin, and labels that sit on
    their wire (they move with it), are left out."""
    at = {(lab["sheet"], tuple(lab["at"])) for lab in labels if not lab.get("at_ic_pin") and not lab.get("on_wire")}
    out = []
    for w in wires:
        pts = simplify(w["points"])
        if len(pts) < 3:
            continue
        for i in (0, -1):
            if (w["sheet"], pts[i]) in at:
                other = pts[-1] if i == 0 else pts[0]
                off = min(abs(other[0] - pts[i][0]), abs(other[1] - pts[i][1]))
                if off <= BENT_REACH:
                    out.append({"net": w["net"], "sheet": w["sheet"], "label_at": list(pts[i]), "other_end": list(other), "bends": len(pts) - 2})
    return out


NEAR_WIRE = 3  # grid units between a label and a wire of its own net it could join


def labels_near_wires(wires: list[dict[str, Any]], labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns labels and net symbols within ``NEAR_WIRE`` of a wire of
    their own net that belongs to another piece: joining them saves a
    label."""
    pieces = wire_pieces(wires)
    piece_of = {i: n for n, idx in enumerate(pieces) for i in idx}
    # A piece that joins one pin to its label is a stub, not a wire to join.
    pins_in = [len({e for i in idx for e in (wires[i].get("ends") or []) if e}) for idx in pieces]
    out = []
    for lab in labels:
        p = tuple(lab["at"])
        own = {
            piece_of[i] for i, w in enumerate(wires)
            if w["sheet"] == lab["sheet"] and w["net"] == lab["net"] and _on(p, segments([tuple(q) for q in w["points"]]))
        }
        for i, w in enumerate(wires):
            if w["sheet"] != lab["sheet"] or w["net"] != lab["net"] or piece_of[i] in own or pins_in[piece_of[i]] < 2:
                continue
            d = min((_seg_dist(p, a, b) for a, b in segments([tuple(q) for q in w["points"]])), default=0)
            if 0 < d <= NEAR_WIRE:
                out.append({"net": lab["net"], "sheet": lab["sheet"], "label_at": list(p), "distance": round(d, 1)})
                break
    return out


JOG = 2  # grid units: a wire segment this short between two bends is a jog


def tiny_jogs(wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns wire segments of ``JOG`` grid units or less between two bends.
    A small jog looks out of place; a larger, clear bend reads better."""
    out = []
    for w in wires:
        pts = simplify(w["points"])
        for a, b in zip(pts[1:-2], pts[2:-1]):
            n = abs(a[0] - b[0]) + abs(a[1] - b[1])
            if 0 < n <= JOG:
                out.append({"net": w["net"], "sheet": w["sheet"], "at": [list(a), list(b)]})
    return out


def ground_runs(wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns ground wires that step down and across past their parts: two
    or more bends, reaching 6 or more grid units across and 4 or more down.
    A ground symbol under each part or row reads better."""
    out = []
    for w in wires:
        if not is_ground(w["net"]):
            continue
        pts = simplify(w["points"])
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        if len(pts) >= 4 and max(xs) - min(xs) >= 6 and max(ys) - min(ys) >= 4:
            out.append({"net": w["net"], "sheet": w["sheet"], "from": list(pts[0]), "to": list(pts[-1]), "ends": w.get("ends")})
    return out


HEAVY_LENGTH = 20  # grid units of wire in a piece before a heavy piece is worth splitting


def heavy_wires(wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns pieces of a signal or supply net (not ground) drawn as one
    wire that joins two or more pins of an IC or connector to two or more
    two-pin parts, over ``HEAVY_LENGTH`` grid units. Both ends carry weight:
    a label at the IC's pins and one on the parts makes a quieter drawing."""
    out = []
    for idx in wire_pieces(wires):
        w0 = wires[idx[0]]
        if is_ground(w0["net"]):
            continue
        ends = {e for i in idx for e in (wires[i].get("ends") or []) if e}
        refs = [e.split(".")[0] for e in ends]
        box_pins = [e for e, r in zip(ends, refs) if BOX.match(r)]
        parts = {r for r in refs if TWO_PIN.match(r)}
        length = sum(_length(wires[i]["points"]) for i in idx)
        if len(box_pins) >= 2 and len(parts) >= 2 and length > HEAVY_LENGTH:
            out.append({"net": w0["net"], "sheet": w0["sheet"], "pins": sorted(box_pins), "parts": sorted(parts), "length": round(length)})
    return out


ROOM = 1.0  # grid units of clear space a label needs around its text


def crowded_labels(labels: list[dict[str, Any]], symbols: list[dict[str, Any]], wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns labels whose text has less than ``ROOM`` of clear space to
    another label or a wire of another net, without overlapping it
    (overlaps are ``label_clash``)."""
    boxes = [(lab, label_box(lab["at"][0], lab["at"][1], lab["rotation"], lab["net"])) for lab in labels if lab["kind"] == "label"]
    out = []
    for i, (lab, box) in enumerate(boxes):
        grown = (box[0] - ROOM, box[1] - ROOM, box[2] + ROOM, box[3] + ROOM)
        near = [
            o["net"] for j, (o, ob) in enumerate(boxes)
            if j != i and o["sheet"] == lab["sheet"] and overlaps(grown, ob) and not overlaps(box, ob)
        ]
        near += sorted({
            f"wire {w['net']}" for w in wires
            if w["sheet"] == lab["sheet"] and w["net"] != lab["net"]
            and any(crosses_box(seg, grown) and not crosses_box(seg, box) for seg in segments([tuple(q) for q in w["points"]]))
        })
        if near:
            out.append({"net": lab["net"], "sheet": lab["sheet"], "at": lab["at"], "near": near})
    return out


def turned_boxes(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns symbols other than two-pin parts and transistors (ICs,
    connectors, ESD parts, test points) drawn at a rotation other than 0.
    Rotation 0 keeps their text upright and their ground pins down; it is
    preferred, and worth a bend or two of wire."""
    return [
        {"symbol": s["ref"], "unit": s["unit"], "sheet": s["sheet"], "rotation": s["rotation"]}
        for s in symbols
        if s["rotation"] != 0 and len(s.get("pins", [])) != 2 and not TRANSISTOR.match(s["ref"] or "")
    ]


def lying_dividers(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns resistor pairs that form a divider between a rail and ground
    (one resistor from the rail to a middle net, the other from that net to
    ground) where either lies on its side. A divider stands upright between
    the rails, like the capacitors beside it."""
    resistors = [
        s for s in symbols
        if (s["ref"] or "").startswith("R") and len(s.get("pins", [])) == 2 and len(s["pin_nets"]) == 2 and all(s["pin_nets"])
    ]
    out = []
    for a in resistors:
        for b in resistors:
            if a is b or a["sheet"] != b["sheet"]:
                continue
            mid = set(a["pin_nets"]) & set(b["pin_nets"])
            if len(mid) != 1:
                continue
            (m,) = mid
            top = next(n for n in a["pin_nets"] if n != m)
            bottom = next(n for n in b["pin_nets"] if n != m)
            if is_rail(m) or not RAIL.match(top) or not is_ground(bottom):
                continue
            lying = [s["ref"] for s in (a, b) if s["pins"][0][0] != s["pins"][1][0]]
            if lying:
                out.append({"sheet": a["sheet"], "rail": top, "middle": m, "parts": [a["ref"], b["ref"]], "lying": lying})
    return out


def labelled_partners(symbols: list[dict[str, Any]], labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns two-pin parts joined by labels to the one pin of a box symbol
    their net reaches on that sheet. Such a part sits beside the pin, turned
    to face it and wired straight to it, with no label."""
    pins: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for s in symbols:
        for n in s["pin_nets"]:
            if n:
                pins[(s["sheet"], n)].append(s)
    # A label on a wire only names the wire; the part is already wired.
    labelled = {(lab["sheet"], lab["net"]) for lab in labels if not lab.get("on_wire")}
    out = []
    for (sheet, net), on in sorted(pins.items(), key=lambda kv: (kv[0][0], natural_key(kv[0][1]))):
        if len(on) != 2 or is_rail(net) or (sheet, net) not in labelled:
            continue
        boxes = [s for s in on if is_box(s)]
        parts = [s for s in on if TWO_PIN.match(s["ref"] or "")]
        if len(boxes) == 1 and len(parts) == 1:
            out.append({"sheet": sheet, "net": net, "part": parts[0]["ref"], "box": boxes[0]["ref"]})
    return out


def natural_key(text: str) -> list[Any]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text)]


def rail_shape(wires: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Returns, per rail or ground net and sheet (``"net@sheet"``), how many
    wires it is drawn with, their corners and their length."""
    out: dict[str, dict[str, float]] = {}
    for w in wires:
        if not is_rail(w["net"]):
            continue
        k = f"{w['net']}@{w['sheet']}"
        r = out.setdefault(k, {"wires": 0, "corners": 0, "length": 0.0})
        pts = [tuple(p) for p in w["points"]]
        r["wires"] += 1
        r["corners"] += corners(pts)
        r["length"] += _length(pts)
    return out


def rails_worse(before: dict[str, dict[str, float]], after: dict[str, dict[str, float]], slack: float = 0.1) -> list[str]:
    """Returns the rails whose drawing got worse between two ``rail_shape``
    results: more wires, more corners, or more than ``slack`` (a share)
    longer."""
    worse = []
    for k, a in after.items():
        b = before.get(k, {"wires": 0, "corners": 0, "length": 0.0})
        if a["wires"] > b["wires"] or a["corners"] > b["corners"] or a["length"] > b["length"] * (1 + slack) + 1:
            worse.append(k)
    return sorted(worse)


def net_corners(wires: list[dict[str, Any]]) -> dict[str, int]:
    """Returns the wire corners of every net per sheet, as ``"net@sheet"``."""
    out: dict[str, int] = defaultdict(int)
    for w in wires:
        out[f"{w['net']}@{w['sheet']}"] += corners([tuple(p) for p in w["points"]])
    return dict(out)


def kinks_added(before: dict[str, int], after: dict[str, int]) -> list[dict[str, Any]]:
    """Returns the nets with more corners in ``after`` than in ``before``
    (two ``net_corners`` results), most added first."""
    out = [
        {"net": k, "corners": [before.get(k, 0), n]}
        for k, n in after.items()
        if k in before and n > before[k]
    ]
    return sorted(out, key=lambda e: (e["corners"][0] - e["corners"][1], e["net"]))


def mixed_long_runs(
    symbols: list[dict[str, Any]], wires: list[dict[str, Any]], labels: list[dict[str, Any]], reach: float = FAR_LABEL
) -> list[dict[str, Any]]:
    """Returns IC units whose signal nets to two-pin parts on the same sheet
    are drawn partly as label pairs and partly as wires longer than
    ``reach``. Nets that leave the sheet need labels and are left out. In
    one area, long runs are all labels or all wires."""
    sheets_of: dict[str, set[int]] = defaultdict(set)
    for s in symbols:
        for n in s["pin_nets"]:
            if n:
                sheets_of[n].add(s["sheet"])
    labelled = {(lab["sheet"], lab["net"]) for lab in labels}
    length: dict[tuple[int, str], float] = defaultdict(float)
    for w in wires:
        length[(w["sheet"], w["net"])] += _length(w["points"])
    on_sheet: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for s in symbols:
        for n in set(s["pin_nets"]):
            if n:
                on_sheet[(s["sheet"], n)].append(s)
    out = []
    for s in symbols:
        if not IC.match(s["ref"] or ""):
            continue
        drawn: dict[str, list[str]] = {"labels": [], "long_wires": []}
        for n in sorted(set(s["pin_nets"]) - {None}, key=natural_key):
            if is_rail(n) or len(sheets_of[n]) > 1:
                continue
            if not any(TWO_PIN.match(o["ref"] or "") for o in on_sheet[(s["sheet"], n)]):
                continue
            if (s["sheet"], n) in labelled:
                drawn["labels"].append(n)
            elif length[(s["sheet"], n)] > reach:
                drawn["long_wires"].append(n)
        if drawn["labels"] and drawn["long_wires"]:
            unit = s["ref"] if s["unit"] == 0 else f"{s['ref']}/{s['unit']}"
            out.append({"sheet": s["sheet"], "unit": unit, **drawn})
    return out


DECAP_REACH = 15  # grid units between a capacitor's rail pin and the one IC pin it decouples


def decap_far(symbols: list[dict[str, Any]], reach: float = DECAP_REACH) -> list[dict[str, Any]]:
    """Returns capacitors between a rail and ground whose rail reaches one
    IC pin on their sheet, and that sit more than ``reach`` grid units from
    it. Such a capacitor decouples that one pin and goes beside it."""
    ic_pins: dict[tuple[int, str], list[tuple[str, Point]]] = defaultdict(list)
    for s in symbols:
        if IC.match(s["ref"] or ""):
            for p, n in zip(s.get("pins", []), s["pin_nets"]):
                if n:
                    ic_pins[(s["sheet"], n)].append((s["ref"], tuple(p)))
    out = []
    for s in symbols:
        nets = s["pin_nets"]
        if not (s["ref"] or "").startswith("C") or len(nets) != 2 or len(s.get("pins", [])) != 2:
            continue
        rails = [(p, n) for p, n in zip(s["pins"], nets) if n and not is_ground(n)]
        if len(rails) != 1 or not any(is_ground(n) for n in nets):
            continue
        p, net = rails[0]
        served = ic_pins.get((s["sheet"], net), [])
        if len(served) != 1:
            continue
        ref, (qx, qy) = served[0]
        gap = abs(p[0] - qx) + abs(p[1] - qy)
        if gap > reach:
            out.append({"sheet": s["sheet"], "part": s["ref"], "net": net, "pin_of": ref, "gap": round(gap)})
    return out


def same_part_bends(wires: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns wires that join two pins of one part and bend: two units of
    a connector facing away from each other, or a loop around a symbol.
    Turn or mirror the units so the pins face each other and the wire runs
    straight, or label both pins."""
    out = []
    for w in wires:
        start, end = w.get("ends") or [None, None]
        if not start or not end:
            continue
        a, b = start.split(".", 1)[0], end.split(".", 1)[0]
        n = corners([tuple(p) for p in w["points"]])
        if a == b and a != "?" and n:
            out.append({"sheet": w["sheet"], "part": a, "net": w["net"], "corners": n})
    return out


def branches_one_side(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns connector pins whose signal net feeds two or more series
    parts (two-pin parts with no rail or ground pin) that all sit on one
    side of it. When one input splits into branches, the input goes in the
    middle and the branches run outward."""
    by_net: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for s in symbols:
        nets = s["pin_nets"]
        if TWO_PIN.match(s["ref"] or "") and s["body"] and len(nets) == 2 and all(nets) and not any(is_rail(n) for n in nets):
            for n in set(nets):
                by_net[(s["sheet"], n)].append(s)
    out = []
    for s in symbols:
        if not CONNECTOR.match(s["ref"] or ""):
            continue
        for p, n in zip(s.get("pins", []), s["pin_nets"]):
            series = by_net.get((s["sheet"], n), []) if n and not is_rail(n) else []
            if len(series) < 2:
                continue
            sides = {_sign(_centre(o)[0] - p[0]) for o in series}
            if len(sides) == 1:
                out.append({"sheet": s["sheet"], "connector": s["ref"], "net": n, "branches": sorted(o["ref"] for o in series)})
    return out


def layout_cost(state: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """Returns the weighted layout cost of a state from ``read``, with each
    term's measure and weighted share. ``found`` is its ``checks``."""
    mm = state["grid_mm"]
    frames = {sh["index"]: sh["frame"] for sh in state["sheets"]}
    content = wasted = 0.0
    for sh in state["sheets"]:
        tops = [g["box"] for g in state["groups"] if g["top"] and g["sheet"] == sh["index"]]
        fx0, fy0, fx1, fy1 = sh["frame"]
        page = (fx1 - fx0) * (fy1 - fy0) * mm * mm
        area = 0.0
        if tops:
            x0, y0 = min(b[0] for b in tops), min(b[1] for b in tops)
            x1, y1 = max(b[2] for b in tops), max(b[3] for b in tops)
            area = (x1 - x0) * (y1 - y0) * mm * mm
        content += area
        wasted += max(page - area, 0.0)
    measures = {
        "corners": sum(corners([tuple(p) for p in w["points"]]) for w in state["wires"]),
        "net_symbols": len(state["labels"]),
        "jagged_symbols": len(found["jagged_symbols"]),
        "crossings": len(tangled(found["crossings"])),
        "wire_length": round(sum(_length(w["points"]) for w in state["wires"]) * mm, 1),
        "sheet_count": len(state["sheets"]),
        "content_area": round(content),
        "out_of_bounds": sum(
            1 for s in state["symbols"] if s["body"] and outside(tuple(s["body"]), tuple(frames[s["sheet"]]))
        ),
        "wasted_page_area": round(wasted),
    }
    terms = {k: round(v * COST_WEIGHTS[k], 4) for k, v in measures.items()}
    return {"total": round(sum(terms.values()), 4), "terms": terms, "measures": measures}


def count_changes(old: dict[str, Any], new: dict[str, Any]) -> dict[str, dict[str, list[int]]]:
    """Compares two checks results' list lengths: ``worse`` holds each
    check whose count rose, ``better`` each one whose count fell, as
    ``[before, after]``."""
    out: dict[str, dict[str, list[int]]] = {"worse": {}, "better": {}}
    for k, v in new.items():
        if not isinstance(v, list) or not isinstance(old.get(k), list):
            continue
        a, b = len(old[k]), len(v)
        if b != a:
            out["worse" if b > a else "better"][k] = [a, b]
    return out


RAIL = re.compile(r"^(\+|V|VCC|VDD|VIN|VBAT|AVDD|DVDD|P\d|PP_|PPVAR_)", re.I)


def same_sheet_labels(labels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns signal nets drawn with labels on only one sheet: a net that
    is not ground and does not look like a rail (V3V3, VCC, +5V), whose
    labels are all on one sheet. A wire can draw these."""
    sheets: dict[str, set[int]] = defaultdict(set)
    count: Counter[str] = Counter()
    for lab in labels:
        if lab["kind"] == "label":
            sheets[lab["net"]].add(lab["sheet"])
            count[lab["net"]] += 1
    return [
        {"net": n, "sheet": next(iter(sh)), "labels": count[n]}
        for n, sh in sorted(sheets.items())
        if len(sh) == 1 and count[n] > 1 and not is_ground(n) and not RAIL.match(n)
    ]


SUPPORT = re.compile(r"^(R|C|L|FB|X|Y|Q|D)\d")


def support_map(symbols: list[dict[str, Any]], fanout: int = 4) -> dict[str, list[str]]:
    """Returns, for each support part, the IC units it connects to through a
    signal net: a net that is not ground and reaches at most ``fanout``
    pins. Units are named like ``schematic_align.py`` names them (``U2``,
    ``U2/1``). Parts tied to a unit only through a rail are left out."""
    pins: Counter[str] = Counter(n for s in symbols for n in s["pin_nets"] if n)
    units: dict[str, set[str]] = defaultdict(set)
    for s in symbols:
        ref = s["ref"] or ""
        if IC.match(ref):
            name = ref if s["unit"] == 0 else f"{ref}/{s['unit']}"
            for n in s["pin_nets"]:
                if n:
                    units[n].add(name)
    out = {}
    for s in symbols:
        ref = s["ref"] or ""
        if not SUPPORT.match(ref):
            continue
        found = {
            u
            for n in s["pin_nets"]
            if n and not is_ground(n) and pins[n] <= fanout
            for u in units.get(n, ())
        }
        if found:
            out[ref] = sorted(found | set(out.get(ref, [])))
    return out


def netlist_diff(
    old: dict[str, list[str]], new: dict[str, list[str]]
) -> list[dict[str, Any]]:
    """Returns the nets whose drawn pins differ, with what was added and lost."""
    out = []
    for net in sorted(set(old) | set(new)):
        a, b = set(old.get(net, [])), set(new.get(net, []))
        if a != b:
            out.append({"net": net, "added": sorted(b - a), "lost": sorted(a - b)})
    return out


def symbol_changes(
    old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> dict[str, Any]:
    """Compares two states' symbols by reference designator and unit.
    ``sheets`` holds every sheet a changed symbol was or is on."""

    def key(s: dict[str, Any]) -> str:
        return f"{s['ref'] or s['path']}#{s['unit']}"

    before = {key(s): s for s in old}
    changed = []
    sheets: set[int] = set()
    for s in new:
        o = before.get(key(s))
        if o is None:
            continue
        what = [
            word
            for word, field in (
                ("moved", "at"),
                ("turned", "rotation"),
                ("flipped", "mirrored"),
                ("sheet", "sheet"),
            )
            if o[field] != s[field]
        ]
        if what:
            changed.append({"symbol": key(s), "change": what})
            sheets |= {o["sheet"], s["sheet"]}
    return {"count": len(changed), "list": changed[:LIST_LIMIT], "sheets": sorted(sheets)}


# --- Reading the live schematic ---------------------------------------------


def _out_dir(design: str) -> Path:
    path = Path(".jitx") / "interactive-schematic" / design
    path.mkdir(parents=True, exist_ok=True)
    return path


def _design_name(d: Any) -> str:
    return str(d.name)


def _xy(p: Any) -> Point:
    return (float(p[0]), float(p[1]))


def _box(points: Iterable[Point]) -> Box | None:
    pts = list(points)
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))



def capture_schematic(d: Any) -> None:
    """Captures the design's schematic. With a py-jitx that can, the layout's
    copper is left out, which is much faster on a large routed board."""
    import inspect

    if "copper" in inspect.signature(d.capture).parameters:
        d.capture(copper=False)
    else:
        d.capture()


STROKE = 0.1  # grid units a drawn line reaches past its points


def text_box(transform: Any, text: str, size: float, anchor: str) -> Box | None:
    """Returns the page box a symbol text takes, placed by `transform`."""
    if not text:
        return None
    w, h = CHAR_W * size * len(text), size
    x0 = 0.0 if "W" in anchor else -w if "E" in anchor else -w / 2
    y0 = -h if "N" in anchor else 0.0 if "S" in anchor else -h / 2
    return _box(_xy(transform * (x, y)) for x in (x0, x0 + w) for y in (y0, y0 + h))


def _drawing(sym: Any, t: Any, comp: Any, unit: int) -> tuple[Box | None, list[dict[str, Any]]]:
    """Returns a symbol's drawn body box on the page, and its texts with
    ``>REF`` and ``>VALUE`` filled in as the drawing shows them."""
    from jitx.inspect import visit
    from jitx.shapes import Shape
    from jitx.shapes.primitive import Text
    from jitx.units import valuestring

    ref = comp.reference_designator if comp else None
    fill = {">REF": f"{ref}{'ABCDEFGH'[unit - 1] if unit else ''}" if ref else ""}
    fill[">VALUE"] = valuestring(comp.value) if comp is not None and comp.value is not None else ""
    bounds: list[Point] = []
    texts: list[dict[str, Any]] = []
    for trace, shape in visit(sym, Shape, transform=t):
        place = trace.transform
        if place is None:
            continue
        geo = shape.geometry
        if isinstance(geo, Text):
            raw = geo.string.strip()
            text = fill.get(raw.rstrip("?"), "" if raw.endswith("?") and raw.startswith(">") else raw)
            box = text_box(place * shape.transform, text, geo.size, geo.anchor.name)
            if box is not None:
                kind = {">REF": "ref", ">VALUE": "value"}.get(raw.rstrip("?"), "text")
                texts.append({"kind": kind, "text": text, "box": list(box)})
            continue
        try:
            x0, y0, x1, y1 = (place * shape).to_shapely().bounds
        except ValueError:
            continue
        bounds += [(x0, y0), (x1, y1)]
    box = _box(bounds)
    if box is None:
        return None, texts
    x0, y0, x1, y1 = box
    # Shape bounds include the stroke; a wire ending at a pin tip should not
    # count as running into the body.
    dx = STROKE if x1 - x0 > 4 * STROKE else 0
    dy = STROKE if y1 - y0 > 4 * STROKE else 0
    return (x0 + dx, y0 + dy, x1 - dx, y1 - dy), texts


def read(d: Any) -> dict[str, Any]:
    """Captures the schematic and returns it as plain data."""
    from jitx.component import Component
    from jitx.inspect import visit
    from jitx.schematic import NetLabel, NetSymbol, Schematic
    from jitx.symbol import Direction, Pin
    from jitx._translate.symbol import SymbolComponent, SymbolUnitIndex

    capture_schematic(d)
    schematic = Schematic.of(d)
    if schematic is None:
        raise RuntimeError("the runtime sent no schematic")
    paths = {id(c): str(t.path) for t, c in visit(d.root, Component)}
    def net_name(obj: Any) -> str | None:
        net = d.nets.find(obj)
        return net.name if net is not None else None

    sheets, groups, symbols, labels, wires = [], [], [], [], []
    drawn: dict[str, set[str]] = defaultdict(set)
    pin_names: dict[int, str] = {}
    pin_ends: list[tuple[str, int]] = []
    wire_ends: list[tuple[dict[str, Any], tuple[Any, Any]]] = []
    pin_count: dict[int, int] = {}
    label_pins: list[tuple[dict[str, Any], list[int]]] = []
    pieces: dict[str, list[bool]] = defaultdict(list)

    def walk(g: Any, parent: Any, path: tuple[str, ...], sheet: int, top: bool):
        page = parent * g.transform
        gx, gy = _xy(page.translation)
        name = ".".join(path) or "<root>"
        if path or top:
            groups.append(
                {
                    "path": name,
                    "sheet": sheet,
                    "top": top,
                    "box": [gx, gy, gx + g.width, gy + g.height],
                }
            )
        for sym in g.symbols:
            assigned = SymbolComponent.get(sym)
            comp = assigned.component if assigned else None
            unit = SymbolUnitIndex.get(sym)
            t = page * sym.transform
            body, pin_nets = [], []
            sym_pins = list(visit(sym, Pin, transform=t))
            for _, pin in sym_pins:
                pin_count[id(pin)] = len(sym_pins)
            pin_ends: list[Point] = []
            for trace, pin in sym_pins:
                body.append(_xy(trace.transform * pin.at))
                step = {Direction.Left: (-1, 0), Direction.Right: (1, 0), Direction.Up: (0, 1), Direction.Down: (0, -1)}[pin.direction]
                pin_ends.append(_xy(trace.transform * (pin.at[0] + step[0] * pin.length, pin.at[1] + step[1] * pin.length)))
                pin_nets.append(net_name(pin))
                ref = comp.reference_designator if comp else None
                pin_names[id(pin)] = f"{ref or paths.get(id(comp), '?')}.{pin_label(trace)}"
            drawn, texts = _drawing(sym, t, comp, unit.index if unit else 0)
            box = drawn or _box(body)
            if box is not None and drawn is None:
                x0, y0, x1, y1 = box
                # Without a drawing, two-pin symbols have their pins on one
                # line; give the body a width so a wire across it is caught.
                if x1 - x0 < 2:
                    x0, x1 = x0 - 1, x1 + 1
                if y1 - y0 < 2:
                    y0, y1 = y0 - 1, y1 + 1
                box = (x0, y0, x1, y1)
            scale = t.trs[2]
            symbols.append(
                {
                    "ref": comp.reference_designator if comp else None,
                    "path": paths.get(id(comp)) if comp else None,
                    "unit": unit.index if unit else 0,
                    "sheet": sheet,
                    "group": name,
                    "at": list(_xy(t.translation)),
                    "rotation": int(t.rotation) % 360,
                    "mirrored": bool(scale and scale[0] < 0),
                    "body": list(box) if box else None,
                    "pins": [list(p) for p in body],
                    "pin_ends": [list(p) for p in pin_ends],
                    "pin_nets": pin_nets,
                    "texts": texts,
                }
            )
        for cluster in g.clusters:
            net = net_name(cluster) or "?"
            ends: list[Any] = []
            pts_list = []
            for w in cluster.wires:
                pts = [_xy(page * p) for p in w.points]
                pts_list.append(pts)
                wires.append({"net": net, "sheet": sheet, "group": name, "points": pts})
                wire_ends.append((wires[-1], (w.start, w.end)))
                ends += [w.start, w.end]
                pin_ends.extend((net, id(e)) for e in (w.start, w.end) if isinstance(e, Pin))
            if cluster.label is not None:
                ends.append(cluster.label)
            seen: set[int] = set()
            has_label = False
            for e in ends:
                if isinstance(e, NetLabel | NetSymbol) and id(e) not in seen:
                    seen.add(id(e))
                    has_label = True
                    t = page * e.transform
                    labels.append(
                        {
                            "net": net,
                            "sheet": sheet,
                            "group": name,
                            "kind": "label" if isinstance(e, NetLabel) else "net_symbol",
                            "at": list(_xy(t.translation)),
                            "rotation": int(t.rotation) % 360,
                            "on_wire": e is cluster.label,
                        }
                    )
                    label_pins.append((
                        labels[-1],
                        [id(o) for w in cluster.wires for a, o in ((w.start, w.end), (w.end, w.start)) if a is e and isinstance(o, Pin)],
                    ))
            pieces[net].append(has_label)
        for child in g.groups:
            walk(child, page, path + child.name, sheet, False)

    for sheet in schematic.sheets:
        f = sheet.frame
        fx, fy = _xy(f.transform.translation)
        before = len(symbols)
        for child in f.groups:
            walk(child, f.transform, child.name, sheet.index, True)
        sheets.append(
            {
                "index": sheet.index,
                "title": sheet.title,
                "frame": [fx, fy, fx + f.width, fy + f.height],
                "symbols": len(symbols) - before,
            }
        )
    for net, pin in pin_ends:
        drawn[net].add(pin_names.get(pin, "?"))
    # Pins are named once every group is read: a wire can end on a pin of
    # a symbol in a group read after it.
    for w, ends in wire_ends:
        w["ends"] = [pin_names.get(id(e)) if isinstance(e, Pin) else None for e in ends]
    # A label wired straight to a pin of an IC or connector names that pin;
    # joining such labels draws wires between the IC's pins.
    for lab, pins in label_pins:
        lab["at_ic_pin"] = any(pin_count.get(p, 0) > 2 for p in pins)
    from jitx.schematic import GRID_SIZE

    return {
        "grid_mm": GRID_SIZE,
        "sheets": sheets,
        "groups": groups,
        "symbols": symbols,
        "labels": labels,
        "wires": wires,
        "netlist": {n: sorted(p) for n, p in sorted(drawn.items())},
        "pieces": {n: p for n, p in pieces.items()},
    }


def pin_label(trace: Any) -> str:
    """Names a pin by its path inside the symbol, like ``p[3]``."""
    return str(trace.path).rsplit(".", 1)[-1]


def is_rail(net: str | None) -> bool:
    return bool(net) and (is_ground(net) or bool(RAIL.match(net or "")))


def _on(p: Point, segs: list[Segment]) -> bool:
    return any(min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]) for a, b in segs)


def rail_crossings(wires: list[dict[str, Any]], symbols: list[dict[str, Any]], found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns, per sheet, each rail or ground net whose wires cross wires of
    other nets, with the crossing count and the two-pin parts on the
    connected wire pieces that cross, most crossings first."""
    out = []
    keys = sorted({(w["sheet"], w["net"]) for w in wires if is_rail(w["net"])})
    for sheet, net in keys:
        ws = [segments([tuple(p) for p in w["points"]]) for w in wires if w["sheet"] == sheet and w["net"] == net]
        # Join wires that touch: an end of one on any segment of the other.
        piece = list(range(len(ws)))

        def find(i: int) -> int:
            while piece[i] != i:
                i = piece[i]
            return i

        for i, si in enumerate(ws):
            for j, sj in enumerate(ws[:i]):
                if any(_on(e, sj) for seg in si for e in seg) or any(_on(e, si) for seg in sj for e in seg):
                    piece[find(i)] = find(j)
        xs = [tuple(x["at"]) for x in found if x["sheet"] == sheet and net in x["nets"]]
        if not xs:
            continue
        crossing_pieces = {find(i) for i, si in enumerate(ws) if any(_on(x, si) for x in xs)}
        segs = [seg for i, si in enumerate(ws) if find(i) in crossing_pieces for seg in si]
        parts = sorted(
            s["ref"]
            for s in symbols
            if s["sheet"] == sheet
            and s["ref"]
            and len(s["pins"]) <= 2
            and any(n == net and _on(tuple(pin), segs) for pin, n in zip(s["pins"], s["pin_nets"]))
        )
        out.append({"sheet": sheet, "net": net, "crossings": len(xs), "parts": parts})
    return sorted(out, key=lambda h: (-h["crossings"], h["sheet"], h["net"]))


def checks(state: dict[str, Any]) -> dict[str, Any]:
    """Runs every check on a state from ``read``."""
    by_net_sheet: dict[tuple[str, int], list[list[Point]]] = defaultdict(list)
    for w in state["wires"]:
        by_net_sheet[(w["net"], w["sheet"])].append([tuple(p) for p in w["points"]])
    four = [
        {"net": net, "sheet": sheet, "at": list(p)}
        for (net, sheet), ws in sorted(by_net_sheet.items())
        for p in four_way(ws)
    ]

    cross = crossings(state["wires"])
    mirrored = [
        s for s in state["symbols"]
        if s["mirrored"] and not is_box(s) and not PASSIVE.match(s["ref"] or "")
    ]
    through = []
    for s in state["symbols"]:
        if not s["body"]:
            continue
        for w in state["wires"]:
            if w["sheet"] != s["sheet"]:
                continue
            if any(over_part(seg, s) for seg in segments([tuple(p) for p in w["points"]])):
                through.append({"symbol": s["ref"], "unit": s["unit"], "net": w["net"], "sheet": s["sheet"]})
    frames = {sh["index"]: tuple(sh["frame"]) for sh in state["sheets"]}
    tops = [g for g in state["groups"] if g["top"]]
    group_overlaps = [
        {"sheet": a["sheet"], "groups": [a["path"], b["path"]]}
        for i, a in enumerate(tops)
        for b in tops[i + 1 :]
        if a["sheet"] == b["sheet"] and overlaps(tuple(a["box"]), tuple(b["box"]))
    ]
    def larger_than_sheet(g: dict[str, Any]) -> list[str]:
        fx0, fy0, fx1, fy1 = frames[g["sheet"]]
        return [
            s["ref"] or s["path"] or "?"
            for s in state["symbols"]
            if s["sheet"] == g["sheet"]
            and s["body"]
            and (s["group"] == g["path"] or s["group"].startswith(g["path"] + "."))
            and (s["body"][2] - s["body"][0] > fx1 - fx0 or s["body"][3] - s["body"][1] > fy1 - fy0)
        ]

    off_frame = [
        {
            "group": g["path"],
            "sheet": g["sheet"],
            "box": g["box"],
            "frame": list(frames[g["sheet"]]),
            "larger_than_sheet": larger_than_sheet(g),
        }
        for g in tops
        if outside(tuple(g["box"]), frames[g["sheet"]])
    ]
    unlabelled = [
        {"net": net, "pieces": len(p), "unlabelled": p.count(False)}
        for net, p in sorted(state["pieces"].items())
        if len(p) > 1 and not all(p)
    ]
    balance: dict[str, dict[str, int]] = defaultdict(lambda: {"wires": 0, "labels": 0, "net_symbols": 0})
    top_of = {g["path"]: g["path"] for g in tops}

    def top(group: str) -> str:
        for t in sorted(top_of, key=len, reverse=True):
            if group == t or group.startswith(t + "."):
                return t
        return group

    for w in state["wires"]:
        balance[top(w["group"])]["wires"] += 1
    for lab in state["labels"]:
        balance[top(lab["group"])]["labels" if lab["kind"] == "label" else "net_symbols"] += 1
    return {
        "four_way": four,
        "mirrored": [{"symbol": s["ref"], "unit": s["unit"], "sheet": s["sheet"]} for s in mirrored],
        "mirrored_transistors": [s["ref"] for s in mirrored if TRANSISTOR.match(s["ref"] or "")],
        "turned_net_symbols": [lab for lab in state["labels"] if lab["kind"] == "net_symbol" and lab["rotation"] != 0],
        "ground_not_below": ground_not_below(state["symbols"]),
        "support_map": support_map(state["symbols"]),
        "support_far": support_far(state["symbols"]),
        "crossings": cross,
        "tangled_crossings": tangled(cross),
        "rail_crossings": rail_crossings(state["wires"], state["symbols"], cross),
        "label_clash": label_clash(state["labels"], state["symbols"], state["wires"]),
        "crowded_labels": crowded_labels(state["labels"], state["symbols"], state["wires"]),
        "bent_label_wires": bent_label_wires(state["wires"], state["labels"]),
        "labels_near_wires": labels_near_wires(state["wires"], state["labels"]),
        "tiny_jogs": tiny_jogs(state["wires"]),
        "ground_runs": ground_runs(state["wires"]),
        "heavy_wires": heavy_wires(state["wires"]),
        "turned_boxes": turned_boxes(state["symbols"]),
        "text_clash": text_clash(state["symbols"], state["labels"], state["wires"], frames),
        "same_sheet_labels": same_sheet_labels(state["labels"]),
        "wires_through_symbols": through,
        "group_overlaps": group_overlaps,
        "tight_gaps": tight_gaps(state["groups"]),
        "sheet_balance": sheet_balance(state["groups"], state["sheets"]),
        "sparse_sheets": sparse_sheets(state["groups"], state["sheets"]),
        "near_labels": near_labels(state["labels"], state["groups"], state["sheets"]),
        "long_wires": long_wires(state["wires"], state["sheets"]),
        "jagged_symbols": jagged_symbols(state["symbols"]),
        "unaligned_rows": unaligned_rows(state["symbols"]),
        "sideways_pins": sideways_pins(state["symbols"], state["wires"]),
        "parallel_wires": parallel_wires(state["wires"]),
        "far_labels": far_labels(state["wires"], state["labels"]),
        "lying_dividers": lying_dividers(state["symbols"]),
        "labelled_partners": labelled_partners(state["symbols"], state["labels"]),
        "rail_shape": rail_shape(state["wires"]),
        "net_corners": net_corners(state["wires"]),
        "mixed_long_runs": mixed_long_runs(state["symbols"], state["wires"], state["labels"]),
        "decap_far": decap_far(state["symbols"]),
        "same_part_bends": same_part_bends(state["wires"]),
        "branches_one_side": branches_one_side(state["symbols"]),
        "off_frame": off_frame,
        "unlabelled_pieces": unlabelled,
        "support_off_sheet": support_off_sheet(state["symbols"]),
        "label_balance": dict(balance),
    }


# Checks whose rise means the step made the page worse, whatever the cost says.
WATCHED = ("near_labels", "label_clash", "text_clash", "wires_through_symbols", "group_overlaps")


def structural(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """True when a step changed groups, sheets, which sheet a group or
    symbol is on, or how nets are split into labelled pieces: edits ``undo``
    cannot take back."""
    def sheets_of(state: dict[str, Any]) -> set[tuple[Any, ...]]:
        groups = {(g["path"], g["sheet"]) for g in state.get("groups", [])}
        return groups | {(s["ref"] or s["path"], s["unit"], s["sheet"]) for s in state.get("symbols", [])}

    return (
        {g["path"] for g in old.get("groups", [])} != {g["path"] for g in new["groups"]}
        or len(old.get("sheets", [])) != len(new["sheets"])
        or sheets_of(old) != sheets_of(new)
        or {n: len(p) for n, p in old.get("pieces", {}).items()} != {n: len(p) for n, p in new["pieces"].items()}
    )


def next_step(
    cost_before: float | None,
    cost: float,
    delta: dict[str, Any] | None,
    netlist_changed: list[Any],
    regrouped: bool = False,
) -> str:
    """Says whether to keep or undo the step this report follows: ``stop``
    when the drawn netlist changed, ``undo`` when the cost or a watched
    check rose, ``keep`` otherwise. After a step ``undo`` cannot take back
    (``regrouped``), a rise in cost alone is kept, and a rise in a watched
    check says ``fix``: repair it by hand, then ``keep``."""
    if netlist_changed:
        return "stop: netlist_changed; undo the step that did it"
    cost_rose = cost_before is not None and cost > cost_before
    watched = []
    for k in WATCHED:
        if delta and k in delta["worse"]:
            a, b = delta["worse"][k]
            watched.append(f"{k} rose {a} -> {b}")
    if regrouped:
        if watched:
            return "fix: " + "; ".join(watched) + "; undo() cannot take back this regrouping, so repair it in the next step"
        return f"keep: regrouped; cost {cost_before} -> {cost}" if cost_rose else "keep"
    why = ([f"cost rose {cost_before} -> {cost}"] if cost_rose else []) + watched
    return "undo: " + "; ".join(why) if why else "keep"


def unanswered(log: Path) -> str | None:
    """Returns the last run's ``next`` when it is ``undo`` or ``stop`` and no
    answer (``undo`` or ``keep``) follows it in the step log, else None."""
    if not log.exists():
        return None
    verdict = None
    for line in log.read_text().splitlines():
        entry = json.loads(line)
        if "answer" in entry:
            verdict = None
        elif "next" in entry:
            # A "fix" is repaired in the next step, so it does not block edits.
            verdict = None if entry["next"].startswith(("keep", "fix")) else entry["next"]
    return verdict


def answer(log: Path, how: str, reason: str = "") -> None:
    """Records in the step log that the last step was undone (``how="undo"``)
    or kept (``how="keep"``, with the reason). A ``stop`` can only be undone."""
    open_verdict = unanswered(log)
    if how == "keep" and open_verdict and open_verdict.startswith("stop"):
        raise ValueError(f"the last report said {open_verdict!r}: undo the step, it cannot be kept")
    if how == "keep" and not reason:
        raise ValueError("keep needs the reason the step stays")
    with log.open("a") as f:
        f.write(json.dumps({"answer": how, "reason": reason, "to": open_verdict}) + "\n")


def require_answered(design: str) -> None:
    """Raises when the last report said ``undo`` or ``stop`` and the step was
    neither undone nor kept with a reason."""
    verdict = unanswered(_out_dir(design) / "steps.jsonl")
    if verdict:
        raise RuntimeError(
            f"the last report said {verdict!r}. Call undo(d), or keep(d, 'why it stays'), before the next step"
        )


def _trim(items: list[Any]) -> list[Any]:
    return items[:LIST_LIMIT]


def main(d: Any) -> dict[str, Any]:
    out = _out_dir(_design_name(d))
    state = read(d)
    found = checks(state)
    previous = out / "state.json"
    changed = None
    regrouped = False
    if previous.exists():
        old = json.loads(previous.read_text())
        changed = symbol_changes(old.get("symbols", []), state["symbols"])
        regrouped = structural(old, state)
        previous.replace(out / "state-prev.json")
    prev_checks = out / "checks.json"
    delta = None
    kinks: list[dict[str, Any]] = []
    if prev_checks.exists():
        old_checks = json.loads(prev_checks.read_text())
        delta = count_changes(old_checks, found)
        kinks = kinks_added(old_checks.get("net_corners", {}), found["net_corners"])
        prev_checks.replace(out / "checks-prev.json")
    baseline_file = out / "netlist-baseline.json"
    if not baseline_file.exists():
        baseline_file.write_text(json.dumps(state["netlist"], indent=1))
    baseline = json.loads(baseline_file.read_text())
    found["netlist_changed"] = netlist_diff(baseline, state["netlist"])
    cost = layout_cost(state, found)
    prev_cost = out / "cost.json"
    cost_before = json.loads(prev_cost.read_text())["total"] if prev_cost.exists() else None
    prev_cost.write_text(json.dumps(cost, indent=1))
    previous.write_text(json.dumps(state, indent=1))
    (out / "checks.json").write_text(json.dumps(found, indent=1))
    verdict = next_step(cost_before, cost["total"], delta, found["netlist_changed"], regrouped)
    changed_sheets = list(changed["sheets"]) if changed else []
    log = out / "steps.jsonl"
    left = unanswered(log)
    with log.open("a") as f:
        f.write(json.dumps({
            "unanswered": left,
            "cost_before": cost_before,
            "cost": cost["total"],
            "worse": (delta or {}).get("worse", {}),
            "better": (delta or {}).get("better", {}),
            "sheets": changed_sheets,
            "kinks_added": [k["net"] for k in kinks],
            "next": verdict,
        }) + "\n")
    return {
        "files": [str(previous), str(out / "checks.json")],
        "sheets": [
            {"index": s["index"], "title": s["title"], "symbols": s["symbols"]}
            for s in state["sheets"]
        ],
        "counts": {k: len(v) for k, v in found.items() if isinstance(v, list)},
        "four_way": _trim(found["four_way"]),
        "mirrored_transistors": found["mirrored_transistors"],
        "netlist_changed": _trim(found["netlist_changed"]),
        "changed": changed,
        # The nets in most crossings, per sheet: where moving a part or a
        # label pays most.
        "crossing_nets": [
            {"sheet": sh, "net": n, "crossings": c}
            for (sh, n), c in Counter(
                (x["sheet"], n) for x in tangled(found["crossings"]) for n in x["nets"]
            ).most_common(8)
        ],
        "changed_sheets": changed_sheets,
        "since_last": delta,
        "cost": cost,
        "cost_before": cost_before,
        "rail_crossings": _trim(found["rail_crossings"]),
        # Nets that gained corners since the run before: a move reroutes
        # every net it touches, not only the rails.
        "kinks_added": _trim(kinks),
        # Each sheet with crossings, and the call that tries flips on it.
        "untangle_sheets": [
            {"sheet": sh, "crossings": n, "do": f"untangle(d, sheet={sh})"}
            for sh, n in sorted(Counter(x["sheet"] for x in tangled(found["crossings"])).items())
        ],
        "next": verdict,
        "step_log": str(log),
    }


def baseline(d: Any) -> dict[str, Any]:
    out = _out_dir(_design_name(d))
    state = read(d)
    (out / "netlist-baseline.json").write_text(json.dumps(state["netlist"], indent=1))
    return {"nets": len(state["netlist"]), "file": str(out / "netlist-baseline.json")}
