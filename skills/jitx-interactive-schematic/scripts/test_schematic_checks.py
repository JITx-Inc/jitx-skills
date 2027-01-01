"""Tests for the pure checks and placement arithmetic in the schematic scripts.

They need no JITX session: each test hands a function plain data, the shape
``schematic_report.read`` writes to ``state.json``.

The expected values come from the rules the functions' docstrings state.
Positions are in grid units on the page, y up. A two-pin symbol in the
placement tests has its pin ends at (0, 2) and (0, -2) in its own frame, the
way a vertical resistor is drawn.
"""

from __future__ import annotations

import runpy
import unittest
from pathlib import Path

HERE = Path(__file__).parent
REPORT = runpy.run_path(str(HERE / "schematic_report.py"))
ALIGN = runpy.run_path(str(HERE / "schematic_align.py"))
PACK = runpy.run_path(str(HERE / "schematic_pack.py"))


def sym(ref, sheet, nets, path=None, unit=0):
    return {"ref": ref, "path": path or f"top.{ref}", "unit": unit, "sheet": sheet, "pin_nets": nets}


class SupportOffSheet(unittest.TestCase):
    def listed(self, symbols):
        return [p["ref"] for p in REPORT["support_off_sheet"](symbols)]

    def test_cases(self):
        cases = [
            # A decoupling capacitor on its IC's sheet is fine; one on
            # another sheet is listed.
            ("cap with its IC", [sym("U1", 0, ["V3V3", "GND"]), sym("C1", 0, ["V3V3", "GND"])], []),
            ("cap away from its IC", [sym("U1", 0, ["V3V3", "GND"]), sym("C1", 1, ["V3V3", "GND"])], ["C1"]),
            # Of a split IC, the part belongs with the unit that has a pin on
            # its net, not with any unit.
            (
                "cap away from the unit with its rail",
                [
                    sym("U1", 0, ["VCCINT", "GND"], unit=0),
                    sym("U1", 1, ["IO0"], unit=1),
                    sym("C1", 1, ["VCCINT", "GND"]),
                ],
                ["C1"],
            ),
            (
                "cap with the unit that has its rail",
                [
                    sym("U1", 0, ["IO0"], unit=0),
                    sym("U1", 1, ["VCCINT", "GND"], unit=1),
                    sym("C1", 1, ["VCCINT", "GND"]),
                ],
                [],
            ),
            # A resistor that only reaches a connector on its own sheet
            # serves the connector, even when its circuit holds an IC.
            (
                "LED resistor at the jack",
                [
                    sym("U2", 0, ["LED1", "V3V3"], path="top.phy.U2"),
                    sym("J1", 1, ["LED1.a", "LED1"]),
                    sym("R7", 1, ["LED1.a", "V3V3"], path="top.phy.R7"),
                ],
                [],
            ),
        ]
        for name, symbols, expected in cases:
            with self.subTest(name):
                self.assertEqual(self.listed(symbols), expected)


class GroundNotBelow(unittest.TestCase):
    def test_cases(self):
        def part(ref, pins, nets=("V3V3", "GND")):
            return {"ref": ref, "sheet": 0, "pins": pins, "pin_nets": list(nets)}

        cases = [
            ("cap, ground below", part("C1", [[0, 2], [0, -2]]), []),
            ("cap, ground above", part("C1", [[0, -2], [0, 2]]), ["C1"]),
            ("cap lying level", part("C1", [[-2, 0], [2, 0]]), ["C1"]),
            ("resistor on a level stub", part("R1", [[-2, 0], [2, 0]]), []),
            ("resistor, ground above", part("R1", [[0, -2], [0, 2]]), ["R1"]),
            ("cap between two rails", part("C1", [[0, -2], [0, 2]], ("V3V3", "V1V2")), []),
        ]
        for name, symbol, expected in cases:
            with self.subTest(name):
                self.assertEqual([p["ref"] for p in REPORT["ground_not_below"]([symbol])], expected)


class SupportMap(unittest.TestCase):
    def test_crystal_goes_with_the_unit_on_its_net(self):
        symbols = [
            sym("U2", 0, ["V3V3", "GND"], unit=0),
            sym("U2", 1, ["XI", "XO", "RXD0"], unit=1),
            sym("X1", 0, ["XI", "XO", "GND"]),
            sym("R8", 0, ["RXD0", "V3V3"]),
            sym("C20", 0, ["V3V3", "GND"]),
        ]
        # XI and RXD0 reach two pins and V3V3 three; with a fanout of 2,
        # V3V3 is a rail, so C20 is not listed and R8 maps through RXD0.
        self.assertEqual(REPORT["support_map"](symbols, fanout=2), {"X1": ["U2/1"], "R8": ["U2/1"]})


class Crossings(unittest.TestCase):
    def test_cases(self):
        def wire(net, pts, sheet=0):
            return {"net": net, "sheet": sheet, "points": pts}

        cases = [
            ("two nets cross", [wire("A", [(0, 0), (4, 0)]), wire("B", [(2, -2), (2, 2)])], [[2, 0]]),
            ("one net crosses itself", [wire("A", [(0, 0), (4, 0)]), wire("A", [(2, -2), (2, 2)])], []),
            ("a T meets at an end", [wire("A", [(0, 0), (4, 0)]), wire("B", [(2, 0), (2, 2)])], []),
            ("on different sheets", [wire("A", [(0, 0), (4, 0)]), wire("B", [(2, -2), (2, 2)], sheet=1)], []),
        ]
        for name, wires, expected in cases:
            with self.subTest(name):
                self.assertEqual([c["at"] for c in REPORT["crossings"](wires)], expected)


