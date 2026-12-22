"""Measure clearance on the routed copper of a design held by `jitx design session`.

``rd.issues()`` reports no clearance, and the router can lay a trace closer
to other copper than the clearance in force. This script measures it:

    jitx design exec <module.path.DesignClass> <this file>

From a session script of your own, ``measure(rd, nets)`` returns the same
result and writes nothing; the module needs only ``jitx`` and ``shapely``.

As a script it reads the ``clearance`` entry of
``.jitx/interactive-layout/checks-config.json`` (optional) in the directory
the session was started in, writes ``clearance.json`` beside it and returns
a short summary. Millimetres, board-absolute:

    {"clearance": {"nets": ["DATA*", "CLK"]}}

``nets`` names the nets whose routes are checked: exactly, or by a prefix
ending in ``*``. Without it every route is checked. A name that matches no
route is listed in ``unrouted`` with the nets it names when it matches the
net of a pad or via, and in ``unmatched`` when it matches no net. Each checked route is measured against
the other nets' copper on its layer: other routes' traces, vias, pads,
control-point copper, copper shapes and pour fills (``OverlappableCopper``
is left out: the router ignores it). A route whose traces carry no net
takes the net at its ends when they carry one, or both legs' nets when it
is a coupled pair route (two traces, two nets at its ends); any other is
listed in ``unread``. A via,
pad, copper shape or route with no net counts as another net, except a via
a route ends on, which takes the route's net. The objects a route ends on
are never measured against it.
The two legs of a differential pair, as the design's ``ConstrainDiffPair``
and diff-pair topology nets give them, are not measured against each other:
their spacing is the routing structure's, and the issues report's coupling
reports it. ``pair_legs_not_measured`` lists the leg pairs skipped.

The clearance is the design's, not a number read from the source: for each
route and each piece of other copper within the search distance, the script
asks the runtime for the clearance in force between the two objects
(``rd.layout.constraints`` with a ``ConstraintQuery``), the value its rules,
routing structures and fab rules resolve to. The search distance is the
largest clearance the design declares plus ``SEARCH_MARGIN_MM``, or
``search_mm`` from the config when that is larger. The declared clearances
are its clearance rules, the fab rules' ``min_copper_copper_space``, the
layer and neck-down clearances of the structures the substrate defines and
its rules and signal constraints apply, and code routes' ``trace_space``.
A ``space=`` given on a request cannot be read back from the session: set
``search_mm`` to at least that. ``widest_clearance_mm`` is the largest clearance the runtime
returned; when it reaches the search distance, wider copper may have been
missed, ``search_too_small`` is true and ``met`` is false: raise
``search_mm`` and run again.

Distances are exact on the runtime's geometry: a trace is its centreline of
segments and arcs less half its width, a via a circle. A via's or pad's
copper on a layer is its pad on its first and last layers and on any layer
where copper of its net joins it; elsewhere it is the definition's ``nfp``
pad when it has one (a via's no smaller than its hole). A round pad is a
circle; control-point traces are centrelines like routes. Other pads,
control-point copper, copper shapes and pours are polygons with curves cut
to within ``POLYGON_TOLERANCE_MM``, measured against the trace's centreline
with its arcs cut to within ``ARC_TOLERANCE_MM``.

``findings`` lists each pair of objects closer than the clearance by at
least ``ROUNDING_MM``, the closest spot of each pair once, worst first: the
route, its net, the other object, its kind and net, the layer, the gap, the
clearance, how far short in micrometres, whether an arc is involved, the
spot, and ``source``: where the clearance comes from. ``design_rule`` names
the clearance rule whose value it is (its name, priority and the source
line that declared it). ``routing_structure`` names the structures a design
rule applies to either object whose clearance on that layer is the one in
force, with the clearance rules that apply listed beside them, so a finding
can say whether the gap breaks a rule too or only the structure. The
runtime reports the rules it applies and not the signal constraints, so a
structure applied through a signal constraint (``ConstrainDiffPair``'s
``structure()``, a ``jitx.si`` ``RoutingStructureConstraint``) reads
``unattributed``, as does a fab rule. ``router_rounding``
lists the pairs short by less than ``ROUNDING_MM`` in the same form; they do
not make ``met`` false. A gap short by ``RESOLUTION_MM`` or less is at the
clearance and is not listed.

``unmeasured`` lists pairs the runtime resolved no clearance for, or whose
objects it cannot be asked about, and ``unread`` routes whose copper or net
the script cannot read. ``met`` is true only when at least one route was
checked and ``findings``, ``unmeasured``, ``unread``, ``unrouted`` and
``unmatched`` are empty and ``search_too_small`` is false.

On a multi-stackup design, the layers of pads and vias are resolved at
their locations; a pad or via whose layers do not resolve stops the script
with an error naming it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jitx.circuit import Route
from jitx.component import Component
from jitx.constraints import (
    BinaryDesignConstraint,
    Clearance,
    RoutingStructureConstraint,
    UnaryDesignConstraint,
)
from jitx.controlpoint import ControlPoint
from jitx.copper import Copper, Pour
from jitx.feature import OverlappableCopper
from jitx.fileinfo import FileInfo
from jitx.inspect import Trace, extract, visit
from jitx.landpattern import Pad, PadShape
from jitx.multistackup import MultiStackup
from jitx.net import DiffPair, TopologyNet
from jitx.run import ConstraintQuery
from jitx.run.layout import RequestRejected
from jitx.shapes import Shape
from jitx.shapes.primitive import Arc, ArcPolyline, Circle, PolygonSet, Polyline
from jitx.shapes.shapely import ShapelyGeometry
from jitx.si import (
    ConstrainDiffPair,
    DifferentialRoutingStructure,
    DifferentialRoutingStructureConstraint,
    RoutingStructure,
)
from jitx.si import RoutingStructureConstraint as SignalStructureConstraint
from jitx.via import Via, ViaDiameter
from shapely.geometry import LineString
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points
from shapely.strtree import STRtree

OUT_DIR = Path(".jitx") / "interactive-layout"
CONFIG = "checks-config.json"
OUTPUT = "clearance.json"
# Added to the largest declared clearance for the search distance: the
# runtime can resolve a clearance above every one the design declares.
SEARCH_MARGIN_MM = 0.1
# A gap short of the clearance by no more than this is at the clearance:
# the router lays traces exactly at it, and floating point reads those a
# fraction of a nanometre either way.
RESOLUTION_MM = 1e-6
# A gap short by less than this is listed under router_rounding, not
# findings.
ROUNDING_MM = 1e-3
# Largest distance between an arc and the chords that stand for it against
# a polygon.
ARC_TOLERANCE_MM = 1e-6
# Largest distance between a polygon's curved edge (a rounded pad corner, a
# pour's arc) and the chords that stand for it.
POLYGON_TOLERANCE_MM = 1e-5
# Queries per constraints request.
QUERY_BATCH = 500
# Requests refused one query at a time before giving up on the rest.
MAX_REFUSALS = 200
LIST_LIMIT = 20
# Attributes through which a route attaches to a control point: RoutePoint.pad,
# PairInsertion.coupled and .uncoupled, PairPoint.front and .back. Coupled
# endpoints carry .p and .n as well.
_CONTROL_ENDS = ("pad", "coupled", "uncoupled", "front", "back")

XY = tuple[float, float]


@dataclass(frozen=True)
class _Seg:
    a: XY
    b: XY


@dataclass(frozen=True)
class _Arc:
    """Centre, radius, start angle and a positive sweep, in radians."""

    c: XY
    r: float
    a0: float
    sweep: float

    def at(self, angle: float) -> XY:
        return (
            self.c[0] + self.r * math.cos(angle),
            self.c[1] + self.r * math.sin(angle),
        )

    def ends(self) -> tuple[XY, XY]:
        return self.at(self.a0), self.at(self.a0 + self.sweep)

    def holds(self, angle: float) -> bool:
        return (angle - self.a0) % (2 * math.pi) <= self.sweep + 1e-12


_Prim = _Seg | _Arc


@dataclass
class _Item:
    """One object's copper on one layer: centreline pieces with a half
    width, a circle (``centre`` and ``radius``), or a polygon."""

    obj: Any
    key: str
    kind: str
    net: int | None
    net_name: str | None
    layer: int
    prims: list[_Prim] = field(default_factory=list)
    half_width: float = 0.0
    centre: XY | None = None
    radius: float = 0.0
    polygon: BaseGeometry | None = None
    route_id: int | None = None
    ends: frozenset[int] = frozenset()
    """For a route: the objects it ends on, by identity."""
    legs: frozenset[int] = frozenset()
    """For a route whose traces have no net: the nets at its ends."""

    def nets(self) -> frozenset[int]:
        """The net this copper is on, or the nets at a net-less route's
        ends."""
        return frozenset((self.net,)) if self.net is not None else self.legs

    def footprint(self) -> BaseGeometry:
        if self.polygon is not None:
            return self.polygon
        if self.centre is not None:
            return ShapelyPoint(self.centre).buffer(max(self.radius, 1e-9))
        return _line(self.prims).buffer(self.half_width)


def _d(p: XY, q: XY) -> float:
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _angle(c: XY, p: XY) -> float:
    return math.atan2(p[1] - c[1], p[0] - c[0])


def _pt_seg(p: XY, s: _Seg) -> tuple[float, XY]:
    (ax, ay), (bx, by) = s.a, s.b
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / n))
    q = (ax + t * dx, ay + t * dy)
    return _d(p, q), q


def _pt_arc(p: XY, a: _Arc) -> tuple[float, XY]:
    if _d(p, a.c) > 0 and a.holds(_angle(a.c, p)):
        q = a.at(_angle(a.c, p))
        return _d(p, q), q
    return min(((_d(p, e), e) for e in a.ends()), key=lambda f: f[0])


def _cross(o: XY, a: XY, b: XY) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _seg_seg(s: _Seg, t: _Seg) -> tuple[float, XY]:
    d1, d2 = _cross(t.a, t.b, s.a), _cross(t.a, t.b, s.b)
    d3, d4 = _cross(s.a, s.b, t.a), _cross(s.a, s.b, t.b)
    if d1 * d2 < 0 and d3 * d4 < 0:
        k = d1 / (d1 - d2)
        return 0.0, (s.a[0] + k * (s.b[0] - s.a[0]), s.a[1] + k * (s.b[1] - s.a[1]))
    best = [
        (*_pt_seg(s.a, t), s.a),
        (*_pt_seg(s.b, t), s.b),
        (*_pt_seg(t.a, s), t.a),
        (*_pt_seg(t.b, s), t.b),
    ]
    d, q, p = min(best, key=lambda f: f[0])
    return d, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)


def _seg_arc(s: _Seg, a: _Arc) -> tuple[float, XY]:
    """Exact: an intersection, an end of either against the other, or the
    foot of the arc's centre on the segment against the arc."""
    (ax, ay), (bx, by) = s.a, s.b
    dx, dy = bx - ax, by - ay
    fx, fy = ax - a.c[0], ay - a.c[1]
    qa, qb, qc = (
        dx * dx + dy * dy,
        2 * (fx * dx + fy * dy),
        fx * fx + fy * fy - a.r * a.r,
    )
    if qa > 0:
        disc = qb * qb - 4 * qa * qc
        if disc >= 0:
            for t in (
                (-qb - math.sqrt(disc)) / (2 * qa),
                (-qb + math.sqrt(disc)) / (2 * qa),
            ):
                if 0 <= t <= 1:
                    p = (ax + t * dx, ay + t * dy)
                    if a.holds(_angle(a.c, p)):
                        return 0.0, p
    cands: list[tuple[float, XY, XY]] = []
    for p in (s.a, s.b):
        d, q = _pt_arc(p, a)
        cands.append((d, p, q))
    for p in a.ends():
        d, q = _pt_seg(p, s)
        cands.append((d, p, q))
    _, foot = _pt_seg(a.c, s)
    if _d(foot, a.c) > 0 and a.holds(_angle(a.c, foot)):
        q = a.at(_angle(a.c, foot))
        cands.append((_d(foot, q), foot, q))
    d, p, q = min(cands, key=lambda f: f[0])
    return d, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)


