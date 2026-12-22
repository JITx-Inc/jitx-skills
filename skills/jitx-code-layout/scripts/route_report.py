"""Report the realized copper of every code route in a design.

Run from the project root with the project's Python, once ``jitx build``
passes and the project's runtime is running (``jitx runtime status`` reads
``reachable``):

    python <skills>/jitx-code-layout/scripts/route_report.py <module.path.Design>
    python ... <design> --route neck --route leg  # routes whose path holds either
    python ... <design> --segments                # each trace's vertices and arcs
    python ... <design> --json routes.json        # the whole report as JSON
    python ... <design> --wait 120                # seconds the runtime gets to finish

It submits the design, captures the layout and prints, for each ``Route``
found by ``visit(rd.root, Route)``:

* its tree path, its board conductor (``L1`` is the top), and ``routed``,
  ``BLOCKED`` or ``not captured``. The conductor is the authored
  ``Route.layer`` through the transform of the circuit that declares the
  route (``rd.layers.apply``), which is where the runtime puts its copper; a
  fixed routable layer gives its board index whatever the transform;
* each trace (two for a coupled section): its net, drawn widths, the number
  of straight and arc segments, centerline length, and its two ends in board
  millimetres. A straight segment is a join of two consecutive elements at
  least 1 um long. A trace with no drawn width (a ``Route.Target`` taper,
  which realizes as a polygon) shows ``polygon`` and the box its copper
  spans; a polygon's width is not checked against the floor;
* for two traces, the pair gap: the smallest edge-to-edge distance between
  them, and the largest gap measured from the first trace's vertices, which
  shows where a coupled section opens up;
* clearance: for the two nearest other nets on the same conductor, the
  smallest edge-to-edge distance from the route's copper to that net's copper
  (pads, vias, pours, other routes and their control points, ``Copper``).
  Copper on no net, such as an unconnected pad, counts as ``no net``. Not
  counted: copper on the route's own nets, so a coupled section's two traces
  are measured only as its pair gap, while one leg of a pair counts its
  partner as the other net it usually is nearest to; the route's own copper
  and that of the control points it starts or ends at; and
  ``OverlappableCopper`` (net ties, antennas), which the router ignores. Nothing within ``--reach`` millimetres (default 2) prints
  ``> reach``;
* the issues the runtime reports against the route.

Then the substrate's ``min_copper_width`` and ``min_copper_copper_space``,
the routes whose widths, gaps or clearances fall below them, and the
design's layout issue report (``rd.issues(layout=True).text()``; schematic
issues are not read). The capture and the issue query each wait up to
``--wait`` seconds (default 60) for the runtime's
background checks; a category still running then is pending, and the report
ends with ``issues report incomplete after N s`` and the pending categories.

All coordinates are board-frame: each trace's shapes are composed with the
transform of the circuit that declares the route. An arc's sweep, in
degrees and positive counter-clockwise, is in the trace's own frame, so a
mirrored circuit reverses its sign on the board. Arcs are measured as
polylines within 1e-4 mm. Millimetre values print with 4 decimals. The
printed layer counts from ``L1``; the JSON ``layer`` is 0-based (0 is the
top).

Exit codes:

* 0: every reported route is routed with copper and the issue report is
  complete;
* 1: a route is blocked;
* 2: no report: the script, the design or the runtime failed (an import
  error, a submit, build or capture error, no runtime or a stale one, no
  matching route, a route with no captured status or no copper), with a
  one-line reason on stderr;
* 3: the issue report was still incomplete after ``--wait`` seconds. Nothing
  in it is final, so this wins over 1 and over a route with no captured
  status or no copper: rerun with a longer ``--wait``.

It edits no source file; the submit writes the ``designs/<design>/`` cache a
build writes.
"""

from __future__ import annotations

import sys


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    first = text.splitlines()[0] if text else ""
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


