#!/usr/bin/env python3
"""Regression tests for fail-closed grep-gate source traversal."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("grep_gates.py")


class GrepGateTraversalTests(unittest.TestCase):
    @unittest.skipIf(
        not hasattr(os, "geteuid") or os.geteuid() == 0,
        "permission errors cannot be induced reliably as root/on this platform",
    )
    def test_unreadable_file_is_environment_error_with_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grep-gates-test-") as temporary:
            source = Path(temporary) / "blocked.py"
            source.write_text("print('unreadable')\n", encoding="utf-8")
            source.chmod(0)
            try:
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), temporary],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            finally:
                source.chmod(0o600)

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(str(source), result.stderr)
        self.assertIn("source scan incomplete", result.stderr)
        self.assertNotIn("PASS (hard-fail set clean)", result.stdout)

    @unittest.skipIf(
        not hasattr(os, "geteuid") or os.geteuid() == 0,
        "permission errors cannot be induced reliably as root/on this platform",
    )
    def test_unreadable_directory_is_environment_error_with_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="grep-gates-test-") as temporary:
            blocked = Path(temporary) / "blocked"
            blocked.mkdir()
            (blocked / "hidden.py").write_text("print('hidden')\n", encoding="utf-8")
            blocked.chmod(0)
            try:
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), temporary],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            finally:
                blocked.chmod(0o700)

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(str(blocked), result.stderr)
        self.assertIn("source scan incomplete", result.stderr)
        self.assertNotIn("PASS (hard-fail set clean)", result.stdout)


SHORT_TRACE_LABEL = "(power-rail cap rule)"


def run_gates(
    files: dict[str, str], root: str = ""
) -> subprocess.CompletedProcess[str]:
    """Write `files` into a fresh tree and run the gates over its `root`
    directory (the whole tree when empty)."""
    with tempfile.TemporaryDirectory(prefix="grep-gates-test-") as temporary:
        for name, text in files.items():
            path = Path(temporary) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(Path(temporary) / root)],
            capture_output=True,
            text=True,
            check=False,
        )


def shorttrace_gate_hits(result: subprocess.CompletedProcess[str]) -> list[str]:
    """The hit lines listed under the power-rail capacitor gate, if it fired."""
    lines = result.stdout.splitlines()
    for index, line in enumerate(lines):
        if line.lstrip().startswith("HIT") and SHORT_TRACE_LABEL in line:
            return [
                hit.strip() for hit in lines[index + 1 :] if hit.startswith("      ")
            ]
    return []


DECOUPLED = """\
from jitx.net import Net, ShortTrace
from jitxlib.parts import Capacitor


class Rail(Circuit):
    def __init__(self) -> None:
        self.c_vdd = Capacitor(capacitance=100e-9 * F)
        self.nets = [
            ShortTrace(self.c_vdd.p1, self.ic.VDD),
            Net([self.c_vdd.p2, self.gnd]),
        ]
"""

UNDECOUPLED = """\
from jitx.net import Net
from jitxlib.parts import Capacitor


class Rail(Circuit):
    def __init__(self) -> None:
        self.c_vdd = Capacitor(capacitance=100e-9 * F)
        self.nets = [Net([self.c_vdd.p1, self.ic.VDD]), Net([self.c_vdd.p2, self.gnd])]
"""


NET_SYMBOL_LABEL = "Net symbols (GroundSymbol/PowerSymbol)"

SYMBOL_ON_GROUND = """\
from jitx.net import Net
from jitxlib.symbols.net_symbols import GroundSymbol


class Top(Circuit):
    def __init__(self) -> None:
        self.GND = Net([self.reg.gnd], symbol=GroundSymbol())