def _arc_arc(a: _Arc, b: _Arc) -> tuple[float, XY]:
    """Exact: an intersection, an end of either against the other, or the
    points of both on the line through the two centres."""
    dc = _d(a.c, b.c)
    if 0 < dc <= a.r + b.r and dc >= abs(a.r - b.r):
        k = (a.r * a.r - b.r * b.r + dc * dc) / (2 * dc)
        h = math.sqrt(max(0.0, a.r * a.r - k * k))
        ux, uy = (b.c[0] - a.c[0]) / dc, (b.c[1] - a.c[1]) / dc
        mx, my = a.c[0] + k * ux, a.c[1] + k * uy
        for p in ((mx - h * uy, my + h * ux), (mx + h * uy, my - h * ux)):
            if a.holds(_angle(a.c, p)) and b.holds(_angle(b.c, p)):
                return 0.0, p
    cands: list[tuple[float, XY, XY]] = []
    for p in a.ends():
        d, q = _pt_arc(p, b)
        cands.append((d, p, q))
    for p in b.ends():
        d, q = _pt_arc(p, a)
        cands.append((d, p, q))
    if dc > 0:
        th = _angle(a.c, b.c)
        for ta in (th, th + math.pi):
            for tb in (th, th + math.pi):
                if a.holds(ta) and b.holds(tb):
                    p, q = a.at(ta), b.at(tb)
                    cands.append((_d(p, q), p, q))
    d, p, q = min(cands, key=lambda f: f[0])
    return d, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)