class LabelClash(unittest.TestCase):
    def test_cases(self):
        def label(net, at, rotation=0):
            return {"kind": "label", "net": net, "sheet": 0, "at": at, "rotation": rotation}

        body = {"ref": "U1", "sheet": 0, "body": [10, -5, 20, 5]}
        # "V3V3" is 0.4 + 4 * 0.62 = 2.88 long, 0.8 tall.
        cases = [
            ("apart", [label("V3V3", [0, 0]), label("GND", [0, 3])], [], []),
            ("text over text", [label("V3V3", [0, 0]), label("GND", [2, 0])], [], ["V3V3", "GND"]),
            ("text into a body", [label("V3V3", [8, 0])], [body], ["V3V3"]),
            ("text stops short of a body", [label("V3V3", [6, 0])], [body], []),
        ]
        for name, labels, symbols, expected in cases:
            with self.subTest(name):
                self.assertEqual([c["net"] for c in REPORT["label_clash"](labels, symbols)], expected)


class TextClash(unittest.TestCase):
    def test_cases(self):
        def part(ref, body, texts):
            return {"ref": ref, "unit": 0, "sheet": 0, "body": body, "texts": texts}

        def text(box, kind="ref"):
            return {"kind": kind, "text": "R1", "box": box}

        frame = {0: (0, 0, 100, 100)}
        wire = {"net": "N1", "sheet": 0, "points": [[0, 11], [40, 11]]}
        cases = [
            ("clear", [part("R1", [10, 0, 12, 4], [text([13, 1, 15, 2])])], [], []),
            ("over a body", [part("R1", [10, 0, 12, 4], [text([13, 1, 15, 2])]), part("C1", [14, 0, 16, 4], [])], [], [["C1"]]),
            ("over a wire", [part("R1", [10, 5, 12, 9], [text([13, 10, 15, 12])])], [wire], [["wire N1"]]),
            ("past the frame", [part("R1", [96, 0, 98, 4], [text([99, 1, 101, 2])])], [], [["frame"]]),
            ("pin names are not checked", [part("U1", [10, 0, 30, 20], [text([20, 10, 22, 11], "text")]), part("C1", [21, 9, 23, 12], [])], [], []),
        ]
        for name, symbols, wires, expected in cases:
            with self.subTest(name):
                self.assertEqual([c["over"] for c in REPORT["text_clash"](symbols, [], wires, frame)], expected)

    def test_text_box_anchors(self):
        class Shift:
            def __mul__(self, p):
                return (p[0] + 10, p[1] + 20)

        # "AB" at size 1 is 2 * 0.62 = 1.24 wide, 1 tall.
        self.assertEqual(REPORT["text_box"](Shift(), "AB", 1, "W"), (10, 19.5, 11.24, 20.5))
        self.assertEqual(REPORT["text_box"](Shift(), "AB", 1, "S"), (9.38, 20, 10.62, 21))
        self.assertIsNone(REPORT["text_box"](Shift(), "", 1, "C"))


def wire(net, points, ends=(None, None), sheet=0):
    return {"net": net, "sheet": sheet, "points": [list(p) for p in points], "ends": list(ends)}


class Lattice(unittest.TestCase):
    def test_straight_grid_is_lattice(self):
        # Two straight horizontal pin wires crossed by two straight drops.
        wires = [
            wire("A", [(0, 10), (20, 10)]),
            wire("B", [(0, 12), (20, 12)]),
            wire("C", [(5, 0), (5, 20)]),
            wire("D", [(8, 0), (8, 20)]),
        ]
        cross = REPORT["crossings"](wires)
        self.assertEqual(len(cross), 4)
        self.assertEqual(REPORT["tangled"](cross), [])

    def test_crossing_by_a_bend_is_tangled(self):
        wires = [wire("A", [(0, 10), (20, 10)]), wire("C", [(5, 0), (5, 11), (9, 11)])]
        self.assertEqual(len(REPORT["tangled"](REPORT["crossings"](wires))), 1)


class WireShapes(unittest.TestCase):
    def test_tiny_jog(self):
        jog = wire("SW", [(0, 0), (5, 0), (5, 1), (10, 1)])
        bend = wire("CB", [(0, 0), (5, 0), (5, 6), (10, 6)])
        self.assertEqual([j["net"] for j in REPORT["tiny_jogs"]([jog, bend])], ["SW"])

    def test_ground_run(self):
        stairs = wire("GND", [(0, 10), (0, 6), (8, 6), (8, 0)])
        drop = wire("GND", [(0, 10), (0, 0)])
        self.assertEqual(len(REPORT["ground_runs"]([stairs, drop])), 1)

    def test_heavy_wire(self):
        pins = [wire("PVDD", [(40, 20), (40, 10)], ("U4.p[0]", None)), wire("PVDD", [(42, 20), (42, 10)], ("U4.p[1]", None))]
        row = [wire("PVDD", [(0, 10), (42, 10)], ("C1.p[0]", "C2.p[0]"))]
        self.assertEqual(len(REPORT["heavy_wires"](pins + row)), 1)
        self.assertEqual(REPORT["heavy_wires"](pins), [])

    def test_bent_label_wire(self):
        label = {"net": "VBUS", "sheet": 0, "at": [10, 1], "kind": "label"}
        bent = wire("VBUS", [(0, 0), (5, 0), (5, 1), (10, 1)], ("J1.p[0]", None))
        self.assertEqual(len(REPORT["bent_label_wires"]([bent], [label])), 1)

    def test_label_near_wire(self):
        label = {"net": "GND", "sheet": 0, "at": [10, 2], "kind": "net_symbol"}
        bus = wire("GND", [(0, 0), (20, 0)], ("C1.p[1]", "C2.p[1]"))
        stub = wire("GND", [(10, 5), (10, 4)], ("C3.p[1]", None))
        self.assertEqual(len(REPORT["labels_near_wires"]([bus], [label])), 1)
        self.assertEqual(REPORT["labels_near_wires"]([stub], [label]), [])


