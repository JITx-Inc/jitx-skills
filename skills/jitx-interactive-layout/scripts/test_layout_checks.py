"""Tests for layout_checks: which capacitors `decap_vias` lists and fails,
and which thin traces on a power net `power_branches` excuses.

They need a Python that imports jitx and shapely, and contact no session:
each test hands the check its pads, vias, traces and pour fills directly.

Every expected value is worked out here from the test's own geometry and
the rule the check states. The capacitor has two 0.5 by 0.5 pads on TOP
(layer 0), VDD at (0, 0) and GND at (1, 0), so the pad pitch is 1.0. Where
a test has a ground plane it is a 10 by 10 fill on layer 1, under both
pads.

The branch tests add pads on VDD, whose rule width is 1.0, and join them
with 0.2 wide traces, each 3.0 long: `u1.p1` is the supply pin the traces
leave from, `r_led.p1` the part a test names as a branch, `u2.p1` a load
no test names.

The pin selection tests run `pin_ends` with a stand-in for
`rd.layout.route_ends` (each start's possible ends listed in the test), in
a scratch directory, and read what it saves and what the check makes of it.
Starts sit at x = 0 and their possible ends at x = 10 unless a test says
otherwise; each route is a trace from a start to an end on the start's net.
"""

from __future__ import annotations

import itertools
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

try:
    import jitx  # noqa: F401
    import shapely  # noqa: F401
except ImportError:
    raise unittest.SkipTest(
        "needs jitx and shapely: run with the project's Python"
    ) from None

from shapely.geometry import Point, box
from shapely.geometry import Polygon as ShapelyPolygon
from shapely.geometry.base import BaseGeometry

import layout_checks as lc

VDD, GND = 1, 0
TOP, INNER = 0, 1
BOTH = frozenset({TOP, INNER})


class Board:
    """The parts of the model the checks read, built by hand."""

    # The model's own lookups: they read only `nodes` and `labels`.
    find = lc._Model.find
    net_named = lc._Model.net_named

    def __init__(self) -> None:
        self.labels = {VDD: "VDD", GND: "GND"}
        self.nodes: list[lc._Node] = []
        self.edges: list[lc._Edge] = []
        self.pieces: list[lc._Piece] = []
        self.contacts: dict[int, list[int]] = {}
        self.rd = SimpleNamespace(
            query=lambda kind: [("c1", SimpleNamespace(capacitance=1e-7))]
        )
        self.vdd = self.pad("c1.p1", 0.0, VDD)
        self.gnd = self.pad("c1.p2", 1.0, GND)

    def key(self, trace: str) -> str:
        return trace

    def label(self, net: int) -> str:
        return self.labels[net]

    def pad(
        self, key: str, x: float, net: int, shape: BaseGeometry | None = None
    ) -> int:
        """A pad of the component its key names (all but the last part): a
        0.5 square at (x, 0) unless ``shape`` is given."""
        if shape is None:
            shape = box(x - 0.25, -0.25, x + 0.25, 0.25)
        owner = key.rsplit(".", 1)[0]
        self.nodes.append(
            lc._Node(key, "pad", (x, 0.0), {net}, frozenset({TOP}), shape, owner=owner)
        )
        return len(self.nodes) - 1

    def via(self, x: float, y: float, net: int) -> int:
        shape = Point(x, y).buffer(0.15)
        self.nodes.append(lc._Node(f"via@{x},{y}", "via", (x, y), {net}, BOTH, shape))
        return len(self.nodes) - 1

    def in_pad(self, pad: int, via: int) -> None:
        self.contacts.setdefault(pad, []).append(via)
        self.contacts.setdefault(via, []).append(pad)

    def trace(self, a: int, b: int, width: float = 0.2) -> None:
        """A VDD trace on TOP from node `a` to node `b`, 3.0 long."""
        route = f"route{len(self.edges)}"
        self.edges.append(lc._Edge(a, b, VDD, TOP, route, 3.0, width, []))

    def track(self, points: list[tuple[float, float]], width: float = 0.2) -> None:
        """A VDD trace on TOP through ``points``, for the checks that read
        its copper and not the nodes at its ends."""
        route = f"route{len(self.edges)}"
        self.edges.append(lc._Edge(-1, -1, VDD, TOP, route, 0.0, width, points))

    def fill(
        self,
        net: int,
        layer: int,
        touching: list[int],
        hole: tuple[float, float] | None = None,
    ) -> None:
        """A 10 by 10 fill, with a 0.4 radius hole at `hole` when given."""
        geom = box(-5, -5, 5, 5)
        if hole is not None:
            geom = geom.difference(Point(hole).buffer(0.4))
        self.pieces.append(
            lc._Piece(net, layer, f"pour{len(self.pieces)}", geom, touching)
        )


def decaps(board: Board, planes: list[int]) -> list[dict[str, Any]]:
    return lc._decap_vias(cast(lc._Model, board), {"plane_layers": planes}, [])


def pad_entry(entry: dict[str, Any], key: str) -> dict[str, Any]:
    return next(p for p in entry["pads"] if p["pad"] == key)


class DecapVias(unittest.TestCase):
    def test_a_ground_pad_over_a_plane_with_no_via_is_listed_and_fails(self) -> None:
        # The rule: a pad whose net has a plane under it needs a plane via.
        # Before, a capacitor with no via was left out of the list.
        board = Board()
        board.fill(GND, INNER, [])
        (entry,) = decaps(board, [INNER])
        self.assertEqual(entry["cap"], "c1")
        self.assertIs(entry["met"], False)
        self.assertIs(pad_entry(entry, "c1.p2").get("missing"), True)
        # VDD has no plane, so its pad needs no via and is not marked.
        self.assertNotIn("missing", pad_entry(entry, "c1.p1"))

    def test_a_via_in_the_ground_pad_that_reaches_the_plane_passes(self) -> None:
        board = Board()
        via = board.via(1.0, 0.0, GND)
        board.in_pad(board.gnd, via)
        board.fill(GND, INNER, [via])
        (entry,) = decaps(board, [INNER])
        self.assertIs(entry["met"], True)
        ground = pad_entry(entry, "c1.p2")
        self.assertNotIn("missing", ground)
        self.assertEqual([v["placement"] for v in ground["vias"]], ["in_pad"])
        # One pad has no via, so there is no pair to measure a gap between.
        self.assertNotIn("via_gap", entry)

    def test_a_via_the_plane_fill_does_not_touch_is_still_missing(self) -> None:
        # The via sits in the pad but in a hole in the plane: it reaches nothing.
        board = Board()
        via = board.via(1.0, 0.0, GND)
        board.in_pad(board.gnd, via)
        board.fill(GND, INNER, [], hole=(1.0, 0.0))
        (entry,) = decaps(board, [INNER])
        self.assertIs(entry["met"], False)
        self.assertIs(pad_entry(entry, "c1.p2").get("missing"), True)

    def test_a_fill_on_the_pads_own_layer_is_not_the_plane(self) -> None:
        # TOP counts as a plane too here (an outer-layer ground flood). The
        # in-pad via touches the TOP fill and sits in a hole of the INNER
        # one: the pad still has no via into a plane on another layer.
        board = Board()
        via = board.via(1.0, 0.0, GND)
        board.in_pad(board.gnd, via)
        board.fill(GND, TOP, [board.gnd, via])
        board.fill(GND, INNER, [], hole=(1.0, 0.0))
        (entry,) = decaps(board, [TOP, INNER])
        self.assertIs(entry["met"], False)
        self.assertIs(pad_entry(entry, "c1.p2").get("missing"), True)

    def test_through_a_pour_a_via_into_the_plane_beats_a_nearer_one(self) -> None:
        # Two vias in the TOP pour, both beside the pad: one 0.6 away in a
        # hole of the plane, one 1.5 away that the plane touches. The pad's
        # plane via is the one that reaches the plane.
        board = Board()
        near = board.via(1.0, 0.6, GND)
        far = board.via(1.0, -1.5, GND)
        board.fill(GND, TOP, [board.gnd, near, far])
        board.fill(GND, INNER, [far], hole=(1.0, 0.6))
        (entry,) = decaps(board, [INNER])
        ground = pad_entry(entry, "c1.p2")
        self.assertEqual([v["via"] for v in ground["vias"]], ["via@1.0,-1.5"])
        self.assertNotIn("missing", ground)
        self.assertIs(entry["met"], True)

    def test_a_pour_on_the_pads_layer_lends_its_nearest_via(self) -> None:
        # A TOP ground pour touches the pad and two vias: one 0.8 to the side
        # of the pad, one 1.5 past its outer end. The nearer one is the pad's.
        board = Board()
        side = board.via(1.0, 0.8, GND)
        past = board.via(2.5, 0.0, GND)
        board.fill(GND, TOP, [board.gnd, side, past])
        board.fill(GND, INNER, [side, past])
        (entry,) = decaps(board, [INNER])
        ground = pad_entry(entry, "c1.p2")
        self.assertEqual([v["via"] for v in ground["vias"]], ["via@1.0,0.8"])
        self.assertEqual(ground["vias"][0]["placement"], "side")
        self.assertIs(entry["met"], True)

    def test_with_no_plane_a_capacitor_without_vias_is_not_listed(self) -> None:
        # No plane to reach, so no pad needs a via: nothing to judge.
        self.assertEqual(decaps(Board(), []), [])

    def test_with_no_plane_a_via_in_each_pad_is_judged_as_before(self) -> None:
        board = Board()
        board.in_pad(board.vdd, board.via(0.0, 0.0, VDD))
        board.in_pad(board.gnd, board.via(1.0, 0.0, GND))
        (entry,) = decaps(board, [])
        self.assertIs(entry["met"], True)
        # The two vias sit at the pad centres, one pad pitch apart.
        self.assertEqual(entry["via_gap"], 1.0)


def power(board: Board, branches: dict[str, str] | None = None) -> dict[str, Any]:
    """The power check with VDD's rule at 1.0 and `branches` named on it.
    Step-down legs are at most 1.0 long, so no 3.0 trace is one."""
    config: dict[str, Any] = {"power": {"VDD": 1.0}}
    if branches is not None:
        config["power_branches"] = {"VDD": branches}
    return lc._power(cast(lc._Model, board), config, 1.0, None)


def branch_of(out: dict[str, Any]) -> dict[str, list[str]]:
    """Each narrow VDD trace by its far end, with the parts it feeds as a
    branch."""
    rows = out["nets"]["VDD"]["narrower_than_rule"]
    return {row["ends"][1]: row["branch"] for row in rows}