"""


class NetSymbolGateTests(unittest.TestCase):
    def test_net_symbol_in_main_py_is_not_a_hit(self) -> None:
        result = run_gates({"main.py": SYMBOL_ON_GROUND})
        self.assertIn(f"ok    no hits: {NET_SYMBOL_LABEL}", result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_net_symbol_in_a_subcircuit_is_a_hard_fail(self) -> None:
        # Only the main.py at the top of the scanned namespace holds the
        # top-level design: one further down is a subcircuit's module.
        for name in ("circuits/ldo.py", "circuits/reg/main.py"):
            with self.subTest(name=name):
                result = run_gates({name: SYMBOL_ON_GROUND})
                self.assertIn(f"HIT 1 {NET_SYMBOL_LABEL}", result.stdout)
                self.assertIn(f"{Path(name)}:", result.stdout)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)


SI_LABEL = "SI/top-level applications outside designs/"

CONSTRAINT_APPLIED = """\
from jitx.si import Constrain


class Reg(Circuit):
    def __init__(self) -> None:
        self.cst = Constrain(self.topology)
"""


class SiApplicationGateTests(unittest.TestCase):
    def test_only_paths_inside_the_namespace_exempt_a_file(self) -> None:
        # The exemptions (the top-level main.py, constraints/, tests/) are read
        # from a file's path below the scanned namespace. A main.py further
        # down is a subcircuit's, and a directory above the namespace says
        # nothing about the file.
        for files, root, exit_code in (
            ({"main.py": CONSTRAINT_APPLIED}, "", 0),
            ({"constraints/ddr.py": CONSTRAINT_APPLIED}, "", 0),
            ({"circuits/reg/main.py": CONSTRAINT_APPLIED}, "", 1),
            ({"tests/pkg/circuits/reg.py": CONSTRAINT_APPLIED}, "tests/pkg", 1),
            (
                {"constraints/pkg/circuits/reg.py": CONSTRAINT_APPLIED},
                "constraints/pkg",
                1,
            ),
        ):
            with self.subTest(files=sorted(files), root=root):
                result = run_gates(files, root)
                expected = f"HIT 1 {SI_LABEL}" if exit_code else f"no hits: {SI_LABEL}"
                self.assertIn(expected, result.stdout)
                self.assertEqual(
                    result.returncode, exit_code, result.stdout + result.stderr
                )


class PowerRailCapacitorGateTests(unittest.TestCase):
    def test_capacitor_without_shorttrace_is_review_hit(self) -> None:
        result = run_gates({"rail.py": UNDECOUPLED})
        hits = shorttrace_gate_hits(result)
        self.assertEqual(len(hits), 1, result.stdout)
        self.assertIn("rail.py:7:", hits[0])
        self.assertIn("review-required hits: 1", result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_capacitor_with_shorttrace_in_file_passes(self) -> None:
        result = run_gates({"rail.py": DECOUPLED})
        self.assertEqual(shorttrace_gate_hits(result), [], result.stdout)
        self.assertIn("review-required hits: 0", result.stdout)

    def test_shorttrace_only_in_a_comment_does_not_count(self) -> None:
        text = UNDECOUPLED.replace(
            "class Rail", "# decouple with ShortTrace(self.c_vdd.p1, pin)\nclass Rail"
        )
        result = run_gates({"rail.py": text})
        self.assertEqual(len(shorttrace_gate_hits(result)), 1, result.stdout)

    def test_shorttrace_is_judged_per_file(self) -> None:
        result = run_gates({"a_rail.py": DECOUPLED, "b_rail.py": UNDECOUPLED})
        hits = shorttrace_gate_hits(result)
        self.assertEqual(len(hits), 1, result.stdout)
        self.assertIn("b_rail.py:7:", hits[0])

    def test_other_capacitor_names_and_inserts_are_not_hits(self) -> None:
        text = (
            "class BlockingCapacitor(jitx.Component):\n"
            "    pass\n"
            "self.cap = BlockingCapacitor(100e-9)\n"
            "class Capacitor(jitx.Component):\n"
            "    pass\n"
            "caps = [c for _, c in rd.query(Capacitor)]\n"
            "self.insert(via)\n"
        )
        result = run_gates({"other.py": text})
        self.assertEqual(shorttrace_gate_hits(result), [], result.stdout)
        self.assertNotIn(".insert(", result.stdout)
        self.assertIn("review-required hits: 0", result.stdout)

    def test_no_insert_gate_remains(self) -> None:
        # jitxlib-parts 2.x has no `.insert`; an unassigned passive whose ports
        # join a net fails the build, so a source pattern for it is not a gate.
        text = "Resistor(resistance=10e3).insert(mcu.NRST, v3v3)\n"
        result = run_gates({"legacy.py": text})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("hard-fail hits: 0", result.stdout)
        self.assertNotIn(".insert(", result.stdout)

    def test_partial_decoupling_is_a_hit(self) -> None:
        # One capacitor on a ShortTrace does not clear two that are not.
        text = DECOUPLED + (
            "        self.c_a = Capacitor(capacitance=1e-6 * F)\n"
            "        self.c_b = Capacitor(capacitance=1e-6 * F)\n"
        )
        result = run_gates({"rail.py": text})
        hits = shorttrace_gate_hits(result)
        self.assertEqual(len(hits), 3, result.stdout)
        self.assertIn("review-required hits: 3", result.stdout)

    def test_shorttrace_in_strings_and_trailing_comments_does_not_count(self) -> None:
        text = UNDECOUPLED.replace(
            "class Rail(Circuit):\n",
            "class Rail(Circuit):\n"
            '    """Decouple with ShortTrace(self.c_vdd.p1, pin)."""\n'
            '    NOTE = "ShortTrace(a, b)"\n',
        ).replace(
            "self.c_vdd = Capacitor(capacitance=100e-9 * F)",
            "self.c_vdd = Capacitor(capacitance=100e-9 * F)  # ShortTrace(p1, pin)",
        )
        result = run_gates({"rail.py": text})
        self.assertEqual(len(shorttrace_gate_hits(result)), 1, result.stdout)

    def test_polarized_capacitor_is_checked(self) -> None:
        text = (
            "class Rail(Circuit):\n"
            "    def __init__(self) -> None:\n"
            "        self.c_bulk = PolarizedCapacitor(capacitance=100e-6 * F)\n"
            "        self.nets = [Net([self.c_bulk.a, self.vin])]\n"
        )
        result = run_gates({"rail.py": text})
        hits = shorttrace_gate_hits(result)
        self.assertEqual(len(hits), 1, result.stdout)
        self.assertIn("rail.py:3:", hits[0])

    def test_comprehension_counts_call_sites(self) -> None:
        text = (
            "class Bank(Circuit):\n"
            "    def __init__(self) -> None:\n"
            "        self.caps = [Capacitor(capacitance=22e-6 * F) for _ in pins]\n"
            "        self.traces = [\n"
            "            ShortTrace(c.p1, pin) for c, pin in zip(self.caps, pins)\n"
            "        ]\n"
        )
        result = run_gates({"bank.py": text})
        self.assertEqual(shorttrace_gate_hits(result), [], result.stdout)


class SourceSelectionTests(unittest.TestCase):
    def test_copy_of_the_script_is_not_scanned(self) -> None:
        own = SCRIPT.read_text(encoding="utf-8")
        result = run_gates({"scripts/grep_gates.py": own, "rail.py": DECOUPLED})
        self.assertNotIn("scripts/grep_gates.py", result.stdout)
        self.assertIn("hard-fail hits: 0", result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_hidden_and_site_packages_dirs_are_not_scanned(self) -> None:
        result = run_gates(
            {
                ".venv/lib/site-packages/pkg/mod.py": UNDECOUPLED,
                "vendor/site-packages/mod.py": UNDECOUPLED,
                "rail.py": DECOUPLED,
            }
        )
        self.assertEqual(shorttrace_gate_hits(result), [], result.stdout)

    def test_project_source_is_still_scanned(self) -> None:
        result = run_gates({"pkg/rail.py": UNDECOUPLED})
        self.assertEqual(len(shorttrace_gate_hits(result)), 1, result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
