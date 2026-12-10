"""Put the fixture's layout in its start state: the passives scattered round
the controller with no regard for which pin each serves, then routed.

Run once against a fresh session of the built design, from the project root:

    jitx design exec pdsink.PdSinkDesign start_state.py

It deletes every route, via and control point the layout holds, places the
fourteen passives, drops a ground via beside each passive's ground pad, and
requests every connection as a plain route: on the top layer, or on the
bottom layer between two vias where the connection crosses the part or
another connection. It returns the routes that came back blocked; the start
state is valid only when that list is empty. Running it again restores the
start state, as long as the design source is unchanged.
"""

from typing import Any

from jitx.circuit import Route
from jitx.controlpoint import ControlPoint
from jitx.layerindex import Side
from jitx.via import Via
from jitxlib.jlcpcb import JLC04161H_7628

Pt = tuple[float, float]

U1: Pt = (-6.0, 0.0)
# Part: offset of its centre from U1's centre, and its rotation.
START: dict[str, tuple[float, float, float]] = {
    "c_vbus_in": (-0.75, 3.25, 90),
    "c_vddd_bulk": (6.35, 0.03, 270),
    "c_vddd_hf.0": (-3.25, -2.45, 0),
    "c_vddd_hf.1": (-3.25, -0.35, 180),
    "c_vccd": (6.35, -2.4, 270),
    "r_vmin_up": (-3.25, 1.75, 180),
    "r_vmin_dn": (4.6, 3.7, 90),
    "r_isnk_up": (7.65, 2.7, 0),
    "r_isnk_dn": (9.0, -2.6, 0),
    "r_flip": (9.0, 0.05, 180),
    "r_hpi.0": (8.8, 2.7, 0),
    "r_hpi.1": (9.95, 2.7, 0),
    "r_fault": (11.0, -1.3, 0),
    "r_fet_en": (4.6, 2.5, 90),
}


def _parts(c: Any) -> dict[str, Any]:
    return {
        "c_vbus_in": c.c_vbus_in,
        "c_vddd_bulk": c.c_vddd_bulk,
        "c_vddd_hf.0": c.c_vddd_hf[0],
        "c_vddd_hf.1": c.c_vddd_hf[1],
        "c_vccd": c.c_vccd,
        "r_vmin_up": c.r_vmin_up,
        "r_vmin_dn": c.r_vmin_dn,
        "r_isnk_up": c.r_isnk_up,
        "r_isnk_dn": c.r_isnk_dn,
        "r_flip": c.r_flip,
        "r_hpi.0": c.r_hpi[0],
        "r_hpi.1": c.r_hpi[1],
        "r_fault": c.r_fault,
        "r_fet_en": c.r_fet_en,
    }


def _top(c: Any) -> list[tuple[str, Any, Any]]:
    """Connections requested as plain top-layer routes."""
    u = c.u1
    return [
        ("FLIP", u.FLIP, c.r_flip.p2),
        ("FAULT_OUT", u.FAULT, c.r_fault.p1),
        ("HPI_SDA", u.HPI_SDA, c.r_hpi[0].p2),
        ("VDC_OUT", u.VDC_OUT, c.j1.VDC_OUT),
        ("VBUS cap", c.c_vbus_in.p1, u.VBUS_IN),
        ("VDDD hf.1", u.VDDD, c.c_vddd_hf[1].p1),
        ("VDDD hf.0", c.c_vddd_hf[1].p1, c.c_vddd_hf[0].p1),
        ("VDDD vmin_up", c.c_vddd_hf[1].p1, c.r_vmin_up.p1),
        ("VDDD max", u.VBUS_MAX, c.c_vddd_hf[0].p1),
        ("VDDD hpi.0", c.r_isnk_up.p1, c.r_hpi[0].p1),
        ("VDDD hpi.1", c.r_hpi[0].p1, c.r_hpi[1].p1),
        ("VDDD flip", c.c_vddd_bulk.p1, c.r_flip.p1),
        ("ISNK dn", u.ISNK_COARSE, c.r_isnk_dn.p1),
        ("HPI_SCL", u.HPI_SCL, c.r_hpi[1].p2),
        ("PD_FAULT", c.r_fault.p2, c.j1.PD_FAULT),
        ("CC1", u.CC1, c.j1.CC1),
        ("CC2", u.CC2, c.j1.CC2),
        ("GND pin 6", u.ISNK_FINE, u.EPAD),
        ("GND pin 19", u.GND, u.EPAD),
        ("GND pin 22", u.VSS, u.EPAD),
    ]


