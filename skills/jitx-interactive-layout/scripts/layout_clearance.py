"""Measure clearance on the routed copper of a design held by `jitx design session`.

``rd.issues()`` reports no clearance, and the router can lay a trace closer
to other copper than the clearance in force. This script measures it:

    jitx design exec <module.path.DesignClass> <this file>

From a session script of your own, ``measure(rd, nets, search_mm)`` returns
the same result and writes nothing; the module needs only ``jitx`` and
``shapely``.

As a script it reads the ``clearance`` entry of ``.jitx/interactive-layout/checks-config.json``
(optional) in the directory the session was started in, writes
``clearance.json`` beside it and returns a short summary. Millimetres,
board-absolute:

    {"clearance": {"nets": ["DATA*", "CLK"], "search_mm": 1.0}}

``nets`` names the nets whose routes are checked: exactly, or by a prefix
ending in ``*``. Without it every route is checked. Each checked route is
measured against the other nets' copper on its layer: other routes' traces,
vias, pads, control-point copper and pour fills. A via, pad or route with no
net counts as another net. The two legs of a differential pair are not
measured against each other anywhere: a pair route carries both, and where
a single-ended piece of one leg (an escape) runs beside the other, the
legs sit at the pair's gap, not at a clearance between the two nets.
``pair_legs_not_measured`` lists the leg pairs skipped; the issues report's
coupling and the routing structure govern their spacing.

The clearance is the design's, not a number read from the source: for each
route and each piece of other copper within ``search_mm``, the script asks
the runtime for the clearance in force between the two objects
(``rd.layout.constraints`` with a ``ConstraintQuery``), the value its rules,
routing structures and fab rules resolve to. ``widest_clearance_mm`` is the
largest it returned; when that reaches ``search_mm``, a wider rule may apply
to copper the search did not reach, and the summary says so: raise
``search_mm`` and run again.

Distances are exact on the runtime's geometry: a trace is its centreline of
segments and arcs less half its width, a via a circle. A via's copper on a
layer is its pad on its start and stop layers and on any layer where a trace
of its net ends on it or a pour of its net covers it; elsewhere it is the
definition's ``nfp`` diameter when it has one (no smaller than the hole,
which is all a removed pad leaves). A round pad is a circle; control-point
traces are centrelines like routes. Other pads, control-point copper and
pours are polygons with curves cut to within ``POLYGON_TOLERANCE_MM``,
measured against the trace's centreline with its arcs cut to within
``ARC_TOLERANCE_MM``.

``findings`` lists each pair of objects closer than the clearance, the
closest spot of each pair once, worst first: the route, its net, the other
object, its kind and net, the layer, the gap, the clearance, how far short in
micrometres, whether an arc is involved, the spot, and ``source``: where the
clearance comes from. ``design_rule`` names the clearance rule whose value it
is (its name, priority and the source line that declared it).
``routing_structure`` means it is larger than every clearance rule between
the two objects and equals the layer clearance of the substrate structures
named: a structure set on either net, by a structure rule or by an SI
constraint, holds other copper to its own clearance, and the runtime takes
the larger. The rules that apply are listed beside it, so a finding can say
whether the gap breaks the rule too or only the structure. ``unattributed``
is anything else, such as a fab rule. A gap counts when it
is short by more than ``RESOLUTION_MM``: the router lays traces exactly at
the clearance, and floating point reads such a gap a fraction of a nanometre
either side of it. ``unmeasured`` lists pairs the runtime would not resolve
a clearance for. ``met`` is true when ``findings`` and ``unmeasured`` are
empty.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jitx.circuit import Route
from jitx.component import Component
from jitx.constraints import Clearance
from jitx.controlpoint import ControlPoint
from jitx.copper import Pour
from jitx.feature import Cutout
from jitx.fileinfo import FileInfo
from jitx.inspect import Trace, extract
from jitx.landpattern import Pad, PadShape
from jitx.layerindex import Side
from jitx.run import ConstraintQuery
from jitx.run.layout import RequestRejected
from jitx.shapes import Shape
from jitx.shapes.primitive import Arc, ArcPolyline, Circle, PolygonSet, Polyline
from jitx.shapes.shapely import ShapelyGeometry
from jitx.si import DifferentialRoutingStructure, RoutingStructure
from jitx.via import Via, ViaDiameter
from shapely.geometry import LineString
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

OUT_DIR = Path(".jitx") / "interactive-layout"
CONFIG = "checks-config.json"
OUTPUT = "clearance.json"
SEARCH_MM = 1.0
# A gap short of the clearance by no more than this is at the clearance:
# the router lays traces exactly at it, and floating point reads those a
# fraction of a nanometre either way.
RESOLUTION_MM = 1e-6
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
    """For a route: the control points it ends at, by identity."""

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
                c = line.interpolate(line.project(b.polygon.centroid))
                best = (g, (c.x, c.y), isinstance(p, _Arc))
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
    if name is None:
        return False
    return any(
        name.startswith(p[:-1]) if p.endswith("*") else name == p for p in patterns
    )


class _Board:
    def __init__(self, rd: Any) -> None:
        self.rd = rd
        self.key = _Keys(rd)
        self.count = len(rd.root.substrate.stackup.conductors)
        self.items: list[_Item] = []
        self.unread: list[dict[str, Any]] = []
        self.control_of: dict[int, int] = {}
        self.route_nets: dict[int, set[int]] = {}
        """The nets of each route that carries more than one: a pair's legs."""
        for _, cp in rd.query(ControlPoint):
            for name in _CONTROL_ENDS:
                end = getattr(cp, name, None)
                if end is None:
                    continue
                self.control_of[id(end)] = id(cp)
                for half in ("p", "n"):
                    sub = getattr(end, half, None)
                    if sub is not None:
                        self.control_of[id(sub)] = id(cp)
        self._routes()
        self._pads()
        self._controls()
        self._pours()
        self._vias()

    def net(self, *objs: Any) -> tuple[int | None, str | None]:
        for o in objs:
            if o is None:
                continue
            n = self.rd.nets.find(o)
            if n is not None:
                return id(n), n.name
        return None, None

    def _routes(self) -> None:
        for trace, route in self.rd.query(Route):
            if trace.transform is None:
                continue
            key = self.key(trace)
            layer = self.rd.layers.normalize(route.layer)
            ends = frozenset(
                self.control_of[id(e)]
                for e in (route.source, route.destination)
                if id(e) in self.control_of
            )
            for rt in route.traces or []:
                net, name = self.net(rt, route.source, route.destination)
                for s in rt.shapes:
                    placed = trace.transform * s
                    item = _Item(
                        route,
                        key,
                        "route",
                        net,
                        name,
                        layer,
                        route_id=id(route),
                        ends=ends,
                    )
                    if route.traces and len(route.traces) > 1 and net is not None:
                        self.route_nets.setdefault(id(route), set()).add(net)
                    if not _set_copper(item, placed):
                        self.unread.append(
                            {
                                "route": key,
                                "net": name,
                                "reason": "copper is a polygon: measured as one",
                            }
                        )
                    self.items.append(item)

    def _pads(self) -> None:
        for trace, pad in self.rd.query(Pad):
            if trace.transform is None:
                continue
            xf = trace.transform * pad.transform if pad.transform else trace.transform
            base = pad.shape.shape if isinstance(pad.shape, PadShape) else pad.shape
            net, name = self.net(pad)
            if list(extract(pad, Cutout)):
                layers = range(self.count)
            else:
                layers = (
                    [self.count - 1]
                    if getattr(xf, "side", Side.Top) == Side.Bottom
                    else [0]
                )
            for layer in layers:
                item = _Item(pad, self.key(trace), "pad", net, name, layer)
                _set_copper(item, xf * base)
                self.items.append(item)

    def _controls(self) -> None:
        for trace, cp in self.rd.query(ControlPoint):
            if trace.transform is None or cp.transform is None:
                continue
            xf = trace.transform * cp.transform
            layer = self.rd.layers.normalize(cp.layer)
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
            layer = self.rd.layers.normalize(pour.layer)
            fill = _outline(trace.transform * pour.shape)
            if not fill.is_empty:
                self.items.append(
                    _Item(pour, self.key(trace), "pour", net, name, layer, polygon=fill)
                )

    @staticmethod
    def _joined(
        joined: dict[tuple[int, int], list[_Item]],
        net: int | None,
        layer: int,
        c: XY,
        reach: float,
    ) -> bool:
        """Whether a route or pour of ``net`` meets the via at ``c`` on
        ``layer``, which keeps its pad there."""
        if net is None:
            return False
        return any(_touches(it, c, reach) for it in joined.get((net, layer), []))

    def _vias(self) -> None:
        joined: dict[tuple[int, int], list[_Item]] = {}
        for it in self.items:
            if it.net is not None and it.kind in ("route", "pour"):
                joined.setdefault((it.net, it.layer), []).append(it)
        for trace, via in self.rd.query(Via):
            if trace.transform is None or via.transform is None:
                continue
            pos = (trace.transform * via.transform).translation
            c = (float(pos[0]), float(pos[1]))
            net, name = self.net(via)
            hole = float(via.hole_diameter)
            stack = list(ViaDiameter.stack(via, self.count))
            ends = {stack[0][0], stack[-1][0]} if stack else set()
            for layer, d in stack:
                pad = d.pad if isinstance(d, ViaDiameter) else float(d)
                radius = pad / 2
                if (
                    isinstance(d, ViaDiameter)
                    and d.nfp is not None
                    and layer not in ends
                ) and not self._joined(joined, net, layer, c, pad / 2):
                    radius = max(d.nfp, hole) / 2
                self.items.append(
                    _Item(
                        via,
                        self.key(trace),
                        "via",
                        net,
                        name,
                        layer,
                        centre=c,
                        radius=radius,
                    )
                )