def _prim_prim(p: _Prim, q: _Prim) -> tuple[float, XY]:
    if isinstance(p, _Seg):
        return _seg_seg(p, q) if isinstance(q, _Seg) else _seg_arc(p, q)
    return _seg_arc(q, p) if isinstance(q, _Seg) else _arc_arc(p, q)


def _prim_pt(p: _Prim, c: XY) -> tuple[float, XY]:
    return _pt_seg(c, p) if isinstance(p, _Seg) else _pt_arc(c, p)


def _points(p: _Prim) -> list[XY]:
    if isinstance(p, _Seg):
        return [p.a, p.b]
    step = (
        2 * math.acos(max(-1.0, 1 - ARC_TOLERANCE_MM / p.r))
        if p.r > ARC_TOLERANCE_MM
        else p.sweep
    )
    n = max(1, math.ceil(p.sweep / step))
    return [p.at(p.a0 + p.sweep * i / n) for i in range(n + 1)]


def _line(prims: list[_Prim]) -> BaseGeometry:
    pts: list[XY] = []
    for p in prims:
        pts += _points(p)
    return LineString(pts) if len(pts) > 1 else ShapelyPoint(pts[0])


def _gap(a: _Item, b: _Item) -> tuple[float, XY, bool]:
    """Edge-to-edge gap between a trace item ``a`` and any item ``b``, the
    spot, and whether an arc is involved."""
    best: tuple[float, XY, bool] = (math.inf, (0.0, 0.0), False)
    for p in a.prims:
        if b.prims:
            for q in b.prims:
                d, at = _prim_prim(p, q)
                g = d - a.half_width - b.half_width
                if g < best[0]:
                    best = (g, at, isinstance(p, _Arc) or isinstance(q, _Arc))
        elif b.centre is not None:
            d, at = _prim_pt(p, b.centre)
            g = d - a.half_width - b.radius
            if g < best[0]:
                best = (g, at, isinstance(p, _Arc))
        elif b.polygon is not None:
            line = _line([p])
            g = line.distance(b.polygon) - a.half_width
            if g < best[0]:
                on_line, on_poly = nearest_points(line, b.polygon)
                mid = ((on_line.x + on_poly.x) / 2, (on_line.y + on_poly.y) / 2)
                best = (g, mid, isinstance(p, _Arc))
    return best