def _bottom(c: Any) -> list[tuple[str, Any, Pt, Any, Pt]]:
    """Connections that cross the part: a via beside each end, joined on the
    bottom layer. Each end is a pad and the spot for its via."""
    u = c.u1
    x, y = U1
    return [
        ("VBUS", c.j1.VBUS, (12.0, -8.89), c.c_vbus_in.p1, (x - 1.25, y + 4.5)),
        ("VCCD", c.c_vccd.p1, (x + 7.95, y - 2.4), u.VCCD, (x - 2.65, y - 1.4)),
        (
            "VDDD bulk",
            c.c_vddd_bulk.p1,
            (x + 7.95, y + 0.03),
            u.VDDD,
            (x - 2.9, y + 0.75),
        ),
        (
            "VDDD pull-ups",
            c.r_isnk_up.p1,
            (x + 7.65, y + 4.2),
            c.c_vddd_bulk.p1,
            (x + 7.95, y + 0.03),
        ),
        (
            "VBUS_MIN dn",
            c.r_vmin_dn.p1,
            (x + 4.1, y + 4.7),
            u.VBUS_MIN,
            (x - 1.25, y - 3.0),
        ),
        (
            "VBUS_MIN up",
            c.r_vmin_up.p2,
            (x - 3.25, y + 3.2),
            u.VBUS_MIN,
            (x - 1.25, y - 3.0),
        ),
        (
            "FET_EN",
            c.r_fet_en.p1,
            (x + 3.2, y + 2.9),
            u.VBUS_FET_EN,
            (x - 0.25, y - 3.0),
        ),
        ("FET_EN_R", c.r_fet_en.p2, (x + 6.0, y + 2.9), c.j1.FET_EN, (12.0, -3.81)),
        (
            "ISNK up",
            c.r_isnk_up.p2,
            (x + 6.75, y + 2.2),
            c.r_isnk_dn.p1,
            (x + 9.9, y - 2.1),
        ),
    ]


def _ground(c: Any) -> list[tuple[Any, Pt]]:
    """Each passive's ground pad and the spot for its via."""
    x, y = U1
    return [
        (c.c_vbus_in.p2, (x + 0.6, y + 4.15)),
        (c.c_vddd_bulk.p2, (x + 4.75, y + 0.03)),
        (c.c_vddd_hf[0].p2, (x - 4.15, y - 2.45)),
        (c.c_vddd_hf[1].p2, (x - 4.15, y - 0.35)),
        (c.c_vccd.p2, (x + 4.75, y - 2.4)),
        (c.r_vmin_dn.p2, (x + 5.8, y + 4.7)),
        (c.r_isnk_dn.p2, (x + 9.0, y - 4.0)),
    ]


def _clear(rd: Any) -> None:
    """Delete every route, then every via and control point, that the layout
    holds. The exposed pad's via is placed in code and stays."""
    in_code = rd.root.circuit.epad_via
    for kind in (Route, Via, ControlPoint):
        found = [obj for _, obj in rd.query(kind) if obj is not in_code]
        if found:
            rd.layout.delete(*found)
            rd.layout.sync(timeout=30)


def main(rd: Any) -> dict[str, Any]:
    c = rd.root.circuit
    lay = rd.layout
    std = JLC04161H_7628.StdVia
    x0, y0 = U1
    _clear(rd)
    with lay.batch() as b:
        for name, part in _parts(c).items():
            dx, dy, rot = START[name]
            b.place(part, (x0 + dx, y0 + dy), rot, on=Side.Top)
    lay.sync(timeout=30)

    with lay.batch() as b:
        for pad, spot in _ground(c):
            b.via(std, pad, spot, 0)
    lay.sync(timeout=30)

    made: dict[Pt, Any] = {}
    ends: list[tuple[str, Any, Any]] = []
    with lay.batch() as b:
        for name, pa, sa, pb, sb in _bottom(c):
            for pad, spot in ((pa, sa), (pb, sb)):
                if spot not in made:
                    made[spot] = b.via(std, pad, spot, 0)
            ends.append((name, made[sa], made[sb]))
    lay.sync(timeout=30)

    handles: list[tuple[str, Any]] = []
    with lay.batch() as b:
        for name, va, vb in ends:
            handles.append((name, b.route(va, vb, -1)))
        for name, a, z in _top(c):
            handles.append((name, b.route(a, z, 0)))
    settled = lay.sync(timeout=120)

    blocked = [
        name
        for name, h in handles
        if h.route is None or h.route.status is None or not h.route.status.routed
    ]
    return {"settled": settled, "routes": len(handles), "blocked": blocked}