class SupportFar(unittest.TestCase):
    def test_distance_to_the_unit_it_serves(self):
        def part(ref, body, nets, unit=0):
            return {"ref": ref, "path": f"top.{ref}", "unit": unit, "sheet": 0, "body": body, "pin_nets": nets}

        u = part("U2", [0, 0, 10, 20], ["XI", "V3V3"])
        near = part("X1", [12, 0, 14, 2], ["XI", "GND"])
        far = part("X1", [50, 0, 52, 2], ["XI", "GND"])
        self.assertEqual(REPORT["support_far"]([u, near]), [])
        self.assertEqual([p["ref"] for p in REPORT["support_far"]([u, far])], ["X1"])


class Composition(unittest.TestCase):
    # Frame 0..200 x 0..100. Rows: groups (path, box), tight pairs, then
    # the sheet_balance entry's (offset sum over 0.2, unaligned groups), or
    # None when the sheet is not listed.
    def test_cases(self):
        sheets = [{"index": 0, "frame": [0, 0, 200, 100]}]
        cases = [
            ("centred, tops lined up", [("a", [40, 30, 90, 70]), ("b", [110, 40, 160, 70])], [], None),
            ("two groups 2 apart", [("a", [40, 30, 99, 70]), ("b", [101, 30, 160, 70])], [["a", "b"]], None),
            ("all in one corner", [("a", [0, 0, 40, 30]), ("b", [50, 0, 90, 30])], [], (True, [])),
            ("one group lines up with nothing", [("a", [40, 30, 90, 70]), ("b", [113, 13, 163, 53])], [], (False, ["a", "b"])),
        ]
        for name, boxes, tight, listed in cases:
            groups = [{"path": p, "sheet": 0, "top": True, "box": b} for p, b in boxes]
            with self.subTest(name):
                self.assertEqual([t["groups"] for t in REPORT["tight_gaps"](groups)], tight)
                got = REPORT["sheet_balance"](groups, sheets)
                if listed is None:
                    self.assertEqual(got, [])
                else:
                    self.assertEqual((sum(got[0]["offset"]) > 0.2, got[0]["unaligned"]), listed)


class SameSheetLabels(unittest.TestCase):
    def test_cases(self):
        def label(net, sheet):
            return {"kind": "label", "net": net, "sheet": sheet}

        labels = [
            label("FB", 0), label("FB", 0),            # signal, one sheet: listed
            label("LED1.c", 2), label("LED1.c", 3),    # crosses sheets
            label("V3V3", 0), label("V3V3", 0),        # rail
            label("GND", 0), label("GND", 0),          # ground
            label("CT[1]", 0),                         # one label only
        ]
        self.assertEqual([x["net"] for x in REPORT["same_sheet_labels"](labels)], ["FB"])


class FourWay(unittest.TestCase):
    def test_cases(self):
        cases = [
            ("T junction", [[(0, 0), (4, 0)], [(2, 0), (2, 3)]], []),
            ("two wires end at a cross", [[(0, 0), (4, 0)], [(2, -2), (2, 2)]], []),
            ("four wire ends at one point", [[(0, 0), (2, 0)], [(2, 0), (4, 0)], [(2, 0), (2, 2)], [(2, 0), (2, -2)]], [(2, 0)]),
            ("two ends on a wire passing through", [[(0, 0), (4, 0)], [(2, 0), (2, 2)], [(2, 0), (2, -2)]], [(2, 0)]),
        ]
        for name, wires, expected in cases:
            with self.subTest(name):
                self.assertEqual(REPORT["four_way"](wires), expected)


class StubPlace(unittest.TestCase):
    def test_first_pin_lands_on_the_stub_end(self):
        ends = ((0, 2), (0, -2))
        for out in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
            with self.subTest(out=out):
                (x, y), angle = ALIGN["stub_place"]((10, 20), out, ends, 3)
                near = ALIGN["turn"](ends[0], angle)
                far = ALIGN["turn"](ends[1], angle)
                self.assertEqual((x + near[0], y + near[1]), (10 + 3 * out[0], 20 + 3 * out[1]))
                # The far pin points away from the IC, along the stub.
                self.assertEqual((far[0] - near[0], far[1] - near[1]), (4 * out[0], 4 * out[1]))


class DecapRows(unittest.TestCase):
    def test_upright_puts_the_first_pin_on_top(self):
        for ends in [((0, 2), (0, -2)), ((0, -2), (0, 2)), ((2, 0), (-2, 0)), ((-2, 0), (2, 0))]:
            with self.subTest(ends=ends):
                angle = ALIGN["upright"](ends)
                top, bottom = ALIGN["turn"](ends[0], angle), ALIGN["turn"](ends[1], angle)
                self.assertEqual(top[0], bottom[0])
                self.assertGreater(top[1], bottom[1])

    def test_rows(self):
        self.assertEqual(
            ALIGN["rows"]((10, 50), [2, 1], 6, 12),
            [[(10, 50), (16, 50)], [(10, 38)]],
        )


class Columns(unittest.TestCase):
    def test_close_parts_go_to_new_columns(self):
        self.assertEqual(ALIGN["columns"]([0, 3, 6], 3), [0, 0, 0])
        self.assertEqual(ALIGN["columns"]([0, 2, 4, 6], 3), [0, 1, 0, 1])
        self.assertEqual(ALIGN["columns"]([5, 5, 5], 3), [0, 1, 2])