class SanityCutouts(unittest.TestCase):
    """``sanity`` on jitx's 50 by 50 sample board, with and without a 2 by 1
    slot the top circuit holds at (15, 15): x 14 to 16, y 14.5 to 15.5. Part
    u has a 2 by 1 courtyard about its origin at (16, 15.25): x 15 to 17, y
    14.75 to 15.75, over the slot by x 15 to 16 and y 14.75 to 15.5, 0.75
    mm2. A via sits in the slot at (15, 15); a through via of the design at
    (5, 5) has a drill, which is not a board cutout."""

    def sanity(self, slotted: bool) -> dict[str, Any]:
        from jitx._instantiation import instantiation
        from jitx.circuit import Circuit
        from jitx.component import Component
        from jitx.feature import Courtyard, Cutout
        from jitx.landpattern import Landpattern, Pad
        from jitx.net import Port
        from jitx.query import query
        from jitx.sample import SampleDesign, SampleSubstrate
        from jitx.shapes.composites import rectangle
        from jitx.transform import IDENTITY

        class P(Pad):
            shape = rectangle(0.5, 0.5)

        class LP(Landpattern):
            p1 = P()
            courtyard = Courtyard(rectangle(2.0, 1.0))

        class U(Component):
            a = Port()
            landpattern = LP()

        class Top(Circuit):
            def __init__(self) -> None:
                self.u = U().at(16.0, 15.25)
                self.via = SampleSubstrate.THVia().at(5.0, 5.0)
                if slotted:
                    self.slot = Cutout(rectangle(2.0, 1.0).at(15.0, 15.0))

        class D(SampleDesign):
            circuit = Top()

        with instantiation.activate():
            design = D()
            rd = SimpleNamespace(
                root=design, query=lambda kind: query(design, kind, transform=IDENTITY)
            )
            m = SimpleNamespace(
                rd=rd,
                key=lambda trace: ".".join(str(step) for step in trace.path),
                nodes=[
                    lc._Node(key, "via", (x, y), set(), BOTH, Point(x, y).buffer(0.15))
                    for key, x, y in (("drilled", 5.0, 5.0), ("in_slot", 15.0, 15.0))
                ],
            )
            return lc._sanity(cast(lc._Model, m), [], {}, [])

    def test_a_board_cutout_is_off_the_board(self) -> None:
        out = self.sanity(slotted=True)
        self.assertEqual(
            out["off_board"], [{"component": "circuit.u", "outside_mm2": 0.75}]
        )
        self.assertEqual(
            out["vias_outside_board"], [{"via": "in_slot", "pos": [15.0, 15.0]}]
        )
        self.assertIs(out["met"], False)
        solid = self.sanity(slotted=False)
        self.assertEqual(solid["off_board"], [])
        self.assertEqual(solid["vias_outside_board"], [])