def _prims(placed: Any) -> list[_Prim]:
    """Board-absolute centreline pieces of a placed polyline shape."""
    t = placed.transform
    o, ex, ey = t * (0.0, 0.0), t * (1.0, 0.0), t * (0.0, 1.0)
    mirrored = (ex[0] - o[0]) * (ey[1] - o[1]) - (ex[1] - o[1]) * (ey[0] - o[0]) < 0
    out: list[_Prim] = []
    prev: XY | None = None
    for e in placed.geometry.elements:
        if isinstance(e, Arc):
            s0, s1 = math.radians(e.start), math.radians(e.start + e.arc)
            cx, cy = e.center
            c = t * (cx, cy)
            p0 = t * (cx + e.radius * math.cos(s0), cy + e.radius * math.sin(s0))
            p1 = t * (cx + e.radius * math.cos(s1), cy + e.radius * math.sin(s1))
            c, p0, p1 = (
                (float(c[0]), float(c[1])),
                (float(p0[0]), float(p0[1])),
                (float(p1[0]), float(p1[1])),
            )
            ccw = (e.arc > 0) != mirrored
            sweep = abs(math.radians(e.arc))
            start = _angle(c, p0) if ccw else _angle(c, p1)
            if prev is not None and _d(prev, p0) > 0:
                out.append(_Seg(prev, p0))
            out.append(_Arc(c, _d(c, p0), start, sweep))
            prev = p1
        else:
            q = t * (float(e[0]), float(e[1]))
            p = (float(q[0]), float(q[1]))
            if prev is not None:
                out.append(_Seg(prev, p))
            prev = p
    if not out and prev is not None:
        out.append(_Seg(prev, prev))
    return out


class _Keys:
    """Dotted keys for tree objects, with the common component prefix cut
    from paths that start with it (the keys layout_report.py writes)."""

    def __init__(self, rd: Any) -> None:
        paths = [[str(p) for p in t.path] for t, _ in rd.query(Component)]
        self.prefix: list[str] = []
        if paths:
            shortest = min(len(p) for p in paths)
            while (
                len(self.prefix) < shortest - 1
                and len({p[len(self.prefix)] for p in paths}) == 1
            ):
                self.prefix.append(paths[0][len(self.prefix)])

    def __call__(self, trace: Trace) -> str:
        path = [str(p) for p in trace.path]
        cut = len(self.prefix)
        return ".".join(path[cut:] if path[:cut] == self.prefix else path)


def _filled(shape: object) -> bool:
    """Whether a pour's fill has come back with copper. Before it comes back
    the pour holds its requested outline, which is not copper; a fill with no
    copper comes back ``Empty``."""
    geom = shape.geometry if isinstance(shape, Shape) else shape
    return isinstance(geom, PolygonSet) and bool(geom.polygons)


def _outline(placed: Any) -> BaseGeometry:
    """A placed shape as a board-absolute polygon, curves cut to within
    ``POLYGON_TOLERANCE_MM``."""
    return ShapelyGeometry.from_shape(placed, tolerance=POLYGON_TOLERANCE_MM).g


def _set_copper(item: _Item, placed: Any) -> bool:
    """Give ``item`` the copper of a placed shape: centreline pieces for a
    trace, a circle for a disk, else a polygon. False for a polygon."""
    geom = placed.geometry
    if isinstance(geom, ArcPolyline | Polyline):
        item.prims = _prims(placed)
        item.half_width = geom.width / 2
        return True
    if isinstance(geom, Circle):
        c = placed.transform * (0.0, 0.0)
        item.centre = (float(c[0]), float(c[1]))
        item.radius = geom.radius
        return True
    item.polygon = _outline(placed)
    return False


def _named(name: str | None, patterns: list[str]) -> bool:
    """Whether a net name, or one of a pair route's ``|``-joined leg names,
    matches a pattern."""
    if name is None:
        return False
    return any(
        n.startswith(p[:-1]) if p.endswith("*") else n == p
        for n in name.split("|")
        for p in patterns
    )


def _hits(it: _Item, area: BaseGeometry) -> bool:
    """Whether the copper of ``it`` reaches ``area``: a polygon or circle
    that meets it, or a trace with an end on it."""
    if it.polygon is not None:
        return bool(it.polygon.intersects(area))
    if it.centre is not None:
        return area.distance(ShapelyPoint(it.centre)) <= it.radius
    return any(
        area.distance(ShapelyPoint(e)) <= it.half_width
        for p in it.prims
        for e in (p.ends() if isinstance(p, _Arc) else (p.a, p.b))
    )