class Stairs(unittest.TestCase):
    # Rows: pin heights, pull-up or not, then the columns and row heights
    # worked out by hand from stairs' docstring with lift 4.
    def test_cases(self):
        cases = [
            # Pull-ups: the top pin takes the nearest column, all stand in
            # one row 4 above the top pin.
            ("pull-ups", [10, 8, 6], [True] * 3, [0, 1, 2], [14, 14, 14]),
            # Pull-downs: the bottom pin takes the nearest column.
            ("pull-downs", [10, 8], [False] * 2, [1, 0], [4, 4]),
            # A pull-down just above two pull-ups: pull-ups first would cross
            # its wire twice, pull-down first once (at the pin 2), so the
            # pull-down takes the nearest column.
            ("mixed", [0, 2, 4], [True, True, False], [2, 1, 0], [6, 6, 0]),
        ]
        for name, ys, ups, cols, rows in cases:
            with self.subTest(name):
                self.assertEqual(ALIGN["stairs"](ys, ups, 4), (cols, rows))


class Stubs(unittest.TestCase):
    def test_parts_past_every_part_of_the_other_kind(self):
        # The board's case: pull-downs on the two top pins, pull-ups below
        # them, pull-downs again at the bottom.
        ys = [20, 18, 16, 14, 4, 2]
        ups = [False, False, True, True, False, False]
        self.assertEqual(ALIGN["stubs"](ys, ups), [True, True, False, False, False, False])
        # A pull-up below two pull-downs: each kind is past the other, so
        # the kind with fewer parts goes on stubs.
        self.assertEqual(ALIGN["stubs"]([12, 10, 2], [False, False, True]), [False, False, True])
        # One kind only: no stubs.
        self.assertEqual(ALIGN["stubs"]([10, 8], [True, True]), [False, False])


class SinceLast(unittest.TestCase):
    def test_counts_that_rose_and_fell(self):
        old = {"crossings": [1, 2], "four_way": [1], "label_balance": {"a": 1}}
        new = {"crossings": [1, 2, 3], "four_way": [], "label_balance": {"a": 2}}
        self.assertEqual(
            REPORT["count_changes"](old, new),
            {"worse": {"crossings": [2, 3]}, "better": {"four_way": [1, 0]}},
        )


class SparseSheets(unittest.TestCase):
    def test_small_drawing_on_a_large_frame(self):
        sheets = [{"index": 0, "frame": [0, 0, 200, 100]}, {"index": 1, "frame": [0, 0, 200, 100]}]
        groups = [
            {"path": "a", "sheet": 0, "top": True, "box": [80, 40, 120, 60]},   # 4% of the frame
            {"path": "b", "sheet": 1, "top": True, "box": [20, 10, 180, 90]},   # 64%
        ]
        self.assertEqual([s["sheet"] for s in REPORT["sparse_sheets"](groups, sheets)], [0])


class LayoutCost(unittest.TestCase):
    def test_terms(self):
        def part(ref, sheet, body):
            return {"ref": ref, "unit": 0, "sheet": sheet, "body": body}

        state = {
            "grid_mm": 1.27,
            "sheets": [{"index": 0, "frame": [0, 0, 100, 50]}, {"index": 1, "frame": [0, 0, 100, 50]}],
            "groups": [{"path": "a", "sheet": 0, "top": True, "box": [0, 0, 50, 50]}],
            "symbols": [
                part("R1", 0, [9, 9, 11, 11]),
                part("R2", 0, [19, 9, 21, 11]),    # lines up with R1 across
                part("R3", 0, [33, 33, 35, 35]),   # lines up with nothing
                part("R4", 1, [99, 9, 103, 11]),   # past the frame, and alone on its sheet
            ],
            "labels": [
                {"net": "A", "sheet": 0, "kind": "label"},
                {"net": "A", "sheet": 1, "kind": "label"},
                {"net": "B", "sheet": 0, "kind": "label"},
                {"net": "GND", "sheet": 0, "kind": "net_symbol"},
                {"net": "GND", "sheet": 1, "kind": "net_symbol"},
                {"net": "V3V3", "sheet": 0, "kind": "label"},
            ],
            "wires": [
                {"net": "A", "sheet": 0, "points": [[0, 0], [10, 0], [10, 10], [20, 10]]},  # 2 turns, 30 long
                {"net": "B", "sheet": 0, "points": [[0, 0], [5, 0], [10, 0]]},              # straight, 10 long
            ],
        }
        found = {"crossings": [{}], "jagged_symbols": REPORT["jagged_symbols"](state["symbols"])}
        c = REPORT["layout_cost"](state, found)
        self.assertEqual(
            {k: c["measures"][k] for k in ("corners", "net_symbols", "jagged_symbols", "crossings", "sheet_count", "out_of_bounds")},
            {"corners": 2, "net_symbols": 6, "jagged_symbols": 2, "crossings": 1, "sheet_count": 2, "out_of_bounds": 1},
        )
        self.assertEqual(c["measures"]["wire_length"], 50.8)
        # 50x50 grid of drawing on sheet 0; sheet 1 has no top group.
        self.assertEqual(c["measures"]["content_area"], round(2500 * 1.27**2))
        self.assertEqual(c["measures"]["wasted_page_area"], round((5000 - 2500 + 5000) * 1.27**2))
        self.assertAlmostEqual(c["total"], sum(c["terms"].values()), places=1)


class RailCrossings(unittest.TestCase):
    def test_rail_wire_crossing_a_signal(self):
        def two_pin(ref, top, bottom, nets):
            return {"ref": ref, "sheet": 0, "pins": [top, bottom], "pin_nets": nets}

        wires = [
            # V3V3 from R1's top pin across to R2's top pin, crossing SDA.
            {"net": "V3V3", "sheet": 0, "points": [[0, 10], [20, 10]]},
            {"net": "SDA", "sheet": 0, "points": [[10, 0], [10, 20]]},
            # GND runs clear of everything.
            {"net": "GND", "sheet": 0, "points": [[0, 30], [20, 30]]},
        ]
        symbols = [
            two_pin("R1", [0, 10], [0, 6], ["V3V3", "A"]),
            two_pin("R2", [20, 10], [20, 6], ["V3V3", "B"]),
            two_pin("C1", [0, 34], [0, 30], ["V3V3", "GND"]),
            {"ref": "U1", "sheet": 0, "pins": [[20, 10], [5, 5], [6, 6]], "pin_nets": ["V3V3", "SDA", "GND"]},
        ]
        found = REPORT["crossings"](wires)
        self.assertEqual(
            REPORT["rail_crossings"](wires, symbols, found),
            [{"sheet": 0, "net": "V3V3", "crossings": 1, "parts": ["R1", "R2"]}],
        )