try:
    import argparse
    import importlib
    import itertools
    import json
    import math
    from collections.abc import Sequence
    from dataclasses import asdict, dataclass, field
    from pathlib import Path

    import shapely
    from jitx.circuit import Route
    from jitx.controlpoint import ControlPoint
    from jitx.copper import Copper
    from jitx.design import Design
    from jitx.feature import OverlappableCopper
    from jitx.inspect import visit
    from jitx.issue import CategoryStatus, IssueCategory, IssueReport
    from jitx.layerindex import RoutableLayerRef
    from jitx.net import ConnectionEndpoint
    from jitx.placement import Placement
    from jitx.run.runtime import RuntimeDesign, SyncRuntimeDesign
    from jitx.shapes import Shape
    from jitx.shapes.primitive import Arc, ArcPolyline, Empty, Polyline, discretize
    from jitx.shapes.shapely import ShapelyGeometry
    from jitx.transform import IDENTITY, Transform
    from shapely.geometry.base import BaseGeometry
except Exception as exc:
    print(
        f"route_report: cannot import jitx or shapely ({_first_line(exc)});"
        " run it with the project's Python",
        file=sys.stderr,
    )
    sys.exit(2)

TOLERANCE = 1e-4
"""Arc discretization tolerance in mm."""

MIN_JOIN = 1e-3
"""A join between two centerline elements shorter than this (mm) is not a
straight segment."""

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
    sweep: float | None = None  # degrees, counter-clockwise in the trace's frame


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
    issues_complete: bool
    pending: list[str]


@dataclass
class OtherCopper:
    """A copper shape in board frame, the net it is on and the tree path of
    the object it came from."""

    geometry: BaseGeometry
    net: str | None
    source: str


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