class _Board:
    def __init__(self, rd: Any) -> None:
        self.rd = rd
        # Copper the design yields before rd.nets is first read has no net.
        self.nets = rd.nets
        stackup = rd.root.substrate.stackup
        self.multi = isinstance(stackup, MultiStackup)
        self.key = _Keys(rd)
        self.count = len(stackup.conductors)
        self.items: list[_Item] = []
        self.control_of: dict[int, int] = {}
        self.controls: dict[int, Any] = {}
        self.end_net: dict[int, tuple[int, str | None]] = {}
        """A via with no net that a route ends on, by identity: the route's
        net."""
        for _, cp in rd.query(ControlPoint):
            self.controls[id(cp)] = cp
            for name in _CONTROL_ENDS:
                end = getattr(cp, name, None)
                if end is None:
                    continue
                self.control_of[id(end)] = id(cp)
                for half in ("p", "n"):
                    sub = getattr(end, half, None)
                    if sub is not None:
                        self.control_of[id(sub)] = id(cp)
        self.legs = self._pair_legs()
        self._routes()
        self._controls()
        self._pours()
        self._copper()
        joined: dict[tuple[int, int], list[_Item]] = {}
        for it in self.items:
            if it.net is not None:
                joined.setdefault((it.net, it.layer), []).append(it)
        self._pads(joined)
        self._vias(joined)

    def net(self, *objs: Any) -> tuple[int | None, str | None]:
        for o in objs:
            if o is None:
                continue
            n = self.nets.find(o)
            if n is not None:
                return id(n), n.name
        return None, None

    def _pair_legs(self) -> set[frozenset[int]]:
        """The leg nets of each differential pair the design's topology
        declares: both ends of each ``ConstrainDiffPair`` path, and each
        ``DiffPair`` in a topology net."""
        pairs: list[Any] = []
        for _, constraint in self.rd.query(ConstrainDiffPair):
            for path in constraint.topologies:
                pairs += [path.begin, path.end]
        for _, topology in self.rd.query(TopologyNet):
            pairs += [e for e in topology if isinstance(e, DiffPair)]
        legs: set[frozenset[int]] = set()
        for dp in pairs:
            p, _ = self.net(dp.p)
            n, _ = self.net(dp.n)
            if p is not None and n is not None and p != n:
                legs.add(frozenset((p, n)))
        return legs

    def _routes(self) -> None:
        for trace, route in self.rd.query(Route):
            if trace.transform is None:
                continue
            key = self.key(trace)
            layer = self.rd.layers.apply(trace.transform, route.layer)
            terminals = [e for e in (route.source, route.destination) if e is not None]
            ends = frozenset(
                [id(e) for e in terminals]
                + [
                    self.control_of[id(e)]
                    for e in terminals
                    if id(e) in self.control_of
                ]
            )
            around = self._around(terminals)
            for rt in route.traces or []:
                net, name = self.net(rt, *terminals)
                legs: frozenset[int] = frozenset()
                if net is None and len(around) == 1:
                    net, name = next(iter(around.items()))
                elif net is None and len(route.traces or []) == 2 and len(around) == 2:
                    legs = frozenset(around)
                    name = "|".join(sorted(str(n) for n in around.values()))
                if net is not None:
                    for e in terminals:
                        if isinstance(e, Via) and self.net(e)[0] is None:
                            self.end_net.setdefault(id(e), (net, name))
                for s in rt.shapes:
                    item = _Item(
                        route,
                        key,
                        "route",
                        net,
                        name,
                        layer,
                        route_id=id(route),
                        ends=ends,
                        legs=legs,
                    )
                    _set_copper(item, trace.transform * s)
                    self.items.append(item)

    def _around(self, terminals: list[Any]) -> dict[int, str | None]:
        """The nets at a route's ends, for a route whose traces have none:
        each end's, its legs' at a coupled end, and those of the traces of
        the control point it ends at."""
        found: dict[int, str | None] = {}
        for e in terminals:
            cp = self.controls.get(self.control_of.get(id(e), -1))
            objs = [e, getattr(e, "p", None), getattr(e, "n", None)]
            objs += list(cp.traces or []) if cp is not None else []
            for o in objs:
                net, name = self.net(o)
                if net is not None:
                    found[net] = name
        return found

    def _controls(self) -> None:
        for trace, cp in self.rd.query(ControlPoint):
            if trace.transform is None or cp.transform is None:
                continue
            xf = trace.transform * cp.transform
            layer = self.rd.layers.apply(xf, cp.layer)
            for t in cp.traces or []:
                net, name = self.net(t, cp)
                for s in t.shapes:
                    item = _Item(cp, self.key(trace), "control_point", net, name, layer)
                    _set_copper(item, xf * s)
                    self.items.append(item)

    def _pours(self) -> None:
        for trace, pour in self.rd.query(Pour):
            if trace.transform is None or not _filled(pour.shape):
                continue
            net, name = self.net(pour)
            layer = self.rd.layers.apply(trace.transform, pour.layer)
            fill = _outline(trace.transform * pour.shape)
            if not fill.is_empty:
                self.items.append(
                    _Item(pour, self.key(trace), "pour", net, name, layer, polygon=fill)
                )

    def _copper(self) -> None:
        """Copper shapes of the design. Asked for beside the types the
        runtime turns into copper, each comes back as its own type, so this
        leaves out pads, vias, routes, control points and pours (read above
        and below) and ``OverlappableCopper``, which the router ignores."""
        kinds = Copper | Pad | Via | Route | ControlPoint | OverlappableCopper
        for trace, cu in self.rd.query(kinds):
            if (
                not isinstance(cu, Copper)
                or isinstance(cu, Pour)
                or trace.transform is None
            ):
                continue
            net, name = self.net(cu)
            layer = self.rd.layers.apply(trace.transform, cu.layer)
            item = _Item(cu, self.key(trace), "copper", net, name, layer)
            _set_copper(item, trace.transform * cu.shape)
            self.items.append(item)

    @staticmethod
    def _joined(
        joined: dict[tuple[int, int], list[_Item]],
        net: int | None,
        layer: int,
        area: BaseGeometry,
    ) -> bool:
        """Whether copper of ``net`` on ``layer`` reaches ``area``, which
        keeps a via's or pad's full pad there."""
        if net is None:
            return False
        return any(_hits(it, area) for it in joined.get((net, layer), []))

    def _stack(
        self, stack: Callable[[], Iterable[tuple[int, Any]]], kind: str, key: str
    ) -> list[tuple[int, Any]]:
        """A pad's or via's layers, read at its location on a multi-stackup
        design; an error naming it when they do not resolve there."""
        try:
            return list(stack())
        except Exception as e:
            raise RuntimeError(
                f"layout_clearance.py: the layers of {kind} {key} do not resolve "
                f"on this multi-stackup design: {e}"
            ) from e

    def _pads(self, joined: dict[tuple[int, int], list[_Item]]) -> None:
        for trace, pad in self.rd.query(Pad):
            if trace.transform is None:
                continue
            xf = trace.transform * pad.transform if pad.transform else trace.transform
            key = self.key(trace)
            net, name = self.net(pad)
            if self.multi:
                stack = self._stack(
                    lambda: PadShape.stack(pad, location=xf), "pad", key
                )
            else:
                stack = [
                    (self.rd.layers.apply(xf, layer), shape)
                    for layer, shape in PadShape.stack(pad, self.count)
                ]
            outer = (
                {min(la for la, _ in stack), max(la for la, _ in stack)}
                if stack
                else set()
            )
            for layer, shape in stack:
                geo = shape.shape if isinstance(shape, PadShape) else shape
                if (
                    isinstance(shape, PadShape)
                    and shape.nfp is not None
                    and layer not in outer
                    and not self._joined(joined, net, layer, _outline(xf * geo))
                ):
                    geo = shape.nfp
                item = _Item(pad, key, "pad", net, name, layer)
                _set_copper(item, xf * geo)
                self.items.append(item)

    def _vias(self, joined: dict[tuple[int, int], list[_Item]]) -> None:
        for trace, via in self.rd.query(Via):
            if trace.transform is None or via.transform is None:
                continue
            xf = trace.transform * via.transform
            pos = xf.translation
            c = (float(pos[0]), float(pos[1]))
            key = self.key(trace)
            net, name = self.net(via)
            if net is None:
                net, name = self.end_net.get(id(via), (None, None))
            hole = float(via.hole_diameter)
            if self.multi:
                stack = self._stack(
                    lambda: ViaDiameter.stack(via, location=xf), "via", key
                )
            else:
                stack = list(ViaDiameter.stack(via, self.count))
            ends = {stack[0][0], stack[-1][0]} if stack else set()
            for layer, d in stack:
                pad = d.pad if isinstance(d, ViaDiameter) else float(d)
                radius = pad / 2
                if (
                    isinstance(d, ViaDiameter)
                    and d.nfp is not None
                    and layer not in ends
                    and not self._joined(
                        joined, net, layer, ShapelyPoint(c).buffer(radius)
                    )
                ):
                    radius = max(d.nfp, hole) / 2
                self.items.append(
                    _Item(via, key, "via", net, name, layer, centre=c, radius=radius)
                )