class NextStep(unittest.TestCase):
    def test_cases(self):
        f = REPORT["next_step"]
        same = {"worse": {}, "better": {}}
        cases = [
            ("first run", (None, 10.0, None, []), "keep"),
            ("cost fell", (10.0, 9.0, same, []), "keep"),
            ("cost rose", (10.0, 11.0, same, []), "undo: cost rose 10.0 -> 11.0"),
            ("watched check rose", (10.0, 9.0, {"worse": {"label_clash": [0, 2]}, "better": {}}, []), "undo: label_clash rose 0 -> 2"),
            # crossings is in the cost, not watched on its own.
            ("unwatched check rose", (10.0, 9.0, {"worse": {"crossings": [3, 4]}, "better": {}}, []), "keep"),
            ("netlist changed", (10.0, 9.0, same, [{"net": "A"}]), "stop: netlist_changed; undo the step that did it"),
            ("regrouped, cost rose", (10.0, 11.0, same, [], True), "keep: regrouped; cost 10.0 -> 11.0"),
            (
                "regrouped, watched check rose",
                (10.0, 9.0, {"worse": {"label_clash": [0, 2]}, "better": {}}, [], True),
                "fix: label_clash rose 0 -> 2; undo() cannot take back this regrouping, so repair it in the next step",
            ),
        ]
        for name, args, want in cases:
            with self.subTest(name):
                self.assertEqual(f(*args), want)


class Mirrored(unittest.TestCase):
    def test_box_symbols_may_be_mirrored(self):
        def part(ref, pins):
            return {"ref": ref, "path": f"top.{ref}", "unit": 0, "sheet": 0, "group": "a", "at": [0, 0],
                    "rotation": 0, "mirrored": True, "body": None, "pins": [[0, i] for i in range(pins)],
                    "pin_nets": [None] * pins}

        state = {
            "sheets": [{"index": 0, "frame": [0, 0, 100, 50]}],
            "groups": [], "wires": [], "labels": [], "pieces": {},
            "symbols": [part("U1", 8), part("J1", 6), part("D1", 2), part("Q1", 3), part("U2", 3)],
        }
        found = REPORT["checks"](state)
        # U1 and J1 are box symbols; a three-pin U is drawn, like a regulator.
        self.assertEqual([m["symbol"] for m in found["mirrored"]], ["D1", "Q1", "U2"])
        self.assertEqual(found["mirrored_transistors"], ["Q1"])


class StepLogAnswers(unittest.TestCase):
    def log(self, *entries):
        import json
        import tempfile

        path = Path(tempfile.mkdtemp()) / "steps.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries))
        return path

    def test_unanswered(self):
        f = REPORT["unanswered"]
        undo = {"next": "undo: cost rose 1 -> 2"}
        cases = [
            ("no log", None, None),
            ("kept by the report", [{"next": "keep"}], None),
            ("undo left open", [{"next": "keep"}, undo], "undo: cost rose 1 -> 2"),
            ("undo answered", [undo, {"answer": "undo"}], None),
            ("answer then a new undo", [undo, {"answer": "keep", "reason": "x"}, undo], "undo: cost rose 1 -> 2"),
        ]
        for name, entries, want in cases:
            with self.subTest(name):
                path = self.log(*entries) if entries is not None else Path("/nonexistent/steps.jsonl")
                self.assertEqual(f(path), want)

    def test_answer_rules(self):
        stop = self.log({"next": "stop: netlist_changed; undo the step that did it"})
        with self.assertRaises(ValueError):
            REPORT["answer"](stop, "keep", "looks fine")
        REPORT["answer"](stop, "undo")
        self.assertIsNone(REPORT["unanswered"](stop))
        undo = self.log({"next": "undo: cost rose 1 -> 2"})
        with self.assertRaises(ValueError):
            REPORT["answer"](undo, "keep")
        REPORT["answer"](undo, "keep", "the new sheet is in the plan")
        self.assertIsNone(REPORT["unanswered"](undo))


class NearLabelsAndLongWires(unittest.TestCase):
    sheets = [{"index": 0, "frame": [0, 0, 200, 100]}]  # near: 20, long: 50
    groups = [{"path": "a", "top": True}, {"path": "b", "top": True}]

    def test_near_labels(self):
        def lab(net, at, group="a", kind="label"):
            return {"net": net, "sheet": 0, "group": group, "kind": kind, "at": at, "on_wire": False}

        labels = [
            lab("V3V3", [10, 10]), lab("V3V3", [16, 10]), lab("V3V3", [22, 10]),  # a chain 6 apart
            lab("V3V3", [100, 10]),              # far from the rest
            lab("V3V3", [24, 12], group="b"),   # near, but another group
            lab("GND", [10, 0], kind="net_symbol"), lab("GND", [12, 0], kind="net_symbol"),
            # Labels on an IC's own pins name the pins: left out.
            {**lab("V1V2", [50, 50]), "at_ic_pin": True}, {**lab("V1V2", [50, 52]), "at_ic_pin": True},
        ]
        got = sorted((c["net"], len(c["at"])) for c in REPORT["near_labels"](labels, self.groups, self.sheets))
        self.assertEqual(got, [("GND", 2), ("V3V3", 3)])

    def test_long_wires(self):
        wires = [
            {"net": "A", "sheet": 0, "points": [[0, 0], [30, 0], [30, 30]], "ends": ["R1.p[1]", None]},  # 60 long
            {"net": "B", "sheet": 0, "points": [[0, 0], [40, 0]], "ends": ["R2.p[1]", None]},            # 40
            {"net": "C", "sheet": 0, "points": [[0, 0], [80, 0]], "ends": [None, None]},                 # no pin
        ]
        self.assertEqual([w["net"] for w in REPORT["long_wires"](wires, self.sheets)], ["A"])