class PowerBranches(unittest.TestCase):
    def setUp(self) -> None:
        self.board = Board()
        self.pin = self.board.pad("u1.p1", 3.0, VDD)
        self.led = self.board.pad("r_led.p1", 6.0, VDD)
        self.load = self.board.pad("u2.p1", 9.0, VDD)

    def test_a_thin_trace_fails_the_net_until_its_part_is_named(self) -> None:
        self.board.trace(self.pin, self.led)
        self.assertIs(power(self.board)["nets"]["VDD"]["met"], False)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], True)
        self.assertEqual(branch_of(out), {"r_led.p1": ["r_led"]})
        # One 0.2 wide, 3.0 long trace serves the named part.
        self.assertEqual(
            out["branches"],
            [
                {
                    "net": "VDD",
                    "part": "r_led",
                    "why": "indicator, 2 mA",
                    "traces": 1,
                    "length": 3.0,
                    "narrowest": 0.2,
                }
            ],
        )

    def test_a_thin_trace_to_a_part_not_named_still_fails(self) -> None:
        # Naming the indicator excuses its own trace, not the load's.
        self.board.trace(self.pin, self.led)
        self.board.trace(self.pin, self.load)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"r_led.p1": ["r_led"], "u2.p1": []})

    def test_a_trace_that_carries_on_from_the_named_part_is_not_one(self) -> None:
        # The load is fed through the indicator's pad, so both traces carry
        # the load's current: the one into the pad and the one out of it.
        self.board.trace(self.pin, self.led)
        self.board.trace(self.led, self.load)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"r_led.p1": [], "u2.p1": []})
        # Naming the load as well makes both of them branches.
        both = power(self.board, {"r_led": "indicator, 2 mA", "u2": "bias, 1 mA"})
        self.assertIs(both["nets"]["VDD"]["met"], True)
        self.assertEqual(
            branch_of(both), {"r_led.p1": ["r_led", "u2"], "u2.p1": ["u2"]}
        )

    def test_a_branch_runs_through_a_via_that_feeds_nothing_else(self) -> None:
        via = self.board.via(4.5, 2.0, VDD)
        self.board.trace(self.pin, via)
        self.board.trace(via, self.led)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], True)
        self.assertEqual(out["branches"][0]["traces"], 2)
        self.assertEqual(out["branches"][0]["length"], 6.0)

    def test_a_via_that_also_feeds_a_load_ends_the_branch(self) -> None:
        # The leg from the pin to the via carries the load's current too.
        via = self.board.via(4.5, 2.0, VDD)
        self.board.trace(self.pin, via)
        self.board.trace(via, self.led)
        self.board.trace(via, self.load)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(
            branch_of(out),
            {"via@4.5,2.0": [], "r_led.p1": ["r_led"], "u2.p1": []},
        )

    def test_a_via_in_a_pour_ends_the_branch(self) -> None:
        # The thin leg from the pin joins it to the pour: that is supply
        # copper, whatever hangs off the via after it.
        via = self.board.via(4.5, 2.0, VDD)
        self.board.fill(VDD, INNER, [via])
        self.board.trace(self.pin, via)
        self.board.trace(via, self.led)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"via@4.5,2.0": [], "r_led.p1": ["r_led"]})

    def test_a_named_part_tied_twice_to_one_pour_is_a_branch(self) -> None:
        # Both traces end on the same pour, so neither feeds anything but
        # the indicator between them.
        self.board.fill(VDD, TOP, [self.pin, self.load])
        self.board.trace(self.pin, self.led)
        self.board.trace(self.load, self.led)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], True)
        self.assertEqual(out["branches"][0]["traces"], 2)

    def test_a_named_part_between_two_pours_is_not_a_branch(self) -> None:
        # The traces are the only copper from one pour to the other, so
        # they carry what the second pour feeds.
        self.board.fill(VDD, TOP, [self.pin])
        self.board.fill(VDD, TOP, [self.load])
        self.board.trace(self.pin, self.led)
        self.board.trace(self.led, self.load)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"r_led.p1": [], "u2.p1": []})

    def test_a_thin_trace_between_two_pads_on_one_pour_feeds_nothing(self) -> None:
        # The pour already joins the two pads, the named one included.
        self.board.fill(VDD, TOP, [self.pin, self.led])
        self.board.trace(self.pin, self.led)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"r_led.p1": []})
        self.assertEqual(out["branches"][0]["traces"], 0)

    def test_a_trace_into_a_via_in_the_named_pad_is_a_branch(self) -> None:
        via = self.board.via(6.0, 0.0, VDD)
        self.board.in_pad(self.led, via)
        self.board.trace(self.pin, via)
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], True)

    def test_a_name_with_no_reason_excuses_nothing(self) -> None:
        self.board.trace(self.pin, self.led)
        out = power(self.board, {"r_led": " "})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(out["branches"], [])
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("r_led has no reason", out["errors"][0])

    def test_a_name_with_no_pad_on_the_net_is_an_error(self) -> None:
        self.board.trace(self.pin, self.led)
        out = power(self.board, {"c1.p2": "on GND, not VDD"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("c1.p2 has no pad on VDD", out["errors"][0])

    def test_a_module_key_names_no_branch(self) -> None:
        # A name is one component or one pad. A module's key covers every
        # part under it, the load beside the indicator included.
        led = self.board.pad("blk.r_led.p1", 12.0, VDD)
        load = self.board.pad("blk.u3.p1", 15.0, VDD)
        self.board.trace(self.pin, led)
        self.board.trace(self.pin, load)
        out = power(self.board, {"blk": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(out["branches"], [])
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("blk covers more than one component", out["errors"][0])
        # The component's own key is a name.
        one = power(self.board, {"blk.r_led": "indicator, 2 mA"})
        self.assertEqual(
            branch_of(one), {"blk.r_led.p1": ["blk.r_led"], "blk.u3.p1": []}
        )

    def test_polygon_route_copper_at_the_named_pad_is_not_a_pour(self) -> None:
        # Route copper that came back as a polygon is route copper: on the
        # named pad alone it joins nothing, so the trace is still a branch.
        self.board.fill(VDD, TOP, [self.pin])
        self.board.trace(self.pin, self.led)
        blob = box(5.5, -0.5, 6.5, 0.5)
        self.board.pieces.append(
            lc._Piece(VDD, TOP, "route9", blob, [self.led], route="route9")
        )
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], True)
        self.assertEqual(branch_of(out), {"r_led.p1": ["r_led"]})

    def test_polygon_route_copper_on_to_a_load_ends_the_branch(self) -> None:
        # The polygon joins the indicator's pad to the load's, so the thin
        # trace into the indicator carries the load's current.
        self.board.trace(self.pin, self.led)
        blob = box(5.5, -0.5, 9.5, 0.5)
        self.board.pieces.append(
            lc._Piece(VDD, TOP, "route9", blob, [self.led, self.load], route="route9")
        )
        out = power(self.board, {"r_led": "indicator, 2 mA"})
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(branch_of(out), {"r_led.p1": []})

    def test_a_list_where_the_parts_go_is_an_error_not_a_crash(self) -> None:
        # The config is {net: {part: reason}}. A list of parts has no
        # reasons, so it names nothing and the trace still fails.
        self.board.trace(self.pin, self.led)
        config = {"power": {"VDD": 1.0}, "power_branches": {"VDD": ["r_led"]}}
        out = lc._power(cast(lc._Model, self.board), config, 1.0, None)
        self.assertIs(out["nets"]["VDD"]["met"], False)
        self.assertEqual(out["branches"], [])
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("power_branches: write", out["errors"][0])


# u1's pads in a row, the one at 11.27 the pad the traces leave.
ROW = [10.0, 11.27, 12.54]
# From u1.out's centre across its +x long side (x = 11.57), then up through
# the gap to the next pad (whose edge is at x = 12.24).
BETWEEN = [(11.27, 0.0), (11.9, 0.0), (11.9, 3.0)]


def lead_box(x: float) -> BaseGeometry:
    """A lead pad's copper: 0.6 wide in x, 1.5 long in y, centred at (x, 0)."""
    return box(x - 0.3, -0.75, x + 0.3, 0.75)


def lead_row(board: Board, xs: list[float], out: float) -> None:
    """u1's pads at each x: ``u1.out`` (VDD) at ``out``, ``u1.p<n>`` (GND)
    at the others."""
    for n, x in enumerate(xs):
        key, net = ("u1.out", VDD) if x == out else (f"u1.p{n}", GND)
        board.pad(key, x, net, lead_box(x))


def pad_exits(
    board: Board, accept: Any = None, scope: list[str] | None = None
) -> dict[str, Any]:
    config: dict[str, Any] = dict(lc.DEFAULTS)
    if accept is not None:
        config["pad_exits"] = {"accept": accept}
    return lc._pad_exits(cast(lc._Model, board), config, scope or [])


def counts(out: dict[str, Any]) -> tuple[int, int, int, int]:
    return out["lead_pads"], out["exits"], out["end"], out["side"]


class PadExits(unittest.TestCase):
    def test_a_trace_past_the_end_of_the_long_axis_is_an_end_exit(self) -> None:
        # Its centreline leaves through the end at y = -0.75. At 0.8 wide on
        # the 0.6 wide pad its copper also covers the ring beside both long
        # sides, which the ring's largest piece once read as a side exit.
        for width in (0.2, 0.8):
            board = Board()
            lead_row(board, ROW, 11.27)
            board.track([(11.27, 0.0), (11.27, -3.0)], width=width)
            out = pad_exits(board)
            self.assertEqual(counts(out), (1, 1, 1, 0), width)
            self.assertEqual(out["toward_neighbour"], [], width)
            self.assertEqual(out["side_only"], [], width)
            self.assertIs(out["met"], True, width)

    def test_a_trace_across_the_long_side_toward_the_next_pad_fails(self) -> None:
        # The gap to u1.p2 is 0.67, inside twice the pad's width (1.2).
        # BETWEEN's centreline crosses the +x long side (x = 11.57) at y = 0.
        # EDGE starts on the pad's end edge (y = -0.75), which an entry point
        # may be, and crosses x = 11.57 at y = -0.75 + 0.45 * 0.30 / 0.63 =
        # -0.536, 0.21 short of the end: a side exit, drawn either way.
        # NEAR_EDGE starts a nanometre off that edge, below anything a board
        # resolves, so it reads as EDGE does.
        edge = [(11.27, -0.75), (11.9, -0.3), (11.9, 3.0)]
        near_edge = [(11.27, -0.75 - 1e-9), (11.9, -0.3), (11.9, 3.0)]
        for track, width in (
            (BETWEEN, 0.2),
            (edge, 0.2),
            (edge[::-1], 0.2),
            (near_edge, 0.2),
            (near_edge[::-1], 0.2),
        ):
            board = Board()
            lead_row(board, ROW, 11.27)
            board.track(track, width=width)
            out = pad_exits(board)
            row = (track[0], width)
            self.assertEqual(counts(out), (1, 1, 0, 1), row)
            self.assertEqual(
                [(e["pad"], e["net"], e["toward"]) for e in out["toward_neighbour"]],
                [("u1.out", "VDD", "u1.p2")],
                row,
            )
            self.assertIs(out["met"], False, row)

    def test_a_trace_over_the_pad_leaves_it_at_each_crossing(self) -> None:
        # Both ends of each centreline are off u1.out (x 10.97 to 11.57,
        # y -0.75 to 0.75). ENTER_SIDE crosses the end y = -0.75 at
        # x = 11.27 (an end exit) and the +x long side x = 11.57 at y = 0 (a
        # side exit toward u1.p2, 0.67 away, inside twice the pad's width,
        # 1.2). THROUGH runs the long axis x = 11.27 and crosses both ends,
        # y = -0.75 and y = 0.75: two end exits and nothing toward a
        # neighbour. ACROSS crosses both long sides at y = 0: x = 10.97
        # toward u1.p0 and x = 11.57 toward u1.p2, each 0.67 away. Drawn the
        # other way round, each reads the same, entry for entry.
        enter_side = [(11.27, -2.0), (11.27, 0.0), (11.9, 0.0), (11.9, 3.0)]
        through = [(11.27, -3.0), (11.27, 3.0)]
        across = [(10.6, 0.0), (11.9, 0.0)]
        for track, expected, toward in (
            (enter_side, (1, 2, 1, 1), ["u1.p2"]),
            (through, (1, 2, 2, 0), []),
            (across, (1, 2, 0, 2), ["u1.p0", "u1.p2"]),
        ):
            listed: list[list[tuple[str, str, str]]] = []
            for drawn in (track, track[::-1]):
                board = Board()
                lead_row(board, ROW, 11.27)
                board.track(drawn, width=0.2)
                out = pad_exits(board)
                self.assertEqual(counts(out), expected, drawn[0])
                self.assertEqual(out["side_only"], [], drawn[0])
                self.assertIs(out["met"], not toward, drawn[0])
                listed.append(
                    [(e["pad"], e["net"], e["toward"]) for e in out["toward_neighbour"]]
                )
            self.assertEqual(
                sorted(listed[0]), [("u1.out", "VDD", n) for n in toward], track[0]
            )
            self.assertEqual(listed[0], listed[1], track[0])

    def test_a_stub_that_stops_at_the_pad_outline_is_not_an_exit(self) -> None:
        # The centreline runs from the pad's centre to its +x long side
        # (x = 11.57) and stops there, so it never leaves the pad. A nanometre
        # either side of the outline is the same copper; the end a nanometre
        # outside once read as a side exit toward u1.p2.
        for dx in (0.0, -1e-9, 1e-9):
            board = Board()
            lead_row(board, ROW, 11.27)
            board.track([(11.27, 0.0), (11.57 + dx, 0.0)], width=0.2)
            out = pad_exits(board)
            self.assertEqual(out["exits"], 0, dx)
            self.assertEqual(out["toward_neighbour"], [], dx)
            self.assertIs(out["met"], True, dx)

    def test_the_same_trace_with_no_pad_beside_it_is_side_only(self) -> None:
        # u1.out is now the last pad of the row, and the trace leaves away
        # from the row.
        board = Board()
        lead_row(board, [8.73, 10.0, 11.27], 11.27)
        board.track(BETWEEN)
        out = pad_exits(board)
        self.assertEqual(counts(out), (1, 1, 0, 1))
        self.assertEqual(out["toward_neighbour"], [])
        self.assertEqual([e["pad"] for e in out["side_only"]], ["u1.out"])
        self.assertIs(out["met"], True)

    def test_a_pad_of_a_two_pad_part_is_never_a_lead_pad(self) -> None:
        # Each pad is 0.6 by 1.0, narrow and long enough to be one, and the
        # pads are 1.0 apart: on a part with more pads the trace would run
        # toward r1.p2.
        board = Board()
        board.pad("r1.p1", 20.0, VDD, box(19.7, -0.5, 20.3, 0.5))
        board.pad("r1.p2", 21.6, GND, box(21.3, -0.5, 21.9, 0.5))
        board.track([(20.0, 0.0), (20.8, 0.0), (20.8, 3.0)])
        out = pad_exits(board)
        self.assertEqual(counts(out), (0, 0, 0, 0))
        self.assertIs(out["met"], True)

    def test_an_accepted_pad_passes_only_with_a_reason(self) -> None:
        board = Board()
        lead_row(board, ROW, 11.27)
        board.track(BETWEEN)
        why = "the pair breaks out between the pads"
        out = pad_exits(board, {"u1.out": why})
        self.assertIs(out["met"], True)
        self.assertEqual(out["toward_neighbour"], [])
        (accepted,) = out["accepted"]
        self.assertEqual((accepted["pad"], accepted["why"]), ("u1.out", why))
        self.assertEqual([e["toward"] for e in accepted["excused"]], ["u1.p2"])
        for reason, error in (
            (" ", "u1.out has no reason"),
            (3, "the reason for u1.out is not a string"),
        ):
            out = pad_exits(board, {"u1.out": reason})
            self.assertIs(out["met"], False, reason)
            self.assertEqual(out["accepted"], [], reason)
            self.assertEqual(len(out["toward_neighbour"]), 1, reason)
            self.assertTrue(any(error in e for e in out["errors"]), reason)

    def test_a_name_that_is_no_lead_pad_is_an_error(self) -> None:
        # Every exit here is through an end, so only the name fails.
        board = Board()
        lead_row(board, ROW, 11.27)
        board.track([(11.27, 0.0), (11.27, -3.0)])
        out = pad_exits(board, {"c1.p1": "a capacitor pad"})
        self.assertIs(out["met"], False)
        self.assertTrue(any("c1.p1 is not a lead pad" in e for e in out["errors"]))

    def test_a_side_exit_toward_a_pad_on_its_own_net_is_side_only(self) -> None:
        # Three pads of u1, all VDD; one trace from u1.b's centre to
        # u1.c's leaves u1.b across its +x side and u1.c across its -x side,
        # each toward the other.
        board = Board()
        for key, x in zip(("u1.a", "u1.b", "u1.c"), ROW):
            board.pad(key, x, VDD, lead_box(x))
        board.track([(11.27, 0.0), (12.54, 0.0)])
        out = pad_exits(board)
        self.assertEqual(counts(out), (2, 2, 0, 2))
        self.assertEqual(out["toward_neighbour"], [])
        self.assertEqual(sorted(e["pad"] for e in out["side_only"]), ["u1.b", "u1.c"])
        self.assertIs(out["met"], True)

    def test_route_copper_that_came_back_as_a_polygon_is_read(self) -> None:
        # A 0.2 wide polygon from u1.out's centre: across its +x long side
        # (x = 11.57) to x = 11.9, short of u1.p2 (from 12.24); or down past
        # its end (y = -0.75). A pour fill of the same shape is no route.
        side = box(11.27, -0.1, 11.9, 0.1)
        end = box(11.17, -3.0, 11.37, 0.0)
        for geom, route, expected in (
            (side, "route9", (1, 1, 0, 1)),
            (end, "route9", (1, 1, 1, 0)),
            (side, "", (0, 0, 0, 0)),
        ):
            board = Board()
            lead_row(board, ROW, 11.27)
            board.pieces.append(lc._Piece(VDD, TOP, "p", geom, [], route=route))
            out = pad_exits(board)
            self.assertEqual(counts(out), expected, (geom.bounds, route))
            if expected[3]:
                self.assertEqual(
                    [(e["toward"], e["route"]) for e in out["toward_neighbour"]],
                    [("u1.p2", "route9")],
                )

    def test_a_pad_outside_the_scope_is_not_measured(self) -> None:
        board = Board()
        lead_row(board, ROW, 11.27)
        board.track(BETWEEN)
        out = pad_exits(board, scope=["c1"])
        self.assertEqual(counts(out), (0, 0, 0, 0))
        self.assertIs(out["met"], True)
        self.assertEqual(len(pad_exits(board, scope=["u1"])["toward_neighbour"]), 1)


class LiveModel:
    """The model the checks read, with the session's own keys, for a run of
    every check: no traces, pours or capacitors."""

    find = lc._Model.find
    net_named = lc._Model.net_named

    def __init__(self, rd: Any) -> None:
        self.rd = rd
        self.key = lc._Keys(rd)
        self.labels: dict[int, str] = {}
        self.nodes: list[lc._Node] = []
        self.edges: list[lc._Edge] = []
        self.pieces: list[lc._Piece] = []
        self.contacts: dict[int, list[int]] = {}
        self.unmeasured: list[dict[str, Any]] = []
        self.fill_unknown: list[str] = []

    def label(self, net: int) -> str:
        return self.labels.get(net, f"net {net}")


class Live:
    """A stand-in session: `rd.query`, `rd.nets.find` and
    `rd.layout.route_ends` built from the pads, vias and routes a test
    adds, and the model the checks would build from it (placed pads only)."""

    def __init__(self, route_ends: bool = True) -> None:
        self.found: dict[type, list[tuple[Any, Any]]] = {}
        self.obj: dict[str, Any] = {}
        self.labels: dict[int, Any] = {}
        self.answers: dict[str, list[Any] | Exception] = {}
        layout = SimpleNamespace(route_ends=self.route_ends) if route_ends else None
        outline = SimpleNamespace(g=box(-50, -50, 50, 50))
        self.rd = SimpleNamespace(
            name="main",
            query=lambda kind: list(self.found.get(kind, [])),
            nets=SimpleNamespace(find=lambda o: self.labels.get(id(o))),
            layout=layout or SimpleNamespace(),
            root=SimpleNamespace(
                board=SimpleNamespace(shape=SimpleNamespace(to_shapely=lambda: outline))
            ),
        )
        self.board = LiveModel(self.rd)

    def _add(self, kind: type, key: str) -> Any:
        obj = SimpleNamespace(name=key)
        self.found.setdefault(kind, []).append(
            (SimpleNamespace(path=key.split(".")), obj)
        )
        self.obj[key] = obj
        return obj

    def pad(
        self,
        key: str,
        x: float,
        y: float,
        net: str | None = None,
        placed: bool = True,
        layers: frozenset[int] = frozenset({TOP}),
        shape: BaseGeometry | None = None,
    ) -> None:
        """A pad at (x, y): a 0.5 mm square unless ``shape`` is given."""
        obj = self._add(lc.Pad, key)
        if net is not None:
            self.labels[id(obj)] = self.net(net)
        if placed:
            if shape is None:
                shape = box(x - 0.25, y - 0.25, x + 0.25, y + 0.25)
            self.board.nodes.append(lc._Node(key, "pad", (x, y), set(), layers, shape))

    def via(
        self,
        key: str,
        x: float,
        y: float,
        layers: frozenset[int] = BOTH,
        shape: BaseGeometry | None = None,
    ) -> None:
        """A via at (x, y): 0.3 mm across unless ``shape`` is given."""
        self._add(lc.Via, key)
        if shape is None:
            shape = Point(x, y).buffer(0.15)
        self.board.nodes.append(lc._Node(key, "via", (x, y), set(), layers, shape))

    def net(self, name: str) -> Any:
        nets = cast(dict[str, Any], self.__dict__.setdefault("_nets", {}))
        return nets.setdefault(name, SimpleNamespace(name=name))

    def control(self, key: str, **ends: Any) -> Any:
        """A control point with the given end objects (`pad`, `coupled`,
        `uncoupled`, `front`, `back`)."""
        cp = SimpleNamespace(name=key, **ends)
        self.found.setdefault(lc.ControlPoint, []).append(
            (SimpleNamespace(path=key.split(".")), cp)
        )
        return cp

    def route(self, a: str | Any, b: str | Any) -> None:
        """A routed route between two keys, or two end objects."""
        route = SimpleNamespace(
            source=self.obj[a] if isinstance(a, str) else a,
            destination=self.obj[b] if isinstance(b, str) else b,
            status=SimpleNamespace(routed=True),
        )
        n = len(self.found.get(lc.Route, []))
        self.found.setdefault(lc.Route, []).append(
            (SimpleNamespace(path=["routes", str(n)]), route)
        )

    def unplace(self, key: str) -> None:
        self.board.nodes = [n for n in self.board.nodes if n.key != key]

    def route_ends(self, start: Any) -> list[Any]:
        answer = self.answers[start.name]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def answer(self, **ends: list[str]) -> None:
        """Each start's possible ends, as the objects queried for them."""
        self.answers = {s: [self.obj[e] for e in keys] for s, keys in ends.items()}

    def provide(self, key: str, *options: list[str]) -> None:
        """A ``provide`` with one option per list, mapping a bundle port to
        each port key in it; a port is added when no object has its key."""
        from jitx.net import Port

        def port(k: str) -> Any:
            return self.obj[k] if k in self.obj else self._add(Port, k)

        opts = [[(SimpleNamespace(), port(k)) for k in keys] for keys in options]
        self.found.setdefault(lc.Provide, []).append(
            (
                SimpleNamespace(path=key.split(".")),
                SimpleNamespace(options=opts, bundle=Port()),
            )
        )

    def _config(self, groups: dict[str, Any]) -> dict[str, Any]:
        config = {"pin_selection": groups}
        path = Path.cwd() / lc.OUT_DIR / lc.CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config))
        return config

    def read(self, groups: dict[str, Any]) -> dict[str, Any]:
        self._config(groups)
        with patch.object(lc, "_Model", lambda rd: self.board):
            return lc.pin_ends(self.rd)["groups"]

    def check(self, groups: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """The run's summary and its full checks.json."""
        config = self._config(groups)
        with patch.object(lc, "_Model", lambda rd: self.board):
            summary = lc.run(self.rd, config)
        full = json.loads((Path.cwd() / lc.OUT_DIR / "checks.json").read_text())
        return summary, full

    def group(self, groups: dict[str, Any], name: str = "bus") -> dict[str, Any]:
        return self.check(groups)[1]["pin_selection"]["groups"][name]


def saved() -> dict[str, Any]:
    return json.loads((Path.cwd() / lc.OUT_DIR / lc.PIN_ENDS).read_text())["groups"]


# The two possible ends most pin selection tests name as the pool.
E12 = ["e1", "e2"]
BUS: dict[str, Any] = {"bus": {"starts": ["s1", "s2"], "ends": E12}}


def two_by_two(route_ends: bool = True) -> Live:
    """Two signals and two pins: the straight selection is s1 to e1 and s2
    to e2, 10 each; crossed over, each is sqrt(10^2 + 1^2) and the two
    segments cross at (5, 0.5)."""
    live = Live(route_ends)
    live.pad("s1", 0.0, 0.0, "A")
    live.pad("s2", 0.0, 1.0, "B")
    live.pad("e1", 10.0, 0.0)
    live.pad("e2", 10.0, 1.0)
    live.answer(s1=E12, s2=E12)
    return live


class InScratch(unittest.TestCase):
    def setUp(self) -> None:
        self.home = os.getcwd()
        self.scratch = tempfile.TemporaryDirectory()
        os.chdir(self.scratch.name)

    def tearDown(self) -> None:
        os.chdir(self.home)
        self.scratch.cleanup()


class PinEnds(InScratch):
    def test_the_selection_is_the_least_total_over_every_permutation(self) -> None:
        # Five starts, six ends, each start limited to its own ends. Taking
        # each start's nearest free end in order totals more than the least.
        live = Live()
        starts = {f"s{i}": (0.0, float(i)) for i in range(5)}
        ends = {
            "e0": (10.0, 0.0),
            "e1": (10.0, 1.5),
            "e2": (10.0, 3.0),
            "e3": (10.0, 4.5),
            "e4": (4.0, -3.0),
            "e5": (12.0, 8.0),
        }
        allowed = {
            "s0": ["e0", "e1", "e4"],
            "s1": ["e0", "e1"],
            "s2": ["e1", "e2", "e5"],
            "s3": ["e2", "e3"],
            "s4": ["e3", "e5", "e0"],
        }
        for key, (x, y) in {**starts, **ends}.items():
            live.pad(key, x, y)
        live.answer(**allowed)
        group = live.read({"bus": {"starts": list(starts), "ends": list(ends)}})["bus"]

        least = min(
            sum(math.dist(starts[s], ends[e]) for s, e in zip(starts, pick))
            for pick in itertools.permutations(ends, len(starts))
            if all(e in allowed[s] for s, e in zip(starts, pick))
        )
        self.assertIs(group["complete"], True)
        self.assertAlmostEqual(group["total_mm"], least, places=3)
        chosen = {row["start"]: row["end"] for row in group["selection"]}
        self.assertEqual(len(set(chosen.values())), len(starts))
        self.assertTrue(all(chosen[s] in allowed[s] for s in starts))
        # The answered objects come back as their keys, and no positions,
        # under the name of the design read ("main", the stand-in's).
        bus = saved()["bus"]
        self.assertEqual(bus["ends"], allowed)
        self.assertEqual((bus["complete"], bus["design"]), (True, "main"))

    def test_an_answer_that_matches_no_queried_object_is_no_candidate(self) -> None:
        live = two_by_two()
        stranger = SimpleNamespace(name="stranger")
        live.answers["s1"] = [live.obj["e1"], stranger, live.obj["e2"]]
        group = live.read(BUS)["bus"]
        kept = saved()["bus"]["ends"]["s1"]
        self.assertEqual(len(kept), 3)
        self.assertEqual([kept[0], kept[2]], ["e1", "e2"])
        self.assertNotIn(kept[1], live.obj)
        self.assertEqual(group["candidates"], {"s1": 2, "s2": 2})

    def test_a_refused_start_is_a_group_error(self) -> None:
        live = two_by_two()
        live.answers["s2"] = lc.RequestRejected("unknown", "no such endpoint")
        group = live.read(BUS)["bus"]
        self.assertIs(group["complete"], False)
        self.assertTrue(
            any("s2" in e and "no such endpoint" in e for e in group["errors"])
        )
        self.assertEqual(saved()["bus"]["ends"]["s1"], E12)

    def test_a_start_unplaced_at_reading_time_is_an_error_not_a_crash(
        self,
    ) -> None:
        live = two_by_two()
        live.unplace("s2")
        live.pad("s3", 0.0, 5.0)
        live.pad("e3", 10.0, 5.0)
        live.answers["s3"] = [live.obj["e3"]]
        groups = {**BUS, "other": {"starts": ["s3"], "ends": ["e3"]}}
        read = live.read(groups)
        self.assertTrue(
            any("s2 names no placed pad" in e for e in read["bus"]["errors"])
        )
        self.assertNotIn("total_mm", read["bus"])
        self.assertAlmostEqual(read["other"]["total_mm"], 10.0, places=3)

    def test_a_later_reading_that_is_not_complete_keeps_the_complete_one(
        self,
    ) -> None:
        # A complete reading is saved in design "main", whose u1 provides
        # u1.a or u1.b; each row changes what the next reading runs under.
        # The complete reading is kept whatever it was read under, and the
        # note says when it does not count under the new one.
        def other_design(live: Live) -> None:
            live.rd.name = "other"

        def more_options(live: Live) -> None:
            live.found[lc.Provide].clear()
            live.provide("u1.gpio", ["u1.a"], ["u1.b"], ["u1.c"])

        rows = (
            (None, None),
            (other_design, "is for design main, not other"),
            (more_options, "provide options changed"),
        )
        for change, reason in rows:
            row = change.__name__ if change else "as saved"
            live = two_by_two()
            live.provide("u1.gpio", ["u1.a"], ["u1.b"])
            live.read(BUS)
            first = saved()
            if change:
                change(live)
            # s1 is routed now, so it answers nothing.
            live.answer(s1=[], s2=["e2"])
            group = live.read(BUS)["bus"]
            self.assertIs(group["complete"], False)
            self.assertEqual(group["answered_nothing"], ["s1"])
            self.assertEqual(saved(), first, row)
            note = group["saved"]
            self.assertIn("complete reading saved before is kept", note, row)
            if reason is None:
                self.assertNotIn("pin_ends", note, row)
            else:
                self.assertIn(reason, note, row)
                self.assertIn("rerun -f pin_ends", note, row)
        # A group gone from the config is dropped from the file.
        live.read({"other": {"starts": ["s2"], "ends": E12}})
        self.assertEqual(list(saved()), ["other"])

    def test_a_reading_that_is_not_complete_is_saved_when_none_was(self) -> None:
        live = two_by_two()
        live.answer(s1=["e1"], s2=[])
        live.read(BUS)
        bus = saved()["bus"]
        self.assertIs(bus["complete"], False)
        self.assertEqual(bus["ends"], {"s1": ["e1"], "s2": []})

    def test_a_bad_accept_still_reads_the_pool(self) -> None:
        live = two_by_two()
        group = live.read({"bus": {**BUS["bus"], "accept": 3}})["bus"]
        self.assertTrue(any("accept is not a string" in e for e in group["errors"]))
        self.assertIs(saved()["bus"]["complete"], True)

    def test_it_fails_with_no_pools_no_ends_or_no_route_ends(self) -> None:
        config = Path.cwd() / lc.OUT_DIR / lc.CONFIG
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"scope": ["u1"]}))
        with self.assertRaisesRegex(ValueError, "pin_selection"):
            lc.pin_ends(two_by_two().rd)
        with self.assertRaisesRegex(ValueError, "ends is not a list"):
            two_by_two().read({"bus": {"starts": ["s1"]}})
        with self.assertRaises(RuntimeError) as caught:
            two_by_two(route_ends=False).read(BUS)
        self.assertIn("route_ends", str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))