def _ask(rd: Any, queries: list[Any]) -> tuple[list[Any], dict[int, str]]:
    """The runtime's ``ResolvedConstraints`` for each query, None where it
    refused or the query could not be sent, with the reason by query
    index."""
    out: list[Any] = [None] * len(queries)
    refused: dict[int, str] = {}
    todo = list(range(len(queries)))
    while todo:
        chunk = todo[:QUERY_BATCH]
        try:
            answers = rd.layout.constraints(*(queries[i] for i in chunk))
        except RequestRejected as e:
            bad = (
                chunk[e.operation]
                if isinstance(e.operation, int) and 0 <= e.operation < len(chunk)
                else chunk[0]
            )
            refused[bad] = e.message
            todo.remove(bad)
            if len(refused) >= MAX_REFUSALS:
                for i in todo:
                    refused[i] = "not asked: too many refusals"
                break
            continue
        except (ValueError, TypeError) as e:
            # Raised while the request is built, before it is sent: an
            # object the runtime has no ID for, or one a query cannot take.
            # Ask one at a time to find which.
            if len(chunk) == 1:
                refused[chunk[0]] = f"not asked: {e}"
                todo = todo[1:]
                continue
            for i in chunk:
                one, why = _ask(rd, [queries[i]])
                out[i] = one[0]
                if 0 in why:
                    refused[i] = why[0]
            todo = todo[len(chunk) :]
            continue
        for i, ans in zip(chunk, answers, strict=True):
            out[i] = ans
        todo = todo[len(chunk) :]
    return out, refused


def _rule(rule: Any) -> dict[str, Any]:
    info = FileInfo.get(rule)
    return {
        "rule": rule.name or repr(rule),
        "priority": rule.priority,
        "defined_at": str(info) if info is not None else None,
    }


def _layer_index(rd: Any, ref: Any) -> int | None:
    """A structure layer key (an index or a conductor) as a board index."""
    try:
        return (
            rd.layers.normalize(ref) if isinstance(ref, int) else rd.layers.resolve(ref)
        )
    except (TypeError, ValueError):
        return None


def _design_structures(rd: Any) -> list[Any]:
    """The routing structures the design defines or applies: the
    substrate's, those its rules apply, and those its signal constraints
    apply."""
    found: list[Any] = []
    sub = rd.root.substrate
    for kind in (RoutingStructure, DifferentialRoutingStructure):
        found += list(extract(sub, kind))
    for _, rule in visit(rd.root, UnaryDesignConstraint, transform=None):
        if rule.routing_structure_constraint is not None:
            found.append(rule.routing_structure_constraint.routing_structure)
    for kind in (SignalStructureConstraint, DifferentialRoutingStructureConstraint):
        for _, sc in visit(rd.root, kind, transform=None):
            found.append(sc.structure)
    found += [
        u for rs in found if (u := getattr(rs, "uncoupled_region", None)) is not None
    ]
    return found