class PackRows(unittest.TestCase):
    frame = (0, 0, 200, 150)

    def test_rows_and_misfits(self):
        corners, misfits = PACK["pack_rows"]([(50, 40), (50, 30), None, (60, 20)], self.frame)
        # First row from the top-left inside corner (10, 140), 8 apart; the
        # row break starts the next row 8 below the tallest item.
        self.assertEqual(corners[0], (10, 100))
        self.assertEqual(corners[1], (68, 110))
        self.assertEqual(corners[3], (10, 72))
        self.assertEqual(misfits, [])

    def test_centre(self):
        # One 40 x 20 group packed at the top left of a 200 x 150 frame
        # moves to the middle: its centre at (100, 75).
        self.assertEqual(PACK["centre"]([(10, 120)], [(40, 20)], self.frame), [(80, 65)])
        # A group as wide as the frame cannot go to the middle without
        # reaching into the title block (bottom right, 90 x 20), so it
        # moves down only part of the way.
        (x, y), = PACK["centre"]([(10, 100)], [(180, 40)], self.frame)
        self.assertEqual(x, 10)
        self.assertGreaterEqual(y, 20)

    def test_item_too_wide_or_in_title_block(self):
        _, misfits = PACK["pack_rows"]([(250, 10)], self.frame)
        self.assertEqual(misfits, [0])
        _, misfits = PACK["pack_rows"]([(50, 125), (100, 125)], self.frame)
        self.assertEqual(misfits, [1])


    def test_plan_sheets(self):
        # 60 x 60 items: two fit a row of a 200 x 150 frame, and the second
        # row's right item would reach into the title block, so a sheet
        # takes three.
        sheets = PACK["plan_sheets"]([(60, 60)] * 7, self.frame)
        self.assertEqual([len(s) for s in sheets], [3, 3, 1])
        self.assertEqual(sum(sheets, []), list(range(7)))
        # An item too big for any sheet gets a sheet of its own.
        self.assertEqual(PACK["plan_sheets"]([(20, 20), (250, 10), (20, 20)], self.frame), [[0], [1], [2]])

def two_pin(ref, x, y, nets, sheet=0, vertical=True):
    """A two-pin part centred at (x, y), pins 2 units either side."""
    pins = [[x, y + 2], [x, y - 2]] if vertical else [[x - 2, y], [x + 2, y]]
    xs, ys = [p[0] for p in pins], [p[1] for p in pins]
    return {
        "ref": ref, "sheet": sheet, "pin_nets": nets, "pins": pins,
        "body": [min(xs) - 1, min(ys), max(xs) + 1, max(ys)] if vertical else [min(xs), min(ys) - 1, max(xs), max(ys) + 1],
    }


class UnalignedRows(unittest.TestCase):
    def test_cases(self):
        f = REPORT["unaligned_rows"]
        rail = ["V3V3", "GND"]
        # Three caps on one row and one lower: the lower one is listed.
        out = f([two_pin("C1", 0, 0, rail), two_pin("C2", 5, 0, rail), two_pin("C3", 10, 0, rail), two_pin("C4", 15, -3, rail)])
        self.assertEqual(out, [{"sheet": 0, "nets": ["GND", "V3V3"], "row": ["C1", "C2", "C3"], "outside": ["C4"]}])
        # All in one row: nothing listed.
        self.assertEqual(f([two_pin("C1", 0, 0, rail), two_pin("C2", 5, 0, rail)]), [])
        # A column counts as aligned too.
        self.assertEqual(f([two_pin("R1", 0, 0, rail, vertical=False), two_pin("R2", 0, 6, rail, vertical=False)]), [])
        # Different nets, or different sheets, are not one set.
        self.assertEqual(f([two_pin("C1", 0, 0, rail), two_pin("C2", 5, 3, ["V1V2", "GND"])]), [])
        self.assertEqual(f([two_pin("C1", 0, 0, rail), two_pin("C2", 5, 3, rail, sheet=1)]), [])


class SidewaysPins(unittest.TestCase):
    def test_cases(self):
        f = REPORT["sideways_pins"]
        c = two_pin("C1", 0, 0, ["A", "B"])  # pins at (0, 2) and (0, -2)
        straight = [{"sheet": 0, "net": "A", "points": [[0, 2], [0, 6], [8, 6]]}]
        sideways = [{"sheet": 0, "net": "A", "points": [[0, 2], [6, 2]]}]
        back = [{"sheet": 0, "net": "B", "points": [[0, -2], [0, 4]]}]
        self.assertEqual(f([c], straight), [])
        self.assertEqual(f([c], sideways), [{"symbol": "C1", "sheet": 0, "net": "A"}])
        self.assertEqual(f([c], back), [{"symbol": "C1", "sheet": 0, "net": "B"}])
        # A wire ending (not starting) at the pin is read from its last point.
        self.assertEqual(f([c], [{"sheet": 0, "net": "A", "points": [[6, 2], [0, 2]]}]), [{"symbol": "C1", "sheet": 0, "net": "A"}])