class PoolEnds(InScratch):
    def test_a_plain_pad_on_the_net_is_not_a_pin_choice(self) -> None:
        # s1's net also holds a pull-up pad 1 away, nearer than either pin
        # of u1 (10 away). With ends naming u1 the least total is the two
        # straight 10 routes, and the routed pull-up is not a realized end.
        live = Live()
        live.pad("s1", 0.0, 0.0)
        live.pad("s2", 0.0, 1.0)
        live.pad("r_pull.p.1", 1.0, 0.0)
        live.pad("u1.p.1", 10.0, 0.0)
        live.pad("u1.p.2", 10.0, 1.0)
        live.answer(s1=["r_pull.p.1", "u1.p.1", "u1.p.2"], s2=["u1.p.1", "u1.p.2"])
        groups = {"bus": {"starts": ["s1", "s2"], "ends": ["u1"]}}
        self.assertAlmostEqual(live.read(groups)["bus"]["total_mm"], 20.0, places=3)
        # The file keeps every answer as the runtime gave it.
        self.assertEqual(
            saved()["bus"]["ends"]["s1"], ["r_pull.p.1", "u1.p.1", "u1.p.2"]
        )
        live.route("s1", "r_pull.p.1")
        live.route("s1", "u1.p.1")
        live.route("s2", "u1.p.2")
        group = live.group(groups)
        self.assertEqual([r["end"] for r in group["starts"]], ["u1.p.1", "u1.p.2"])
        self.assertIs(group["met"], True)

    def test_an_entry_does_not_admit_a_key_that_only_shares_its_prefix(
        self,
    ) -> None:
        # u1.p.12 is nearer s1 (5 away) than u1.p.1 (10 away), and only
        # u1.p.1 is named.
        live = Live()
        live.pad("s1", 0.0, 0.0)
        live.pad("s2", 0.0, 1.0)
        live.pad("u1.p.12", 5.0, 0.0)
        live.pad("u1.p.1", 10.0, 0.0)
        live.answer(s1=["u1.p.12", "u1.p.1"], s2=["u1.p.12"])
        groups = {
            "one": {"starts": ["s1"], "ends": ["u1.p.1"]},
            "two": {"starts": ["s1", "s2"], "ends": ["u1.p.1"]},
        }
        read = live.read(groups)
        self.assertAlmostEqual(read["one"]["total_mm"], 10.0, places=3)
        # In "two", s2's only answer is outside ends: it has no candidate.
        self.assertTrue(any("s2: no possible end" in e for e in read["two"]["errors"]))
        group = live.group(groups, "two")
        self.assertTrue(any("s2: no possible end" in e for e in group["errors"]))
        self.assertIs(group["met"], False)