def _declared(rd: Any) -> float:
    """The largest clearance the design declares (module docstring)."""
    values = [0.0]
    for _, rule in visit(rd.root, BinaryDesignConstraint, transform=None):
        if rule.clearance_constraint is not None:
            values.append(float(rule.clearance_constraint.clearance))
    sub = rd.root.substrate
    space = getattr(getattr(sub, "constraints", None), "min_copper_copper_space", None)
    if space is not None:
        values.append(float(space))
    for rs in _design_structures(rd):
        for la in rs.layers.values():
            for value in (
                getattr(la, "clearance", None),
                getattr(getattr(la, "neck_down", None), "clearance", None),
            ):
                if value is not None:
                    values.append(float(value))
    for _, route in rd.query(Route):
        space = getattr(route.config, "trace_space", None)
        if space is not None:
            values.append(float(space))
    return max(values)


def _structures(rd: Any, listed: list[tuple[_Item, _Item, float]]) -> list[list[str]]:
    """For each (route, other, clearance): the routing structures the
    runtime applies to either object whose clearance on the route's layer
    is that clearance."""
    index: dict[tuple[int, int], int] = {}
    queries: list[Any] = []
    for a, b, _ in listed:
        for obj in (a.obj, b.obj):
            k = (id(obj), a.layer)
            if k not in index:
                index[k] = len(queries)
                queries.append(
                    ConstraintQuery(obj, a.layer, effects=[RoutingStructureConstraint])
                )
    answers, _ = _ask(rd, queries)
    out: list[list[str]] = []
    for a, b, cl in listed:
        names: list[str] = []
        for obj in (a.obj, b.obj):
            ans = answers[index[(id(obj), a.layer)]]
            for applied in ans.applied if ans is not None else []:
                rs = getattr(applied.effect, "routing_structure", None)
                if applied.kind != "routing_structure" or rs is None:
                    continue
                for ref, la in rs.layers.items():
                    value = getattr(la, "clearance", None)
                    if (
                        value is not None
                        and abs(float(value) - cl) <= RESOLUTION_MM
                        and _layer_index(rd, ref) == a.layer
                        and (rs.name or repr(rs)) not in names
                    ):
                        names.append(rs.name or repr(rs))
        out.append(names)
    return out


def _source(ans: Any, structures: list[str]) -> dict[str, Any]:
    """Where the clearance in force comes from (module docstring)."""
    cl = float(ans.clearance)
    rules = [
        (applied, float(applied.effect.clearance))
        for applied in ans.applied
        if applied.kind == "clearance"
        and getattr(applied.effect, "clearance", None) is not None
    ]
    for applied, value in rules:
        if abs(value - cl) <= RESOLUTION_MM:
            return {"class": "design_rule", **_rule(applied.rule)}
    beside = [{**_rule(applied.rule), "clearance_mm": v} for applied, v in rules]
    if structures:
        return {"class": "routing_structure", "structures": structures, "rules": beside}
    return {"class": "unattributed", "rules": beside}


