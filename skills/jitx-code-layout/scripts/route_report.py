"""Report the realized copper of every code route in a design.

Run from the project root with the project's Python, once ``jitx build``
passes and the project's runtime is running (``jitx runtime status`` reads
``reachable``):

    python <skills>/jitx-code-layout/scripts/route_report.py <module.path.Design>
    python ... <design> --route neck --route leg  # routes whose path holds either
    python ... <design> --segments                # each trace's vertices and arcs
    python ... <design> --json routes.json        # the whole report as JSON

It submits the design, captures the layout and prints, for each ``Route``
found by ``visit(rd.root, Route)``:

* its tree path, the board conductor it realized on (``L1`` is the top),
  and ``routed``, ``BLOCKED`` or ``not captured``;
* each trace (two for a coupled section): its net, drawn widths, the number
  of straight and arc segments, centerline length, and its two ends in board
  millimetres. A trace with no drawn width (a ``Route.Target`` taper, which
  realizes as a polygon) shows ``polygon`` and the box its copper spans;
* for two traces, the pair gap: the smallest edge-to-edge distance between
  them, and the largest gap measured from the first trace's vertices, which
  shows where a coupled section opens up;
* clearance: for the two nearest other nets on the same conductor, the
  smallest edge-to-edge distance from the route's copper to that net's copper
  (pads, vias, pours, other routes, ``Copper``). Copper on the route's own
  nets, and copper on no net, is not counted, so a coupled section's two
  traces are measured only as its pair gap, while one leg of a pair counts
  its partner as the other net it usually is nearest to. Nothing within
  ``--reach`` millimetres (default 2) prints ``> reach``;
* the issues the runtime reports against the route.

Then the substrate's ``min_copper_width`` and ``min_copper_copper_space``,
the routes whose widths, gaps or clearances fall below them, and the
design's issue report (``rd.issues().text()``).

All coordinates are board-frame: each trace's shapes are composed with the
transform of the circuit that declares the route. Arcs are measured as
polylines within 1e-4 mm. Values print to 1e-4 mm.

Exit 0 when every reported route is routed with copper, 1 when one is
blocked or has no traces, 2 when the design cannot be loaded, no runtime is
running for the project, or no route matches. It changes nothing in the
design or the project.
"""

from __future__ import annotations

import argparse
import importlib
import itertools
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import shapely
from jitx.circuit import Route
from jitx.copper import Copper
from jitx.design import Design
from jitx.inspect import visit
from jitx.placement import Placement
from jitx.run.runtime import RuntimeDesign, SyncRuntimeDesign
from jitx.shapes import Shape
from jitx.shapes.primitive import Arc, ArcPolyline, Empty, Polyline, discretize
from jitx.shapes.shapely import ShapelyGeometry
from jitx.transform import IDENTITY, Transform
from shapely.geometry.base import BaseGeometry

TOLERANCE = 1e-4
"""Arc discretization tolerance in mm."""

DIGITS = 4


def mm(value: float) -> float:
    return round(value, DIGITS)


@dataclass
class Segment:
    """One element of a trace's centerline, board frame."""

    kind: str  # "point" or "arc"
    at: tuple[float, float]  # the point, or the arc's start
    end: tuple[float, float] | None = None  # the arc's end
    center: tuple[float, float] | None = None
    radius: float | None = None
    sweep: float | None = (
        None  # degrees, positive counter-clockwise in the trace's own frame
    )


@dataclass
class TraceReport:
    net: str | None
    widths: list[float]  # empty for a polygon
    polygon: bool
    # Board-frame (xmin, ymin, xmax, ymax) of the trace's copper.
    bounds: tuple[float, float, float, float] | None
    straight_segments: int
    arcs: int
    length: float
    start: tuple[float, float] | None
    end: tuple[float, float] | None
    segments: list[Segment] = field(default_factory=list)
    vertices: list[tuple[float, float]] = field(default_factory=list, repr=False)