class OverPart(unittest.TestCase):
    def test_cases(self):
        f = REPORT["over_part"]
        r = two_pin("R1", 0, 0, ["A", "B"])  # body x -1..1, y -2..2
        self.assertTrue(f(((0, -5), (0, 5)), r))  # through the middle
        self.assertTrue(f(((1, -5), (1, 5)), r))  # along a long side
        self.assertFalse(f(((2, -5), (2, 5)), r))  # beside it
        self.assertFalse(f(((0, 2), (6, 2)), r))  # leaving a pin sideways
        self.assertFalse(f(((0, 2), (0, 8)), r))  # leaving a pin straight
        lying = two_pin("R2", 0, 0, ["A", "B"], vertical=False)  # body x -2..2, y -1..1
        self.assertTrue(f(((-5, 1), (5, 1)), lying))
        self.assertFalse(f(((2, 0), (2, 6)), lying))


class ParallelWires(unittest.TestCase):
    def test_cases(self):
        f = REPORT["parallel_wires"]

        def w(net, *pts):
            return {"sheet": 0, "net": net, "points": [list(p) for p in pts]}

        # Two GND buses 4 apart, each drawn as short pieces with three taps.
        split = [w("GND", (0, 0), (5, 0)), w("GND", (5, 0), (10, 0)), w("GND", (5, 0), (5, -3)),
                 w("GND", (0, 4), (5, 4)), w("GND", (5, 4), (10, 4)), w("GND", (5, 4), (5, 7))]
        self.assertEqual(f(split), [{"net": "GND", "sheet": 0, "y": [0, 4]}])
        # Drops side by side to separate parts: each joins only its own ends.
        drops = [w("V3V3", (0, 0), (0, 10)), w("V3V3", (2, 0), (2, 10))]
        self.assertEqual(f(drops), [])
        # Different nets never pair.
        self.assertEqual(f([w("A", (0, 0), (5, 0)), w("A", (5, 0), (10, 0)), w("A", (5, 0), (5, 2)),
                            w("B", (0, 4), (5, 4)), w("B", (5, 4), (10, 4)), w("B", (5, 4), (5, 6))]), [])


class FarLabels(unittest.TestCase):
    def test_cases(self):
        f = REPORT["far_labels"]
        lab = {"net": "FB", "sheet": 0, "at": [30, 0]}
        far = {"net": "FB", "sheet": 0, "points": [[0, 0], [30, 0]], "ends": ["U1.FB", None]}
        near = {"net": "FB", "sheet": 0, "points": [[26, 0], [30, 0]], "ends": ["U1.FB", None]}
        self.assertEqual(f([far], [lab]), [{"net": "FB", "sheet": 0, "label_at": [30, 0], "pin": "U1.FB", "length": 30}])
        self.assertEqual(f([near], [lab]), [])
        # A long wire between two pins has no label to pull in.
        self.assertEqual(f([{**far, "ends": ["U1.FB", "R1.p1"]}], []), [])


class LyingDividers(unittest.TestCase):
    def test_cases(self):
        f = REPORT["lying_dividers"]
        up = [two_pin("R2", 0, 4, ["V3V3", "FB"]), two_pin("R3", 0, -4, ["FB", "GND"])]
        side = [two_pin("R2", 0, 0, ["V3V3", "FB"], vertical=False), two_pin("R3", 6, 0, ["FB", "GND"], vertical=False)]
        self.assertEqual(f(up), [])
        self.assertEqual(f(side), [{"sheet": 0, "rail": "V3V3", "middle": "FB", "parts": ["R2", "R3"], "lying": ["R2", "R3"]}])
        # Two pull-ups to one signal are not a divider.
        self.assertEqual(f([two_pin("R1", 0, 0, ["V3V3", "SDA"], vertical=False), two_pin("R4", 6, 0, ["SDA", "V3V3"], vertical=False)]), [])


class LabelledPartners(unittest.TestCase):
    def test_cases(self):
        f = REPORT["labelled_partners"]
        j1 = {"ref": "J1", "sheet": 3, "pin_nets": ["CT[1]", "A", "B", "C"], "pins": [[0, 0]] * 4}
        c39 = two_pin("C39", 20, 0, ["CT[1]", "GND"], sheet=3)
        labels = [{"net": "CT[1]", "sheet": 3}]
        self.assertEqual(f([j1, c39], labels), [{"sheet": 3, "net": "CT[1]", "part": "C39", "box": "J1"}])
        self.assertEqual(f([j1, c39], []), [])  # already wired
        # A third pin on the net: the label may be doing work.
        c40 = two_pin("C40", 30, 0, ["CT[1]", "GND"], sheet=3)
        self.assertEqual(f([j1, c39, c40], labels), [])
        # A label on a wire only names it: the part is wired.
        self.assertEqual(f([j1, c39], [{"net": "CT[1]", "sheet": 3, "on_wire": True}]), [])


class IsRail(unittest.TestCase):
    def test_cases(self):
        f = REPORT["is_rail"]
        for net in ("V3V3", "VDD_IO", "GND", "PP_1V8_SEN_LS", "PPVAR_VSYS"):
            self.assertTrue(f(net), net)
        for net in ("SDA", "PDM_CLK_01", "RGB_B"):
            self.assertFalse(f(net), net)


class RailsWorse(unittest.TestCase):
    def test_cases(self):
        shape, worse = REPORT["rail_shape"], REPORT["rails_worse"]
        before = shape([{"net": "GND", "sheet": 0, "points": [[0, 0], [10, 0]]}])
        same = shape([{"net": "GND", "sheet": 0, "points": [[0, 0], [10, 0]]}])
        bent = shape([{"net": "GND", "sheet": 0, "points": [[0, 0], [0, 4], [10, 4]]}])
        split = shape([{"net": "GND", "sheet": 0, "points": [[0, 0], [5, 0]]}, {"net": "GND", "sheet": 0, "points": [[5, 0], [10, 0]]}])
        signal = shape([{"net": "SDA", "sheet": 0, "points": [[0, 0], [0, 9], [9, 9]]}])
        self.assertEqual(worse(before, same), [])
        self.assertEqual(worse(before, bent), ["GND@0"])
        self.assertEqual(worse(before, split), ["GND@0"])
        self.assertEqual(signal, {})