class PinSelection(InScratch):
    def test_the_least_total_selection_is_met(self) -> None:
        live = two_by_two()
        live.read(BUS)
        live.route("s1", "e1")
        live.route("s2", "e2")
        summary, full = live.check(BUS)
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual(group["read"], "complete")
        self.assertAlmostEqual(group["realized_mm"], 20.0, places=3)
        self.assertAlmostEqual(group["least_mm"], 20.0, places=3)
        self.assertEqual(group["crossings"], {"realized": 0, "least": 0})
        self.assertIs(group["met"], True)
        # The summary echoes the pool and how many candidates each start has.
        brief = summary["pin_selection"]["groups"]["bus"]
        self.assertEqual(brief["ends"], E12)
        self.assertEqual(brief["candidates"], {"s1": 2, "s2": 2})
        self.assertIs(summary["pin_selection"]["met"], True)

    def test_a_reading_counts_only_for_its_design_and_provide_options(
        self,
    ) -> None:
        # The least-total selection, read in design "main", whose u1
        # provides u1.a or u1.b, and routed; each row changes one thing
        # before the check. The reading as saved, or with the same options
        # declared in another order, is complete and met (20 = 10 + 10);
        # one from another design, one that names none (a file saved without
        # it), or one read before u1 gained an option is stale and not met.
        def other_design(live: Live) -> None:
            live.rd.name = "other"

        def no_design(live: Live) -> None:
            path = Path.cwd() / lc.OUT_DIR / lc.PIN_ENDS
            data = json.loads(path.read_text())
            del data["groups"]["bus"]["design"]
            path.write_text(json.dumps(data))

        def reordered(live: Live) -> None:
            live.found[lc.Provide].clear()
            live.provide("u1.gpio", ["u1.b"], ["u1.a"])

        def more_options(live: Live) -> None:
            live.found[lc.Provide].clear()
            live.provide("u1.gpio", ["u1.a"], ["u1.b"], ["u1.c"])

        rows = (
            (None, "complete", True, None),
            (reordered, "complete", True, None),
            (other_design, "stale", False, "is for design main, not other"),
            (no_design, "stale", False, "names no design"),
            (more_options, "stale", False, "provide options changed"),
        )
        for change, read, met, error in rows:
            live = two_by_two()
            live.provide("u1.gpio", ["u1.a"], ["u1.b"])
            live.read(BUS)
            live.route("s1", "e1")
            live.route("s2", "e2")
            if change:
                change(live)
            row = change.__name__ if change else "as saved"
            group = live.group(BUS)
            self.assertEqual(group["read"], read, row)
            self.assertIs(group["met"], met, row)
            self.assertAlmostEqual(group["realized_mm"], 20.0, places=3)
            if error is None:
                self.assertAlmostEqual(group["least_mm"], 20.0, places=3)
                self.assertEqual(group["errors"], [], row)
                continue
            self.assertIsNone(group["least_mm"], row)
            self.assertTrue(
                any(error in e and "pin_ends" in e for e in group["errors"]), row
            )

    @staticmethod
    def provide_digest(
        targets: list[str], kind: str = "one_of", required_from: str | None = None
    ) -> str:
        """The digest of a design built offline whose u1 provides a GPIO on
        each of ``targets``, its ports, in that order, declared with
        ``@provide.one_of`` (one Provide) or ``@provide`` (one per option).
        With ``required_from``, a circuit ``hub`` holding two such parts,
        ``u`` and ``v``, also provides a GPIO whose one option is the GPIO
        it requires from the child named."""
        from jitx._instantiation import instantiation
        from jitx.circuit import Circuit
        from jitx.common import GPIO
        from jitx.component import Component
        from jitx.landpattern import Landpattern, Pad
        from jitx.net import Port, Provide, provide
        from jitx.query import query
        from jitx.sample import SampleDesign
        from jitx.shapes.composites import rectangle
        from jitx.transform import IDENTITY

        class P(Pad):
            shape = rectangle(0.6, 0.4)

        class LP(Landpattern):
            p1 = P().at(-1.0, 0.0)
            p2 = P().at(0.0, 0.0)
            p3 = P().at(1.0, 0.0)

        def options(part: Any, g: GPIO) -> list[dict[Port, Port]]:
            return [{g.gpio: getattr(part, t)} for t in targets]

        class MCU(Component):
            a = Port()
            b = Port()
            c = Port()
            landpattern = LP()

            if kind == "one_of":

                @provide.one_of(GPIO)
                def gpio(self, g: GPIO) -> list[dict[Port, Port]]:
                    return options(self, g)
            else:

                @provide(GPIO)
                def gpio(self, g: GPIO) -> list[dict[Port, Port]]:
                    return options(self, g)

        class Hub(Circuit):
            def __init__(self) -> None:
                self.u = MCU()
                self.v = MCU()

            @provide.one_of(GPIO)
            def gpio(self, g: GPIO) -> list[dict[Port, Port]]:
                child = getattr(self, str(required_from))
                return [{g.gpio: Provide.require(GPIO, child).gpio}]

        class Top(Circuit):
            def __init__(self) -> None:
                self.u1 = MCU()
                if required_from:
                    self.hub = Hub()

        class D(SampleDesign):
            circuit = Top()

        with instantiation.activate():
            design = D()
        rd = SimpleNamespace(query=lambda kind: query(design, kind, transform=IDENTITY))
        keys = lc._Keys(rd)
        return lc._providers(rd, keys, keys.known(rd))

    def test_the_provide_digest_follows_the_options_not_the_build(self) -> None:
        # Built afresh each call, so no object is shared between builds. The
        # rule: one source gives one digest, and only a change to the set of
        # options changes it, whichever way the provide is declared.
        for kind in ("one_of", "provide"):

            def digest(targets: list[str]) -> str:
                return self.provide_digest(targets, kind)

            self.assertEqual(digest(["a", "b"]), digest(["a", "b"]), kind)
            self.assertEqual(digest(["a", "b"]), digest(["b", "a"]), kind)
            self.assertNotEqual(digest(["a", "b"]), digest(["a", "b", "c"]), kind)
            self.assertNotEqual(digest(["a", "b"]), digest(["a", "c"]), kind)

        # An option that is a GPIO required from a child counts by the child.
        def hub(child: str) -> str:
            return self.provide_digest(["a", "b"], required_from=child)

        self.assertEqual(hub("u"), hub("u"))
        self.assertNotEqual(hub("u"), hub("v"))

    @staticmethod
    def mapping_digest(first: str, second: str, kind: str) -> str:
        """The digest of a design built offline whose u1 has ports ``a`` and
        ``b``. ``pair``: u1 provides one option, a two-port bundle with its
        ``tx`` on ``first`` and its ``rx`` on ``second``. ``bundles``: the
        top circuit holds a list of two provides of different bundle types,
        each with one port named ``gpio``, the first on ``first`` and the
        second on ``second``."""
        from jitx._instantiation import instantiation
        from jitx.circuit import Circuit
        from jitx.common import GPIO
        from jitx.component import Component
        from jitx.landpattern import Landpattern, Pad
        from jitx.net import Port, Provide, provide
        from jitx.query import query
        from jitx.sample import SampleDesign
        from jitx.shapes.composites import rectangle
        from jitx.transform import IDENTITY

        class P(Pad):
            shape = rectangle(0.6, 0.4)

        class LP(Landpattern):
            p1 = P().at(-1.0, 0.0)
            p2 = P().at(0.0, 0.0)

        class Link(Port):
            tx = Port()
            rx = Port()

        class Twin(Port):
            gpio = Port()

        class MCU(Component):
            a = Port()
            b = Port()
            landpattern = LP()

            if kind == "pair":

                @provide.one_of(Link)
                def link(self, link: Link) -> list[dict[Port, Port]]:
                    return [
                        {link.tx: getattr(self, first), link.rx: getattr(self, second)}
                    ]

        class Top(Circuit):
            def __init__(self) -> None:
                self.u1 = MCU()
                if kind == "bundles":
                    u1 = self.u1
                    self.provs = [
                        Provide(GPIO).one_of(lambda g: [{g.gpio: getattr(u1, first)}]),
                        Provide(Twin).one_of(lambda t: [{t.gpio: getattr(u1, second)}]),
                    ]

        class D(SampleDesign):
            circuit = Top()

        with instantiation.activate():
            design = D()
        rd = SimpleNamespace(query=lambda kind: query(design, kind, transform=IDENTITY))
        keys = lc._Keys(rd)
        return lc._providers(rd, keys, keys.known(rd))

    def test_the_provide_digest_follows_which_port_serves_which(self) -> None:
        # The same two target ports either way round: an option is a mapping,
        # so which bundle port, and which bundle, a port serves is part of it.
        for kind in ("pair", "bundles"):
            self.assertEqual(
                self.mapping_digest("a", "b", kind),
                self.mapping_digest("a", "b", kind),
                kind,
            )
            self.assertNotEqual(
                self.mapping_digest("a", "b", kind),
                self.mapping_digest("b", "a", kind),
                kind,
            )

    def test_a_longer_selection_fails_until_accept_gives_a_reason(self) -> None:
        live = two_by_two()
        live.read(BUS)
        live.route("s1", "e2")
        live.route("s2", "e1")
        group = live.group(BUS)
        crossed = 2 * math.hypot(10.0, 1.0)
        self.assertEqual([r["end"] for r in group["starts"]], ["e2", "e1"])
        self.assertAlmostEqual(group["realized_mm"], crossed, places=3)
        self.assertAlmostEqual(group["excess_mm"], crossed - 20.0, places=3)
        self.assertEqual(group["crossings"], {"realized": 1, "least": 0})
        self.assertIs(group["met"], False)
        blank = {"bus": {**BUS["bus"], "accept": "  "}}
        self.assertIs(live.group(blank)["met"], False)
        why = {"bus": {**BUS["bus"], "accept": "keeps SDA off the clock"}}
        group = live.group(why)
        self.assertIs(group["met"], True)
        self.assertAlmostEqual(group["excess_mm"], crossed - 20.0, places=3)

    def test_a_pool_routed_with_no_reading_fails_and_still_reads_routed(
        self,
    ) -> None:
        # Routed one signal at a time, straight to the nearest pin, and the
        # ends read only afterwards: routed starts answer nothing.
        live = two_by_two()
        live.route("s1", "e1")
        live.route("s2", "e2")
        summary, full = live.check(BUS)
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual(group["read"], "none")
        self.assertIs(group["met"], False)
        self.assertAlmostEqual(group["realized_mm"], 20.0, places=3)
        self.assertIsNone(group["least_mm"])
        self.assertEqual(summary["pin_selection"]["groups"]["bus"]["open"], [])
        live.answer(s1=[], s2=[])
        self.assertEqual(live.read(BUS)["bus"]["answered_nothing"], ["s1", "s2"])
        group = live.group(BUS)
        self.assertEqual(group["read"], "partial")
        self.assertIs(group["met"], False)

    def test_each_error_fails_its_group(self) -> None:
        live = two_by_two()
        live.answer(s1=["e1"], s2=["e1"])
        live.read({"one_pin": {"starts": ["s1", "s2"], "ends": E12}})
        live.route("s1", "e1")
        groups = {
            "no_pad": {"starts": ["s1", "nope"], "ends": E12},
            "not_a_list": {"starts": "s1", "ends": E12},
            "accept_number": {"starts": ["s1"], "ends": E12, "accept": 3},
            "one_pin": {"starts": ["s1", "s2"], "ends": E12},
            "no_ends": {"starts": ["s1"]},
            "ends_empty": {"starts": ["s1"], "ends": []},
        }
        out = live.check(groups)[1]["pin_selection"]
        expected = {
            "no_pad": "nope names no placed pad",
            "not_a_list": "starts is not a list",
            "accept_number": "accept is not a string",
            "one_pin": "no one-to-one selection",
            "no_ends": "ends is not a list",
            "ends_empty": "ends is not a list",
        }
        for name, error in expected.items():
            group = out["groups"][name]
            self.assertIs(group["met"], False, name)
            self.assertTrue(any(error in e for e in group["errors"]), name)
        self.assertIs(out["met"], False)

    def test_an_open_start_or_two_pins_or_a_shared_pin_fails(self) -> None:
        live = two_by_two()
        live.read(BUS)
        live.route("s1", "e1")
        group = live.group(BUS)
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "open"])
        self.assertIs(group["met"], False)
        live.route("s1", "e2")
        group = live.group(BUS)
        self.assertTrue(any("more than one" in e for e in group["errors"]))
        live.found[lc.Route].pop()
        live.route("s2", "e1")
        group = live.group(BUS)
        self.assertTrue(any("all end at e1" in e for e in group["errors"]))
        self.assertIs(group["met"], False)

    def test_the_walk_passes_vias_and_plain_pads_and_stops_at_a_pool_pad(
        self,
    ) -> None:
        live = Live()
        live.pad("s1", 0.0, 0.0)
        live.pad("s2", 0.0, 1.0)
        live.via("v1", 5.0, 0.0)
        live.pad("c1.p.1", 5.0, 1.0)
        for n, y in ((1, 0.0), (2, 1.0), (3, 2.0)):
            live.pad(f"u1.p.{n}", 10.0, y)
        live.answer(s1=["u1.p.1", "u1.p.2"], s2=["u1.p.1", "u1.p.2"])
        groups = {"bus": {"starts": ["s1", "s2"], "ends": ["u1"]}}
        live.read(groups)
        live.route("s1", "v1")
        live.route("v1", "u1.p.1")
        # The walk stops at u1.p.1: what is routed on from it is not s1's.
        live.route("u1.p.1", "u1.p.3")
        live.route("s2", "c1.p.1")
        live.route("c1.p.1", "u1.p.2")
        group = live.group(groups)
        self.assertEqual([r["end"] for r in group["starts"]], ["u1.p.1", "u1.p.2"])
        self.assertEqual(group["errors"], [])

    def test_a_pair_walks_each_leg_to_its_own_pad(self) -> None:
        # P1 and N1 into insertion A, A's coupled end to a pair point's
        # back, its front to insertion B's coupled end, B out to P2 and N2.
        live = Live()
        live.pad("p1", 0.0, 0.0)
        live.pad("n1", 0.0, 1.0)
        live.pad("p2", 20.0, 0.0)
        live.pad("n2", 20.0, 1.0)

        def pair() -> Any:
            return SimpleNamespace(p=SimpleNamespace(), n=SimpleNamespace())

        a = live.control("ins_a", coupled=pair(), uncoupled=pair())
        mid = live.control("pp", front=pair(), back=pair())
        b = live.control("ins_b", coupled=pair(), uncoupled=pair())
        live.answer(p1=["p2"], n1=["n2"])
        groups = {"usb": {"starts": ["p1", "n1"], "ends": ["p2", "n2"]}}
        live.read(groups)
        live.route("p1", a.uncoupled.p)
        live.route("n1", a.uncoupled.n)
        live.route(a.coupled, mid.back)
        live.route(mid.front, b.coupled)
        live.route("p2", b.uncoupled.p)
        live.route("n2", b.uncoupled.n)
        group = live.group(groups, "usb")
        self.assertEqual([r["end"] for r in group["starts"]], ["p2", "n2"])
        self.assertEqual(group["errors"], [])
        self.assertIs(group["met"], True)

    def test_single_routes_walk_through_a_route_point(self) -> None:
        live = two_by_two()
        rp = live.control("rp", pad=SimpleNamespace())
        live.read(BUS)
        live.route("s1", rp.pad)
        live.route(rp.pad, "e1")
        live.route("s2", "e2")
        group = live.group(BUS)
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "e2"])
        self.assertIs(group["met"], True)

    def test_an_end_the_reading_does_not_list_fails_even_with_accept(
        self,
    ) -> None:
        live = two_by_two()
        live.answer(s1=["e1"], s2=["e2"])
        live.read(BUS)
        live.route("s1", "e2")
        live.route("s2", "e1")
        why = {"bus": {**BUS["bus"], "accept": "keeps SDA off the clock"}}
        group = live.group(why)
        self.assertTrue(
            any("s1" in e and "e2" in e and "pin_ends" in e for e in group["errors"])
        )
        self.assertIs(group["met"], False)

    def vias_in_pads(self, far_via_x: float, label: bool) -> Live:
        """s1's pad holds via v1 with no route at the pad; v1 is routed to
        v2 at (far_via_x, 0), and e1 is a 0.5 mm pad at (10, 0). s2 routes
        straight to e2."""
        live = two_by_two()
        if label:
            live.labels[id(live.obj["e1"])] = live.net("A")
        live.labels[id(live.obj["e2"])] = live.net("B")
        live.via("v1", 0.0, 0.0)
        live.via("v2", far_via_x, 0.0)
        live.read(BUS)
        live.route("v1", "v2")
        live.route("s2", "e2")
        return live

    def test_a_via_in_a_pad_joins_the_walk_to_it(self) -> None:
        full = self.vias_in_pads(10.0, label=True).check(BUS)[1]
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "e2"])
        self.assertIs(group["met"], True)
        self.assertEqual(full["stale_labels"], [])

    def test_the_summary_says_the_walk_does_not_cross_pours(self) -> None:
        cannot = two_by_two().check(BUS)[0]["cannot_measure"]
        self.assertTrue(
            any(c.startswith("pin selection") and "pour" in c for c in cannot)
        )

    def test_a_via_does_not_join_a_pad_on_a_layer_it_is_not_on(self) -> None:
        # e1 is a bottom-side pad (on INNER only here); v2 is on TOP only,
        # inside e1's outline.
        live = Live()
        live.pad("s1", 0.0, 0.0, "A")
        live.pad("s2", 0.0, 1.0, "B")
        live.pad("e1", 10.0, 0.0, "A", layers=frozenset({INNER}))
        live.pad("e2", 10.0, 1.0, "B")
        live.via("v1", 0.0, 0.0)
        live.via("v2", 10.0, 0.0, layers=frozenset({TOP}))
        live.answer(s1=E12, s2=E12)
        live.read(BUS)
        live.route("v1", "v2")
        live.route("s2", "e2")
        group = live.group(BUS)
        self.assertEqual([r["end"] for r in group["starts"]], ["open", "e2"])

    def test_two_stacked_vias_with_no_route_between_join(self) -> None:
        # va's copper ends at x = 9.65, 0.1 short of e1 (from 9.75); vb at
        # 9.75 overlaps va (centres 0.25 apart, radii 0.15) and e1.
        live = two_by_two()
        live.labels[id(live.obj["e1"])] = live.net("A")
        live.labels[id(live.obj["e2"])] = live.net("B")
        live.via("va", 9.5, 0.0)
        live.via("vb", 9.75, 0.0)
        live.read(BUS)
        live.route("s1", "va")
        live.route("s2", "e2")
        group = live.group(BUS)
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "e2"])

    def test_a_via_joins_a_pad_within_the_end_tolerance_only(self) -> None:
        # e1's copper ends at x = 10.25 and v2's radius is 0.15: a gap of
        # 0.01 mm is within the 0.02 mm end tolerance, 0.03 mm is past it.
        within = self.vias_in_pads(10.25 + 0.15 + 0.01, label=True).group(BUS)
        self.assertEqual([r["end"] for r in within["starts"]], ["e1", "e2"])
        past = self.vias_in_pads(10.25 + 0.15 + 0.03, label=True).group(BUS)
        self.assertEqual([r["end"] for r in past["starts"]], ["open", "e2"])

    def test_a_pad_or_via_with_no_shape_joins_nothing(self) -> None:
        live = two_by_two()
        live.pad("c9.p.1", 5.0, 0.0, shape=ShapelyPolygon())
        live.via("v9", 5.0, 1.0, shape=ShapelyPolygon())
        live.read(BUS)
        live.route("s1", "e1")
        live.route("s2", "e2")
        group = live.group(BUS)
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "e2"])

    def test_a_via_in_an_unlabelled_pad_joins_it_and_lists_the_label(
        self,
    ) -> None:
        full = self.vias_in_pads(10.0, label=False).check(BUS)[1]
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual([r["end"] for r in group["starts"]], ["e1", "e2"])
        self.assertEqual(full["stale_labels"], ["e1"])

    def test_a_via_beside_a_pad_joins_nothing(self) -> None:
        # e1's copper ends at x = 10.25; a 0.3 mm via at x = 10.6 ends at
        # 10.45, 0.2 mm away, far past the end tolerance.
        full = self.vias_in_pads(10.6, label=True).check(BUS)[1]
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual([r["end"] for r in group["starts"]], ["open", "e2"])

    def test_a_start_that_loses_its_position_fails_its_group_only(self) -> None:
        live = two_by_two()
        live.pad("s3", 0.0, 5.0)
        live.pad("e3", 10.0, 5.0)
        live.answers["s3"] = [live.obj["e3"]]
        groups = {**BUS, "other": {"starts": ["s3"], "ends": ["e3"]}}
        live.read(groups)
        live.route("s3", "e3")
        live.unplace("s1")
        summary, full = live.check(groups)
        bus = full["pin_selection"]["groups"]["bus"]
        self.assertTrue(any("s1 names no placed pad" in e for e in bus["errors"]))
        self.assertIs(bus["met"], False)
        self.assertIs(full["pin_selection"]["groups"]["other"]["met"], True)
        self.assertIn("connectivity", summary)

    def test_a_realized_pad_whose_label_is_not_the_signal_net_is_listed(
        self,
    ) -> None:
        # e1 carries no net label (the capture's), s1 carries A; e2 is
        # labelled B, as s2 is.
        live = two_by_two()
        live.labels[id(live.obj["e2"])] = live.net("B")
        live.read(BUS)
        live.route("s1", "e1")
        live.route("s2", "e2")
        summary, full = live.check(BUS)
        self.assertEqual(full["stale_labels"], ["e1"])
        self.assertEqual(summary["stale_labels"], ["e1"])

    def test_without_route_ends_the_pool_is_not_measurable(self) -> None:
        live = two_by_two(route_ends=False)
        live.route("s1", "e1")
        live.route("s2", "e2")
        summary, full = live.check(BUS)
        group = full["pin_selection"]["groups"]["bus"]
        self.assertEqual(group["read"], "unavailable")
        self.assertIsNone(group["met"])
        self.assertIsNone(summary["pin_selection"]["met"])
        self.assertTrue(
            any("pin selection" in c and "bus" in c for c in summary["cannot_measure"])
        )