def _touches(it: _Item, c: XY, reach: float) -> bool:
    """Whether a trace of ``it`` ends within ``reach`` of ``c``, or its
    polygon comes that close."""
    if it.polygon is not None:
        return it.polygon.distance(ShapelyPoint(c)) <= reach
    return any(
        _d(c, e) <= reach
        for p in it.prims
        for e in (p.ends() if isinstance(p, _Arc) else (p.a, p.b))
    )


def _resolve(
    rd: Any, pairs: list[tuple[_Item, _Item]]
) -> tuple[list[Any], list[dict[str, Any]]]:
    """The runtime's ``ResolvedConstraints`` for each pair: the clearance in
    force and the rules applied. None where the runtime refused."""
    out: list[Any] = [None] * len(pairs)
    refused: list[dict[str, Any]] = []
    todo = list(range(len(pairs)))
    refusals = 0
    while todo:
        chunk = todo[:QUERY_BATCH]
        queries = [
            ConstraintQuery(
                pairs[i][0].obj,
                pairs[i][0].layer,
                other=pairs[i][1].obj,
                effects=[Clearance],
            )
            for i in chunk
        ]
        try:
            answers = rd.layout.constraints(*queries)
        except RequestRejected as e:
            refusals += 1
            bad = (
                chunk[e.operation]
                if isinstance(e.operation, int) and 0 <= e.operation < len(chunk)
                else chunk[0]
            )
            a, b = pairs[bad]
            refused.append(
                {
                    "route": a.key,
                    "other": b.key,
                    "kind": b.kind,
                    "layer": a.layer,
                    "reason": e.message,
                }
            )
            todo.remove(bad)
            if refusals >= MAX_REFUSALS:
                for i in todo:
                    a, b = pairs[i]
                    refused.append(
                        {
                            "route": a.key,
                            "other": b.key,
                            "kind": b.kind,
                            "layer": a.layer,
                            "reason": "not asked: too many refusals",
                        }
                    )
                break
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