class KinksAdded(unittest.TestCase):
    def test_cases(self):
        nc, added = REPORT["net_corners"], REPORT["kinks_added"]
        before = nc([{"net": "XI", "sheet": 1, "points": [[0, 0], [10, 0]]}, {"net": "GND", "sheet": 1, "points": [[0, 0], [0, 5], [5, 5]]}])
        after = nc([{"net": "XI", "sheet": 1, "points": [[0, 0], [5, 0], [5, 3], [10, 3]]}, {"net": "GND", "sheet": 1, "points": [[0, 0], [5, 0]]}])
        self.assertEqual(before, {"XI@1": 0, "GND@1": 1})
        # XI gained two corners; GND lost one and is not listed.
        self.assertEqual(added(before, after), [{"net": "XI@1", "corners": [0, 2]}])
        # A net new on the sheet is not a kink added by a move.
        self.assertEqual(added({}, after), [])


class MixedLongRuns(unittest.TestCase):
    def test_cases(self):
        f = REPORT["mixed_long_runs"]
        u2 = {"ref": "U2", "unit": 0, "sheet": 1, "pin_nets": ["MDIO", "INT_N", "V3V3"], "pins": [[0, 0], [0, 2], [0, 4]]}
        r1 = two_pin("R1", 30, 10, ["V3V3", "MDIO"], sheet=1)
        r2 = two_pin("R2", 34, 10, ["V3V3", "INT_N"], sheet=1)
        long_int = {"net": "INT_N", "sheet": 1, "points": [[0, 2], [34, 2], [34, 8]]}
        mdio_labels = [{"net": "MDIO", "sheet": 1}, {"net": "MDIO", "sheet": 1}]
        self.assertEqual(
            f([u2, r1, r2], [long_int], mdio_labels),
            [{"sheet": 1, "unit": "U2", "labels": ["MDIO"], "long_wires": ["INT_N"]}],
        )
        # All labels: fine.
        self.assertEqual(f([u2, r1, r2], [], mdio_labels + [{"net": "INT_N", "sheet": 1}]), [])
        # A net that also reaches another sheet needs its labels.
        other = {"ref": "U9", "unit": 0, "sheet": 2, "pin_nets": ["MDIO"], "pins": [[0, 0]]}
        self.assertEqual(f([u2, r1, r2, other], [long_int], mdio_labels), [])


class DecapFar(unittest.TestCase):
    def test_cases(self):
        f = REPORT["decap_far"]
        u1 = {"ref": "U1", "unit": 0, "sheet": 0, "pin_nets": ["DVDD", "GND"], "pins": [[0, 0], [0, -4]]}
        near = two_pin("C1", 4, 2, ["DVDD", "GND"])
        far = two_pin("C1", 40, 2, ["DVDD", "GND"])
        self.assertEqual(f([u1, near]), [])
        self.assertEqual(f([u1, far]), [{"sheet": 0, "part": "C1", "net": "DVDD", "pin_of": "U1", "gap": 44}])
        # A rail that reaches several IC pins is a decoupling row's job.
        u1b = {**u1, "pin_nets": ["DVDD", "DVDD", "GND"], "pins": [[0, 0], [0, 2], [0, -4]]}
        self.assertEqual(f([u1b, far]), [])


class SamePartBends(unittest.TestCase):
    def test_cases(self):
        f = REPORT["same_part_bends"]
        bent = {"net": "USB_DP", "sheet": 0, "points": [[0, 0], [0, 5], [10, 5]], "ends": ["J1.A6", "J1.B6"]}
        straight = {**bent, "points": [[0, 0], [10, 0]]}
        other = {**bent, "ends": ["J1.A6", "U1.DP"]}
        self.assertEqual(f([bent]), [{"sheet": 0, "part": "J1", "net": "USB_DP", "corners": 1}])
        self.assertEqual(f([straight, other]), [])


class BranchesOneSide(unittest.TestCase):
    def test_cases(self):
        f = REPORT["branches_one_side"]
        j1 = {"ref": "J1", "unit": 0, "sheet": 0, "pin_nets": ["COM", "GND"], "pins": [[0, 0], [0, -2]], "body": [-2, -3, 0, 1]}
        low = two_pin("L1", 10, 0, ["COM", "LP"], vertical=False)
        high = two_pin("C1", 10, 6, ["COM", "HP"], vertical=False)
        self.assertEqual(f([j1, low, high]), [{"sheet": 0, "connector": "J1", "net": "COM", "branches": ["C1", "L1"]}])
        # The input in the middle, branches outward.
        self.assertEqual(f([j1, two_pin("L1", -10, 0, ["COM", "LP"], vertical=False), high]), [])
        # A shunt capacitor to ground is not a branch.
        self.assertEqual(f([j1, low, two_pin("C2", 10, 6, ["COM", "GND"])]), [])


class IcSide(unittest.TestCase):
    def test_cases(self):
        from collections import Counter
        f = ALIGN["ic_side"]
        chip = Counter({"A_A0": 1, "VA_1V8_STBY": 1, "GND": 2, "SDA": 1})
        # A strap pull-up: the strap pin, not the rail the IC also has.
        self.assertEqual(f(["VA_1V8_STBY", "A_A0"], chip), 1)
        self.assertEqual(f(["A_A0", "GND"], chip), 0)
        # A decoupling capacitor serves the rail pin.
        self.assertEqual(f(["VA_1V8_STBY", "GND"], chip), 0)
        self.assertIsNone(f(["X", "GND"], chip))


if __name__ == "__main__":
    unittest.main()