def element_ends(
    e: Arc | tuple[float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    return arc_ends(e) if isinstance(e, Arc) else (e, e)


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
        elements: list[Arc | tuple[float, float]] = list(geometry.elements)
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
        # A straight run joins the end of one element to the start of the
        # next; a join under MIN_JOIN is a coincident point, not a segment.
        straight += sum(
            math.dist(element_ends(e0)[1], element_ends(e1)[0]) >= MIN_JOIN
            for e0, e1 in itertools.pairwise(elements)
        )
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
    rd: RuntimeDesign[Design],
    transform: Transform | Placement | None,
    layer: RoutableLayerRef,
) -> int | None:
    """The board conductor of ``layer`` under ``transform``. A side-relative
    index needs the transform; a fixed routable layer does not."""
    if transform is None and isinstance(layer, int):
        return None
    return rd.layers.apply(transform if transform is not None else IDENTITY, layer)


def other_copper(rd: RuntimeDesign[Design]) -> dict[int, list[OtherCopper]]:
    """Every copper shape in the design by board conductor."""
    # Compute the nets first: copper that rd.query yields before rd.nets has
    # been computed carries no net, so the first pad would read as no net.
    _ = rd.nets
    # OverlappableCopper reaches rd.query(Copper) through a transformer, as
    # copper on no net; the router ignores it, so it is left out here too.
    overlappable = {str(t.path) for t, _ in rd.query(OverlappableCopper)}
    by_layer: dict[int, list[OtherCopper]] = {}
    for t, c in rd.query(Copper):
        if t.transform is None or isinstance(c.shape.geometry, Empty):
            continue
        if str(t.path) in overlappable:
            continue
        layer = layer_of(rd, t.transform, c.layer)
        if layer is None:
            continue
        g = ShapelyGeometry.from_shape(t.transform * c.shape, tolerance=TOLERANCE).g
        if g.is_empty:
            continue
        by_layer.setdefault(layer, []).append(
            OtherCopper(g, net_name(rd, c), str(t.path))
        )
    return by_layer


def own_sources(
    route: Route, route_path: str, points: Sequence[tuple[str, ControlPoint]]
) -> set[str]:
    """Tree paths of the route and of the control points it starts or ends at,
    whose copper is the route's own."""
    ends = {id(route.source), id(route.destination)}
    owned = {route_path}
    for path, cp in points:
        members = {id(cp)} | {id(e) for _, e in visit(cp, ConnectionEndpoint)}
        if ends & members:
            owned.add(path)
    return owned


class LoadError(Exception):
    """The design cannot be loaded; the message is the reason."""


def load(spec: str) -> type[Design]:
    module_name, _, class_name = spec.rpartition(".")
    if not module_name:
        raise LoadError(f"give the design as module.path.DesignClass, not {spec!r}")
    sys.path.insert(0, str(Path.cwd()))
    try:
        module = importlib.import_module(module_name)
    except (Exception, SystemExit) as exc:
        raise LoadError(f"cannot import {module_name}: {_first_line(exc)}") from exc
    cls = getattr(module, class_name, None)
    if not (isinstance(cls, type) and issubclass(cls, Design)):
        raise LoadError(f"{spec} is not a Design class")
    return cls


def category_name(category: IssueCategory | int) -> str:
    if isinstance(category, IssueCategory):
        return category.name.lower()
    return str(category)


def build_report(
    rd: SyncRuntimeDesign[Design],
    spec: str,
    filters: Sequence[str],
    reach: float,
    issues: IssueReport,
) -> Report:
    constraints = rd.root.substrate.constraints
    min_w = float(constraints.min_copper_width) if constraints is not None else None
    min_s = (
        float(constraints.min_copper_copper_space) if constraints is not None else None
    )
    copper = other_copper(rd)
    trees = {
        layer: shapely.STRtree([c.geometry for c in items])
        for layer, items in copper.items()
    }
    points = [(str(t.path), cp) for t, cp in visit(rd.root, ControlPoint)]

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
        own_nets = {tr.net for tr in traces if tr.net is not None}
        own = own_sources(route, path, points)
        if geoms and layer is not None and layer in trees:
            union = shapely.union_all(geoms)
            items = copper[layer]
            nearest: dict[str | None, float] = {}
            for i in trees[layer].query(union.buffer(reach)):
                other = items[int(i)]
                if other.source in own or other.net in own_nets:
                    continue
                d = union.distance(other.geometry)
                if d <= reach and d < nearest.get(other.net, math.inf):
                    nearest[other.net] = d
            ranked = sorted(nearest.items(), key=lambda item: item[1])[:2]
            rr.clearance = [(n, mm(d)) for n, d in ranked]
        rr.issues = [i.text for i in issues.referencing(route)]
        routes.append(rr)
        widths = [w for tr in traces for w in tr.widths]
        if min_w is not None and any(w < min_w - 1e-6 for w in widths):
            below.append(
                f"{path}: width {min(widths):.4f} < min_copper_width {min_w:.4f}"
            )
        if min_s is not None and rr.gap_min is not None and rr.gap_min < min_s - 1e-6:
            below.append(
                f"{path}: pair gap {rr.gap_min:.4f}"
                f" < min_copper_copper_space {min_s:.4f}"
            )
        if min_s is not None and rr.clearance and rr.clearance[0][1] < min_s - 1e-6:
            net, d = rr.clearance[0]
            below.append(
                f"{path}: clearance {d:.4f} to {net or 'no net'}"
                f" < min_copper_copper_space {min_s:.4f}"
            )
    pending = [
        category_name(k)
        for k, entry in issues.categories.items()
        if entry.status != CategoryStatus.COMPLETE
    ]
    return Report(
        spec, min_w, min_s, routes, below, issues.text(), issues.complete, pending
    )


def fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f}"


def fmt_xy(p: tuple[float, float] | None) -> str:
    return "-" if p is None else f"({p[0]:.4f}, {p[1]:.4f})"