def measure(
    rd: Any, nets: list[str] | None = None, search_mm: float | None = None
) -> dict[str, Any]:
    """Measure clearance on the routed copper of the design ``rd`` holds.

    Args:
        rd: The design session's handle, as ``main(rd)`` receives it.
        nets: Names of the nets whose routes are checked, exactly or by a
            prefix ending in ``*``. None or empty checks every route.
        search_mm: A search distance to use when it is larger than the one
            the design's clearances give.

    Returns the full result ``clearance.json`` holds (module docstring);
    writes nothing.
    """
    patterns: list[str] = list(nets or [])
    board = _Board(rd)
    declared = _declared(rd)
    search = max(declared + SEARCH_MARGIN_MM, float(search_mm or 0.0))
    routes = [
        i
        for i, it in enumerate(board.items)
        if it.kind == "route" and (not patterns or _named(it.net_name, patterns))
    ]
    # Nets on pads and vias: a pattern that matches one of them but no
    # route names an unrouted net.
    pad_nets = sorted(
        {it.net_name for it in board.items if it.kind in ("pad", "via")} - {None},
        key=str,
    )
    unrouted: list[dict[str, Any]] = []
    unmatched: list[str] = []
    for p in patterns:
        if any(it.kind == "route" and _named(it.net_name, [p]) for it in board.items):
            continue
        named = [n for n in pad_nets if _named(n, [p])]
        if named:
            unrouted.append({"pattern": p, "nets": named})
        else:
            unmatched.append(p)
    unread: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i, it in enumerate(board.items):
        if it.kind != "route" or id(it.obj) in seen:
            continue
        if not it.nets():
            reason = "its net does not resolve, from its traces or its ends"
        elif i in routes and not it.prims:
            reason = "its copper is a polygon, not a trace"
        else:
            continue
        seen.add(id(it.obj))
        unread.append({"route": it.key, "net": it.net_name, "reason": reason})
    subjects = [i for i in routes if board.items[i].prims]
    layers = sorted({board.items[i].layer for i in subjects})
    per_layer: dict[int, list[int]] = {}
    for i, it in enumerate(board.items):
        if it.layer in layers:
            per_layer.setdefault(it.layer, []).append(i)
    trees = {
        la: STRtree([board.items[i].footprint() for i in idx])
        for la, idx in per_layer.items()
    }
    subject_set = set(subjects)
    pair_legs: set[tuple[str, str]] = set()
    # The closest spot of each pair of objects: (route, other) by identity.
    closest: dict[tuple[int, int, int], tuple[float, XY, bool, int, int]] = {}
    for si in subjects:
        a = board.items[si]
        idx = per_layer[a.layer]
        for k in trees[a.layer].query(
            a.footprint(), predicate="dwithin", distance=search
        ):
            j = idx[int(k)]
            b = board.items[j]
            a_nets, b_nets = a.nets(), b.nets()
            if (
                j == si
                or a_nets & b_nets
                or (b.route_id is not None and b.route_id == a.route_id)
                or id(b.obj) in a.ends
            ):
                continue
            if any(frozenset((x, y)) in board.legs for x in a_nets for y in b_nets):
                x, y = sorted((a.net_name or "", b.net_name or ""))
                pair_legs.add((x, y))
                continue
            if j in subject_set and id(b.obj) < id(a.obj):
                continue  # measured once, from the other route
            g, at, arc = _gap(a, b)
            pair = (id(a.obj), id(b.obj), a.layer)
            if g < search and (pair not in closest or g < closest[pair][0]):
                closest[pair] = (g, at, arc, si, j)
    keys = list(closest)
    pairs = [(board.items[closest[k][3]], board.items[closest[k][4]]) for k in keys]
    answers, refused = _ask(
        rd,
        [
            ConstraintQuery(a.obj, a.layer, other=b.obj, effects=[Clearance])
            for a, b in pairs
        ],
    )
    unmeasured: list[dict[str, Any]] = []
    listed: list[tuple[_Item, _Item, float]] = []
    entries: list[tuple[float, Any, dict[str, Any]]] = []
    widest = 0.0
    for n, (k, (a, b), ans) in enumerate(zip(keys, pairs, answers, strict=True)):
        if ans is None or ans.clearance is None:
            unmeasured.append(
                {
                    "route": a.key,
                    "other": b.key,
                    "kind": b.kind,
                    "layer": a.layer,
                    "reason": refused.get(n, "the runtime resolved no clearance"),
                }
            )
            continue
        cl = float(ans.clearance)
        widest = max(widest, cl)
        g, at, arc, _, _ = closest[k]
        if cl - g <= RESOLUTION_MM:
            continue
        listed.append((a, b, cl))
        entries.append(
            (
                cl - g,
                ans,
                {
                    "route": a.key,
                    "net": a.net_name,
                    "other": b.key,
                    "other_kind": b.kind,
                    "other_net": b.net_name,
                    "layer": a.layer,
                    "gap_mm": round(g, 6),
                    "clearance_mm": round(cl, 6),
                    "short_um": round((cl - g) * 1000, 3),
                    "arc": arc,
                    "at": [round(at[0], 4), round(at[1], 4)],
                },
            )
        )
    findings: list[dict[str, Any]] = []
    rounding: list[dict[str, Any]] = []
    for (short, ans, entry), names in zip(
        entries, _structures(rd, listed), strict=True
    ):
        entry["source"] = _source(ans, names)
        (rounding if short < ROUNDING_MM else findings).append(entry)
    findings.sort(key=lambda f: -f["short_um"])
    rounding.sort(key=lambda f: -f["short_um"])
    too_small = widest >= search
    return {
        "nets": patterns or "all routes",
        "unmatched": unmatched,
        "unrouted": unrouted,
        "layers": layers,
        "routes_checked": len({id(board.items[i].obj) for i in subjects}),
        "pairs_measured": len(pairs),
        "largest_declared_clearance_mm": round(declared, 6),
        "search_mm": round(search, 6),
        "widest_clearance_mm": round(widest, 6),
        "search_too_small": too_small,
        "findings": findings,
        "router_rounding": rounding,
        "unmeasured": unmeasured,
        "unread": unread,
        "pair_legs_not_measured": [list(p) for p in sorted(pair_legs)],
        "met": bool(subjects)
        and not findings
        and not unmeasured
        and not unread
        and not unmatched
        and not unrouted
        and not too_small,
    }


def _run(rd: Any, config: dict[str, Any]) -> dict[str, Any]:
    """Measure with a checks config's ``clearance`` entry, write
    ``clearance.json`` and return a short summary."""
    spec = config.get("clearance") or {}
    search = spec.get("search_mm")
    result = measure(
        rd, list(spec.get("nets") or []), float(search) if search else None
    )
    out = Path.cwd() / OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    (out / OUTPUT).write_text(json.dumps(result, indent=1))
    findings: list[dict[str, Any]] = result["findings"]
    by_kind: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for f in findings:
        by_kind[f["other_kind"]] = by_kind.get(f["other_kind"], 0) + 1
        by_source[f["source"]["class"]] = by_source.get(f["source"]["class"], 0) + 1
    return {
        "written": str(out / OUTPUT),
        "met": result["met"],
        "findings": len(findings),
        "by_other_kind": by_kind,
        "by_source": by_source,
        "router_rounding": len(result["router_rounding"]),
        "unmeasured": len(result["unmeasured"]),
        "unread": len(result["unread"]),
        "unmatched": result["unmatched"],
        "unrouted": result["unrouted"],
        "pair_legs_not_measured": len(result["pair_legs_not_measured"]),
        "routes_checked": result["routes_checked"],
        "pairs_measured": result["pairs_measured"],
        "search_mm": result["search_mm"],
        "widest_clearance_mm": result["widest_clearance_mm"],
        "search_too_small": result["search_too_small"],
        "worst": [
            {
                k: f[k]
                for k in (
                    "net",
                    "other",
                    "other_net",
                    "gap_mm",
                    "clearance_mm",
                    "short_um",
                    "at",
                    "source",
                )
            }
            for f in findings[:LIST_LIMIT]
        ],
        "lists_truncated_at": LIST_LIMIT,
    }


def main(rd: Any) -> dict[str, Any]:
    """Measure clearance with checks-config.json's ``clearance`` entry."""
    path = Path.cwd() / OUT_DIR / CONFIG
    config = json.loads(path.read_text()) if path.exists() else {}
    return _run(rd, config)