@dataclass
class RouteReport:
    path: str
    layer: int | None  # board conductor, 0 = top
    status: str  # "routed", "blocked" or "not captured"
    traces: list[TraceReport]
    gap_min: float | None = None
    gap_max: float | None = None
    # The nearest copper of the two nearest other nets within reach: (net, mm).
    clearance: list[tuple[str | None, float]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


@dataclass
class Report:
    design: str
    min_copper_width: float | None
    min_copper_copper_space: float | None
    routes: list[RouteReport]
    below_floor: list[str]
    issues: str


def point(xf: Transform, p: tuple[float, float]) -> tuple[float, float]:
    x, y = xf * p
    return (mm(x), mm(y))


def arc_ends(arc: Arc) -> tuple[tuple[float, float], tuple[float, float]]:
    cx, cy = arc.center
    a0 = math.radians(arc.start)
    a1 = math.radians(arc.start + arc.arc)
    return (
        (cx + arc.radius * math.cos(a0), cy + arc.radius * math.sin(a0)),
        (cx + arc.radius * math.cos(a1), cy + arc.radius * math.sin(a1)),
    )


def centerline(
    xf: Transform, elements: Sequence[Arc | tuple[float, float]]
) -> list[tuple[float, float]]:
    return [point(xf, p) for p in discretize(elements, tolerance=TOLERANCE)]


def trace_report(
    net: str | None, shapes: Sequence[Shape], frame: Transform
) -> tuple[TraceReport, BaseGeometry]:
    """One trace's summary and its copper as one shapely geometry, board frame."""
    widths: set[float] = set()
    polygon = False
    straight = arcs = 0
    length = 0.0
    line: list[tuple[float, float]] = []
    segments: list[Segment] = []
    copper: list[BaseGeometry] = []
    for shape in shapes:
        xf = frame * shape.transform
        copper.append(ShapelyGeometry.from_shape(frame * shape, tolerance=TOLERANCE).g)
        geometry = shape.geometry
        if not isinstance(geometry, ArcPolyline | Polyline):
            polygon = True
            continue
        widths.add(mm(float(geometry.width)))
        elements: Sequence[Arc | tuple[float, float]] = list(geometry.elements)
        pts = centerline(xf, elements)
        length += sum(math.dist(a, b) for a, b in itertools.pairwise(pts))
        line.extend(pts if not line or line[-1] != pts[0] else pts[1:])
        for e in elements:
            if isinstance(e, Arc):
                arcs += 1
                a, b = arc_ends(e)
                segments.append(
                    Segment(
                        "arc",
                        point(xf, a),
                        end=point(xf, b),
                        center=point(xf, e.center),
                        radius=mm(e.radius),
                        sweep=round(e.arc, 2),
                    )
                )
            else:
                segments.append(Segment("point", point(xf, e)))
        # A straight run joins each pair of consecutive elements.
        straight += max(0, len(elements) - 1)
    union = shapely.union_all(copper) if copper else shapely.Polygon()
    bounds: tuple[float, float, float, float] | None = None
    if not union.is_empty:
        x0, y0, x1, y1 = union.bounds
        bounds = (mm(x0), mm(y0), mm(x1), mm(y1))
    report = TraceReport(
        net=net,
        widths=sorted(widths),
        polygon=polygon,
        bounds=bounds,
        straight_segments=straight,
        arcs=arcs,
        length=mm(length),
        start=line[0] if line else None,
        end=line[-1] if line else None,
        segments=segments,
        vertices=line,
    )
    return report, union


def pair_gap(
    a: BaseGeometry, b: BaseGeometry, a_trace: TraceReport
) -> tuple[float, float]:
    """The smallest edge-to-edge distance between two traces, and the largest
    edge-to-edge gap seen from a vertex of a's centerline: the distance from
    the vertex to b's copper less half a's width."""
    smallest = a.distance(b)
    half = max(a_trace.widths) / 2 if a_trace.widths else 0.0
    largest = max(
        [smallest, *(shapely.Point(p).distance(b) - half for p in a_trace.vertices)]
    )
    return mm(smallest), mm(largest)


def net_name(rd: RuntimeDesign[Design], element: object) -> str | None:
    net = rd.nets.find(element)
    return None if net is None else net.name


def layer_of(
    rd: RuntimeDesign[Design], transform: Transform | Placement | None, layer: object
) -> int | None:
    if transform is None or not isinstance(layer, int):
        return None
    return rd.layers.apply(transform, layer)


def other_copper(
    rd: RuntimeDesign[Design],
) -> dict[int, list[tuple[BaseGeometry, str | None]]]:
    """Every copper shape in the design by board conductor, with its net name."""
    by_layer: dict[int, list[tuple[BaseGeometry, str | None]]] = {}
    for t, c in rd.query(Copper):
        if t.transform is None or isinstance(c.shape.geometry, Empty):
            continue
        layer = layer_of(rd, t.transform, c.layer)
        if layer is None:
            continue
        g = ShapelyGeometry.from_shape(t.transform * c.shape, tolerance=TOLERANCE).g
        if g.is_empty:
            continue
        by_layer.setdefault(layer, []).append((g, net_name(rd, c)))
    return by_layer


def load(spec: str) -> type[Design]:
    module_name, _, class_name = spec.rpartition(".")
    if not module_name:
        raise SystemExit(
            f"route_report: give the design as module.path.DesignClass, not {spec!r}"
        )
    sys.path.insert(0, str(Path.cwd()))
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        print(f"route_report: cannot import {module_name}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    cls = getattr(module, class_name, None)
    if not (isinstance(cls, type) and issubclass(cls, Design)):
        print(f"route_report: {spec} is not a Design class", file=sys.stderr)
        raise SystemExit(2)
    return cls


def build_report(
    rd: SyncRuntimeDesign[Design], spec: str, filters: Sequence[str], reach: float
) -> Report:
    constraints = rd.root.substrate.constraints
    min_w = float(constraints.min_copper_width) if constraints is not None else None
    min_s = (
        float(constraints.min_copper_copper_space) if constraints is not None else None
    )
    issues = rd.issues()
    copper = other_copper(rd)
    trees = {
        layer: shapely.STRtree([g for g, _ in items]) for layer, items in copper.items()
    }

    routes: list[RouteReport] = []
    below: list[str] = []
    for t, route in visit(rd.root, Route):
        path = str(t.path)
        if filters and not any(f in path for f in filters):
            continue
        frame = t.transform if t.transform is not None else IDENTITY
        layer = layer_of(rd, t.transform, route.layer)
        status = (
            "not captured"
            if route.status is None
            else ("routed" if route.status.routed else "blocked")
        )
        traces: list[TraceReport] = []
        geoms: list[BaseGeometry] = []
        for trace in route.traces or []:
            tr, g = trace_report(net_name(rd, trace), trace.shapes, frame)
            traces.append(tr)
            geoms.append(g)
        rr = RouteReport(path=path, layer=layer, status=status, traces=traces)
        if len(geoms) == 2:
            rr.gap_min, rr.gap_max = pair_gap(geoms[0], geoms[1], traces[0])
        own = {tr.net for tr in traces}
        if geoms and layer is not None and layer in trees:
            union = shapely.union_all(geoms)
            items = copper[layer]
            nearest: dict[str | None, float] = {}
            for i in trees[layer].query(union.buffer(reach)):
                g, n = items[int(i)]
                if n is None or n in own:
                    continue
                d = union.distance(g)
                if d <= reach and d < nearest.get(n, math.inf):
                    nearest[n] = d
            ranked = sorted(nearest.items(), key=lambda item: item[1])[:2]
            rr.clearance = [(n, mm(d)) for n, d in ranked]
        rr.issues = [i.text for i in issues.referencing(route)]
        routes.append(rr)
        widths = [w for tr in traces for w in tr.widths]
        if min_w is not None and any(w < min_w - 1e-6 for w in widths):
            below.append(f"{path}: width {min(widths)} < min_copper_width {min_w}")
        if min_s is not None and rr.gap_min is not None and rr.gap_min < min_s - 1e-6:
            below.append(
                f"{path}: pair gap {rr.gap_min} < min_copper_copper_space {min_s}"
            )
        if min_s is not None and rr.clearance and rr.clearance[0][1] < min_s - 1e-6:
            net, d = rr.clearance[0]
            below.append(
                f"{path}: clearance {d} to {net} < min_copper_copper_space {min_s}"
            )
    return Report(spec, min_w, min_s, routes, below, issues.text())


def fmt_xy(p: tuple[float, float] | None) -> str:
    return "-" if p is None else f"({p[0]:g}, {p[1]:g})"


def print_report(report: Report, reach: float, segments: bool) -> None:
    print(f"design: {report.design}")
    print(
        f"substrate floors: min_copper_width {report.min_copper_width}, "
        f"min_copper_copper_space {report.min_copper_copper_space}"
    )
    print(f"routes: {len(report.routes)}")
    for r in report.routes:
        layer = "L?" if r.layer is None else f"L{r.layer + 1}"
        status = "BLOCKED" if r.status == "blocked" else r.status
        print(f"\n{r.path}  {layer}  {status}  {len(r.traces)} trace(s)")
        for tr in r.traces:
            width = (
                "polygon"
                if tr.polygon and not tr.widths
                else "width " + "/".join(f"{w:g}" for w in tr.widths)
            )
            if tr.polygon and not tr.widths and tr.bounds is not None:
                x0, y0, x1, y1 = tr.bounds
                print(
                    f"  net {tr.net}: polygon spanning"
                    f" ({x0:g}, {y0:g}) to ({x1:g}, {y1:g})"
                )
            else:
                print(
                    f"  net {tr.net}: {width}, {tr.straight_segments} straight,"
                    f" {tr.arcs} arc(s), length {tr.length:g},"
                    f" {fmt_xy(tr.start)} to {fmt_xy(tr.end)}"
                )
            if segments:
                for s in tr.segments:
                    if s.kind == "arc":
                        print(
                            f"    arc {fmt_xy(s.at)} to {fmt_xy(s.end)},"
                            f" r {s.radius:g} about {fmt_xy(s.center)},"
                            f" sweep {s.sweep:g}"
                        )
                    else:
                        print(f"    {fmt_xy(s.at)}")
        if r.gap_min is not None:
            print(f"  pair gap: min {r.gap_min:g}, max {r.gap_max:g}")
        if r.traces:
            clr = ", ".join(f"{d:g} to {n}" for n, d in r.clearance) or f"> {reach:g}"
            print(f"  clearance to other nets on {layer}: {clr}")
        for text in r.issues:
            print(f"  issue: {text}")
    print(
        "\nbelow the substrate floors:"
        if report.below_floor
        else "\nbelow the substrate floors: none"
    )
    for line in report.below_floor:
        print(f"  {line}")
    print("\nissues:")
    print(report.issues)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0] if __doc__ else None
    )
    parser.add_argument("design", help="module.path.DesignClass, as jitx find lists it")
    parser.add_argument(
        "--route",
        action="append",
        default=[],
        help="only routes whose path contains this text",
    )
    parser.add_argument(
        "--segments", action="store_true", help="print each trace's vertices and arcs"
    )
    parser.add_argument(
        "--json", type=Path, help="also write the full report to this file"
    )
    parser.add_argument(
        "--reach",
        type=float,
        default=2.0,
        help="clearance search distance in mm (default 2)",
    )
    args = parser.parse_args(argv)

    import jitx

    cls = load(args.design)
    try:
        with jitx.runtime as r:
            rd = r.submit(cls)
            rd.capture()
            report = build_report(rd, args.design, args.route, args.reach)
    except Exception as exc:
        if "active JITX runtime" not in str(exc):
            raise
        print(
            f"route_report: {exc}. Run it from the project root once"
            " `jitx runtime status` reads reachable.",
            file=sys.stderr,
        )
        return 2
    if not report.routes:
        print(
            f"route_report: no Route in {args.design}"
            + (f" matching {args.route}" if args.route else "")
        )
        return 2
    print_report(report, args.reach, args.segments)
    if args.json:
        args.json.write_text(json.dumps(asdict(report), indent=1))
        print(f"\nwrote {args.json}")
    return 0 if all(r.status == "routed" and r.traces for r in report.routes) else 1


if __name__ == "__main__":
    sys.exit(main())