def print_report(report: Report, reach: float, segments: bool, wait: float) -> None:
    print(f"design: {report.design}")
    print(
        f"substrate floors: min_copper_width {fmt(report.min_copper_width)}, "
        f"min_copper_copper_space {fmt(report.min_copper_copper_space)}"
    )
    print(f"routes: {len(report.routes)}")
    for r in report.routes:
        layer = "L?" if r.layer is None else f"L{r.layer + 1}"
        status = "BLOCKED" if r.status == "blocked" else r.status
        print(f"\n{r.path}  {layer}  {status}  {len(r.traces)} trace(s)")
        for tr in r.traces:
            if tr.polygon and not tr.widths and tr.bounds is not None:
                x0, y0, x1, y1 = tr.bounds
                print(
                    f"  net {tr.net}: polygon spanning"
                    f" {fmt_xy((x0, y0))} to {fmt_xy((x1, y1))}"
                )
            else:
                width = "/".join(f"{w:.4f}" for w in tr.widths) or "-"
                print(
                    f"  net {tr.net}: width {width}, {tr.straight_segments} straight,"
                    f" {tr.arcs} arc(s), length {tr.length:.4f},"
                    f" {fmt_xy(tr.start)} to {fmt_xy(tr.end)}"
                )
            if segments:
                for s in tr.segments:
                    if s.kind == "arc":
                        print(
                            f"    arc {fmt_xy(s.at)} to {fmt_xy(s.end)},"
                            f" r {fmt(s.radius)} about {fmt_xy(s.center)},"
                            f" sweep {s.sweep:.2f} deg"
                        )
                    else:
                        print(f"    {fmt_xy(s.at)}")
        if r.gap_min is not None:
            print(f"  pair gap: min {fmt(r.gap_min)}, max {fmt(r.gap_max)}")
        if r.traces:
            clr = ", ".join(f"{d:.4f} to {n or 'no net'}" for n, d in r.clearance) or (
                f"> {reach:.4f}"
            )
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
    if not report.issues_complete:
        print(
            f"issues report incomplete after {wait:g} s;"
            f" pending: {', '.join(report.pending) or 'unknown'}"
        )


def fail(reason: str) -> int:
    print(f"route_report: {reason}", file=sys.stderr)
    return 2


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
    parser.add_argument(
        "--wait",
        type=float,
        default=60.0,
        help="seconds the capture and the issue query wait for the runtime's"
        " background checks (default 60)",
    )
    args = parser.parse_args(argv)

    try:
        import jitx

        cls = load(args.design)
    except LoadError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(f"cannot import jitx: {_first_line(exc)}")

    stage = "connect"
    try:
        with jitx.runtime as r:
            stage = "submit"
            rd = r.submit(cls)
            stage = "capture"
            rd.capture(wait=args.wait)
            stage = "issue query"
            issues = rd.issues(layout=True, wait=args.wait)
            stage = "report"
            report = build_report(rd, args.design, args.route, args.reach, issues)
    except Exception as exc:
        reason = f"{stage} failed: {_first_line(exc)}"
        if "active JITX runtime" in str(exc):
            return fail(
                f"{reason}. Run it from the project root once"
                " `jitx runtime status` reads reachable."
            )
        if stage == "connect" and isinstance(exc, OSError):
            return fail(
                f"{reason}. If `jitx runtime status` reads reachable, the"
                " runtime is stale: stop it and start it again."
            )
        return fail(reason)

    if not report.routes:
        return fail(
            f"no Route in {args.design}"
            + (f" matching {args.route}" if args.route else "")
        )
    print_report(report, args.reach, args.segments, args.wait)
    if args.json:
        try:
            args.json.write_text(json.dumps(asdict(report), indent=1))
        except OSError as exc:
            return fail(f"cannot write {args.json}: {_first_line(exc)}")
        print(f"\nwrote {args.json}")
    if not report.issues_complete:
        return 3
    if any(r.status == "blocked" for r in report.routes):
        return 1
    empty = [r.path for r in report.routes if r.status != "routed" or not r.traces]
    if empty:
        return fail(f"no captured copper for {', '.join(empty)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