def _structure_clearances(rd: Any) -> dict[tuple[int, float], list[str]]:
    """The substrate's routing structures by (layer, clearance): what a
    structure set on a net (by a structure rule or an SI constraint) holds
    other copper to on that layer."""
    out: dict[tuple[int, float], list[str]] = {}
    sub = getattr(rd.root, "substrate", None)
    if sub is None:
        return out
    for kind in (RoutingStructure, DifferentialRoutingStructure):
        for rs in extract(sub, kind):
            for ref, la in rs.layers.items():
                value = getattr(la, "clearance", None)
                if value is None:
                    continue
                try:
                    layer = rd.layers.normalize(ref)
                except (TypeError, ValueError, KeyError):
                    continue
                out.setdefault((layer, round(value, 6)), []).append(rs.name)
    return out


def _source(
    a: _Item, ans: Any, structures: dict[tuple[int, float], list[str]]
) -> dict[str, Any]:
    """Where the clearance in force comes from. ``design_rule``: a clearance
    rule whose value it is (name, priority, declaring line).
    ``routing_structure``: larger than every rule that applies, and the
    layer clearance of the substrate structures named (a structure on
    either net, set by a structure rule or an SI constraint); the rules that
    apply are listed beside it. ``unattributed``: neither, such as a fab
    rule."""
    cl = ans.clearance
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
    names = structures.get((a.layer, round(cl, 6)))
    if names:
        return {"class": "routing_structure", "structures": names, "rules": beside}
    return {"class": "unattributed", "rules": beside}