class PadExitsInRun(InScratch):
    def test_checks_json_carries_the_failing_exit_and_the_accept(self) -> None:
        # The layout of PadExits: u1's lead pads at ROW, and BETWEEN from
        # u1.out to a via, read by `run` from its config.
        live = Live()
        live.board.labels = {VDD: "VDD", GND: "GND"}
        for n, x in enumerate(ROW):
            key, net = ("u1.out", VDD) if x == 11.27 else (f"u1.p{n}", GND)
            live.pad(key, x, 0.0, shape=lead_box(x))
            live.board.nodes[-1].owner = "u1"
            live.board.nodes[-1].nets = {net}
        live.via("v1", 11.9, 3.0)
        live.board.nodes[-1].nets = {VDD}
        live.board.edges.append(lc._Edge(1, 3, VDD, TOP, "r0", 3.63, 0.2, BETWEEN))

        def checked(config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
            with patch.object(lc, "_Model", lambda rd: live.board):
                summary = lc.run(live.rd, config)
            full = json.loads((Path.cwd() / lc.OUT_DIR / "checks.json").read_text())
            return summary["pad_exits"], full["pad_exits"]

        summary, full = checked({})
        self.assertIs(full["met"], False)
        self.assertIs(summary["met"], False)
        self.assertEqual([e["pad"] for e in full["toward_neighbour"]], ["u1.out"])
        self.assertEqual([e["toward"] for e in summary["toward_neighbour"]], ["u1.p2"])
        accept = {"pad_exits": {"accept": {"u1.out": "the pair breaks out here"}}}
        summary, full = checked(accept)
        self.assertIs(full["met"], True)
        self.assertEqual(full["toward_neighbour"], [])
        self.assertEqual(summary["accepted"], ["u1.out"])


def _to_board(
    p: tuple[float, float], origin: tuple[float, float], deg: float
) -> tuple[float, float]:
    """A point given in a control point's frame (origin ``origin``, +x at
    ``deg`` degrees), in board coordinates."""
    a = math.radians(deg)
    return (
        origin[0] + p[0] * math.cos(a) - p[1] * math.sin(a),
        origin[1] + p[0] * math.sin(a) + p[1] * math.cos(a),
    )


Pt = tuple[float, float]


def _route(
    source: object,
    destination: object,
    shapes: list[list[Pt]] | list[Any],
    routed: bool | None = True,
) -> tuple[Any, Any]:
    """A route as `rd.query(Route)` yields it: (its tree trace, the route).
    Each entry of ``shapes`` is a centreline's points, or a jitx shape."""
    from jitx.shapes import Shape
    from jitx.shapes.primitive import ArcPolyline
    from jitx.transform import IDENTITY

    built = [
        x if isinstance(x, Shape) else Shape(ArcPolyline(0.1, x), IDENTITY)
        for x in shapes
    ]
    status = None if routed is None else SimpleNamespace(routed=routed)
    route = SimpleNamespace(
        source=source,
        destination=destination,
        status=status,
        traces=[SimpleNamespace(shapes=built)],
    )
    return SimpleNamespace(transform=IDENTITY, path=["route"]), route


class PairSides(unittest.TestCase):
    """`pair_sides` on legs whose crossing is known by construction.

    The states are the rule this check is built to: with ``s`` the distance
    between the two insertion ends, the copper decides the sides only when
    each leg's far end lies behind both insertion ends along the
    insertion's axis by at least ``s`` and neither far end is closer than
    ``s`` to the other leg's straight connection (far end to insertion end);
    otherwise ``undetermined``. Inside that, ``swapped`` when the two
    straight connections intersect and ``sides_right`` when they do not.
    A leg with no route or not routed is ``legs_missing``.

    Unless a test says otherwise the insertion is at (1.2, 0) at 0 degrees,
    its p and n ends 0.1 either side of the axis and 0.05 behind the
    origin, so ``s`` is 0.2, and the pads are at (0, 0.5) and (0, -0.5).
    """

    ORIGIN = (1.2, 0.0)
    UP, DOWN = (1.15, 0.1), (1.15, -0.1)
    P_PAD, N_PAD = (0.0, 0.5), (0.0, -0.5)

    def row(
        self,
        p_shapes: list[list[Pt]] | list[Any] | None,
        n_shapes: list[list[Pt]] | list[Any] | None,
        origin: Pt = ORIGIN,
        deg: float = 0.0,
        p_routed: bool | None = True,
        n_routed: bool | None = True,
        placement: Any = None,
    ) -> dict[str, Any]:
        from jitx.transform import IDENTITY, Transform

        p_end, n_end, pad = object(), object(), object()
        cp = SimpleNamespace(
            transform=placement or Transform(origin, deg),
            uncoupled=SimpleNamespace(p=p_end, n=n_end),
        )
        routes = []
        if p_shapes is not None:
            routes.append(_route(p_end, pad, p_shapes, p_routed))
        if n_shapes is not None:
            routes.append(_route(pad, n_end, n_shapes, n_routed))
        trace = SimpleNamespace(transform=IDENTITY, path=["ins"])
        return lc._pair_row("ins", trace, cp, routes, {id(pad): "pad"})

    def state(self, *args: Any, **kw: Any) -> str:
        return str(self.row(*args, **kw)["state"])

    def test_straight_connections_cross(self) -> None:
        # P's pad above the axis ends below it, N's the other way: the two
        # segments cross at the axis. With the insertion ends exchanged
        # each leg stays on its own side.
        self.assertEqual(
            self.state([[self.P_PAD, self.DOWN]], [[self.N_PAD, self.UP]]), "swapped"
        )
        self.assertEqual(
            self.state([[self.P_PAD, self.UP]], [[self.N_PAD, self.DOWN]]),
            "sides_right",
        )

    def test_both_pads_on_one_side_of_the_axis(self) -> None:
        # Both pads above the axis. From (0, 0.5) to (1.45, -1.6) and from
        # (0, -0.5) to (1.45, -1.4), the segments meet at x = 1.21, inside
        # both: crossed. With the ends exchanged they would meet at
        # x = 1.81, past the ends at 1.45: not crossed.
        o = (1.5, -1.5)
        up, down = (1.45, -1.4), (1.45, -1.6)
        self.assertEqual(
            self.state([[self.P_PAD, down]], [[self.N_PAD, up]], origin=o), "swapped"
        )
        self.assertEqual(
            self.state([[self.P_PAD, up]], [[self.N_PAD, down]], origin=o),
            "sides_right",
        )

    def test_rotated_insertion(self) -> None:
        # Built in the insertion's frame (pads at local (-1, 0.8) and
        # (-1, 0.2)), then turned 30 degrees about it.
        o, deg = (3.0, 2.0), 30.0
        hi, lo = _to_board((-1.0, 0.8), o, deg), _to_board((-1.0, 0.2), o, deg)
        up, down = _to_board((-0.05, 0.1), o, deg), _to_board((-0.05, -0.1), o, deg)
        self.assertEqual(
            self.state([[hi, up]], [[lo, down]], origin=o, deg=deg), "sides_right"
        )
        self.assertEqual(
            self.state([[hi, down]], [[lo, up]], origin=o, deg=deg), "swapped"
        )

    def test_mirrored_insertion(self) -> None:
        # The same frame geometry as the rotated case, placed with a
        # mirror as a circuit on the bottom side is. A mirror keeps
        # straight segments straight and keeps whether two of them cross.
        from jitx.transform import Transform

        place = Transform((3.0, 2.0), 30.0, (-1, 1))

        def at(p: Pt) -> Pt:
            x, y = place * p
            return (float(x), float(y))

        hi, lo = at((-1.0, 0.8)), at((-1.0, 0.2))
        up, down = at((-0.05, 0.1)), at((-0.05, -0.1))
        self.assertEqual(
            self.state([[hi, up]], [[lo, down]], placement=place), "sides_right"
        )
        self.assertEqual(
            self.state([[hi, down]], [[lo, up]], placement=place), "swapped"
        )

    def test_insertion_ends_that_coincide(self) -> None:
        # Both legs end at one point: there are no two sides to compare.
        end = (1.15, 0.0)
        row = self.row([[self.P_PAD, end]], [[self.N_PAD, end]])
        self.assertEqual(row["state"], "undetermined")
        self.assertIn("coincide", row["reason"])

    def test_a_leg_in_two_shapes(self) -> None:
        # Crossed: P runs (0, 0.5) to (0.5, 0.5), then on to the lower end.
        # Its free ends are (0, 0.5) and (1.15, -0.1); the joint at
        # (0.5, 0.5) ends two shapes.
        p_leg = [[self.P_PAD, (0.5, 0.5)], [(0.5, 0.5), self.DOWN]]
        row = self.row(p_leg, [[self.N_PAD, self.UP]])
        self.assertEqual(row["state"], "swapped")
        # In the insertion's frame: pad at (-1.2, 0.5), end at (-0.05, -0.1).
        self.assertEqual(row["p"]["far"], [-1.2, 0.5])
        self.assertEqual(row["p"]["at_insertion"], [-0.05, -0.1])
        self.assertEqual(row["p"]["far_endpoint"], "pad")

    def test_a_leg_with_three_free_ends(self) -> None:
        stub = [
            [self.P_PAD, (0.5, 0.5)],
            [(0.5, 0.5), self.UP],
            [(0.5, 0.5), (0.5, 1.0)],
        ]
        row = self.row(stub, [[self.N_PAD, self.DOWN]])
        self.assertEqual(row["state"], "undetermined")
        self.assertIn("3 free ends", row["reason"])

    def test_a_leg_with_a_polygon(self) -> None:
        from jitx.shapes import Shape
        from jitx.shapes.primitive import ArcPolyline, Polygon
        from jitx.transform import IDENTITY

        p_leg = [
            Shape(Polygon([(0.0, 0.4), (0.1, 0.4), (0.1, 0.6)]), IDENTITY),
            Shape(ArcPolyline(0.1, [(0.1, 0.5), self.UP]), IDENTITY),
        ]
        row = self.row(p_leg, [[self.N_PAD, self.DOWN]])
        self.assertEqual(row["state"], "undetermined")
        self.assertIn("not centreline copper", row["reason"])

    def test_pads_in_front_of_the_insertion(self) -> None:
        # Insertion at the origin; pads at (1, 1) and (1, 0.5), ahead of it.
        o = (0.0, 0.0)
        p_leg = [[(1.0, 1.0), (-0.5, 1.0), (-0.5, -0.1), (-0.05, -0.1)]]
        n_leg = [[(1.0, 0.5), (-0.2, 0.5), (-0.2, 0.1), (-0.05, 0.1)]]
        row = self.row(p_leg, n_leg, origin=o)
        self.assertEqual(row["state"], "undetermined")
        self.assertIn("not behind", row["reason"])

    def test_pads_in_line_behind_the_insertion(self) -> None:
        # Pads at (-1, 0.002) and (-2, 0): either pairing routes uncrossed.
        o = (0.0, 0.0)
        row = self.row(
            [[(-1.0, 0.002), (-0.05, -0.1)]], [[(-2.0, 0.0), (-0.05, 0.1)]], origin=o
        )
        self.assertEqual(row["state"], "undetermined")

    def test_a_far_end_near_the_other_legs_connection(self) -> None:
        # N runs from (-2, -0.5) to (-0.05, -0.1); at x = -1 it is at
        # y = -0.295, 0.045 from P's pad at (-1, -0.25), less than s = 0.2.
        o = (0.0, 0.0)
        row = self.row(
            [[(-1.0, -0.25), (-0.05, 0.1)]], [[(-2.0, -0.5), (-0.05, -0.1)]], origin=o
        )
        self.assertEqual(row["state"], "undetermined")
        self.assertIn("straight connection", row["reason"])

    def test_leg_direction_does_not_matter(self) -> None:
        self.assertEqual(
            self.state([[self.DOWN, self.P_PAD]], [[self.UP, self.N_PAD]]), "swapped"
        )

    def test_a_missing_leg(self) -> None:
        row = self.row([[self.P_PAD, self.UP]], None)
        self.assertEqual(row["state"], "legs_missing")
        self.assertIn("n end", row["reason"])

    def test_route_status(self) -> None:
        not_routed = self.row(
            [[self.P_PAD, self.UP]], [[self.N_PAD, self.DOWN]], n_routed=False
        )
        self.assertEqual(not_routed["state"], "legs_missing")
        self.assertIn("n leg is not routed", not_routed["reason"])
        unreported = self.row(
            [[self.P_PAD, self.UP]], [[self.N_PAD, self.DOWN]], p_routed=None
        )
        self.assertEqual(unreported["state"], "undetermined")
        self.assertIn("not reported yet", unreported["reason"])

    def test_an_insertion_with_no_transform(self) -> None:
        # Two insertions, the first unplaced: it reads undetermined and the
        # second, crossed by construction, still gets its verdict.
        from jitx.controlpoint import PairInsertion
        from jitx.transform import IDENTITY, Transform

        def ins(transform: Any, name: str) -> tuple[Any, Any]:
            cp = SimpleNamespace(
                transform=transform,
                uncoupled=SimpleNamespace(p=object(), n=object()),
            )
            return SimpleNamespace(transform=IDENTITY, path=[name]), cp

        lost, good = ins(None, "lost"), ins(Transform(self.ORIGIN, 0.0), "good")
        u = good[1].uncoupled
        routes = [
            _route(u.p, object(), [[self.P_PAD, self.DOWN]]),
            _route(u.n, object(), [[self.N_PAD, self.UP]]),
        ]
        rd = SimpleNamespace(
            query=lambda kind: {PairInsertion: [lost, good], lc.Route: routes}.get(
                kind, []
            )
        )
        rows = {r["insertion"]: r for r in lc.pair_sides(rd)["insertions"]}
        self.assertEqual(rows["lost"]["state"], "undetermined")
        self.assertEqual(rows["good"]["state"], "swapped")


if __name__ == "__main__":
    unittest.main()