def measure(
    rd: Any, nets: list[str] | None = None, search_mm: float = SEARCH_MM
) -> dict[str, Any]:
    """Measure clearance on the routed copper of the design ``rd`` holds.

    Args:
        rd: The design session's handle, as ``main(rd)`` receives it.
        nets: Names of the nets whose routes are checked, exactly or by a
            prefix ending in ``*``. None or empty checks every route.
        search_mm: How far from each route to look for other copper.

    Returns the full result ``clearance.json`` holds (module docstring);
    writes nothing.
    """
    patterns: list[str] = list(nets or [])
    search = float(search_mm)
    board = _Board(rd)
    subjects = [
        i
        for i, it in enumerate(board.items)
        if it.kind == "route"
        and it.prims
        and (not patterns or _named(it.net_name, patterns))
    ]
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
    legs = {
        frozenset((x, y))
        for nets in board.route_nets.values()
        for x in nets
        for y in nets
        if x != y
    }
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
            if (
                j == si
                or (a.net is not None and a.net == b.net)
                or (b.route_id is not None and b.route_id == a.route_id)
                or (b.kind == "control_point" and id(b.obj) in a.ends)
            ):
                continue
            if a.net is not None and frozenset((a.net, b.net)) in legs:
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
    answers, refused = _resolve(rd, pairs)
    structures = _structure_clearances(rd)
    findings: list[dict[str, Any]] = []
    widest = 0.0
    for k, (a, b), ans in zip(keys, pairs, answers, strict=True):
        if ans is None or ans.clearance is None:
            continue
        cl = float(ans.clearance)
        widest = max(widest, cl)
        g, at, arc, _, _ = closest[k]
        if g < cl - RESOLUTION_MM:
            findings.append(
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
                    "source": _source(a, ans, structures),
                }
            )
    findings.sort(key=lambda f: -f["short_um"])
    result = {
        "nets": patterns or "all routes",
        "layers": layers,
        "routes_checked": len({id(board.items[i].obj) for i in subjects}),
        "pairs_measured": len(pairs),
        "search_mm": search,
        "widest_clearance_mm": round(widest, 6),
        "search_too_small": widest >= search,
        "findings": findings,
        "unmeasured": refused,
        "unread": board.unread,
        "pair_legs_not_measured": [list(p) for p in sorted(pair_legs)],
        "met": not findings and not refused,
    }
    return result


def run(rd: Any, config: dict[str, Any]) -> dict[str, Any]:
    """Measure with a checks config's ``clearance`` entry, write
    ``clearance.json`` and return a short summary."""
    spec = config.get("clearance") or {}
    result = measure(
        rd, list(spec.get("nets") or []), float(spec.get("search_mm", SEARCH_MM))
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
        "unmeasured": len(result["unmeasured"]),
        "pair_legs_not_measured": len(result["pair_legs_not_measured"]),
        "routes_checked": result["routes_checked"],
        "pairs_measured": result["pairs_measured"],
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
    return run(rd, config)
