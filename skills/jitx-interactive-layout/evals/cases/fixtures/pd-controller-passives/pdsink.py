"""A USB PD sink controller with its passives, on a 36 x 24 mm four-layer board.

The controller (U1), the ground via in its exposed pad and the header (J1)
are fixed in this file. The fourteen passives float: their positions, and every route and via, live in the board
layout. The PFET switch the controller drives is on another board, so VBUS
here carries only the controller's own supply and FET_EN_R, VDC_OUT and
PD_FAULT leave by the header.

Values follow the controller's datasheet (Infineon 002-25383 Rev *B): 0.1 uF
on VBUS_IN, 1 uF and 2 x 100 nF on VDDD, 1 uF on VCCD (Table 1), and the
selector dividers from VDDD (Tables 2 to 4).
"""

from jitx import PadMapping
from jitx.board import Board
from jitx.circuit import Circuit
from jitx.component import Component
from jitx.constraints import IsCopper, IsTrace, design_constraint
from jitx.copper import Pour
from jitx.design import Design
from jitx.net import Net, Port, ShortTrace
from jitx.shapes.composites import rectangle
from jitx.toleranced import Toleranced
from jitx.units import V, kohm, uF
from jitxlib.jlcpcb import JLC04161H_7628
from jitxlib.landpatterns.generators.header import Header
from jitxlib.landpatterns.leads import THLead
from jitxlib.parts import AtLeast, AtMost, Capacitor, Resistor
from jitxlib.symbols.box import BoxSymbol

from cypd3177 import CYPD3177

BOARD_SIZE = (36.0, 24.0)
GND_PLANE_LAYERS = (1, 2)
DEFAULT_TRACE_WIDTH = 0.15
DEFAULT_CLEARANCE = 0.15


class Header1x8(Component):
    """1 x 8 through-hole pin header, 2.54 mm pitch."""

    reference_designator_prefix = "J"

    VBUS = Port()
    GND_A = Port()
    FET_EN = Port()
    PD_FAULT = Port()
    VDC_OUT = Port()
    CC2 = Port()
    CC1 = Port()
    GND_B = Port()

    landpattern = Header(
        num_leads=8,
        num_rows=1,
        lead=THLead(length=Toleranced(3.0, 0.1), width=Toleranced(0.64, 0.05)),
        pitch=2.54,
    )
    symbol = BoxSymbol()

    def __init__(self) -> None:
        lp = self.landpattern
        self.pad_mapping = PadMapping(
            {
                self.VBUS: lp.p[1],
                self.GND_A: lp.p[2],
                self.FET_EN: lp.p[3],
                self.PD_FAULT: lp.p[4],
                self.VDC_OUT: lp.p[5],
                self.CC2: lp.p[6],
                self.CC1: lp.p[7],
                self.GND_B: lp.p[8],
            }
        )


def pull(value_kohm: float) -> Resistor:
    """A 1 % resistor."""
    return Resistor(resistance=value_kohm * kohm, tolerance=AtMost(0.01))


def x7r(value_uf: float, volts: float) -> Capacitor:
    return Capacitor(
        capacitance=value_uf * uF,
        rated_voltage_dc=AtLeast(volts * V),
        temperature_coefficient_code="X7R",
    )


class PdSink(Circuit):
    """The controller, its decoupling and its selector, pull-up and series resistors."""

    def __init__(self) -> None:
        self.u1 = CYPD3177().at(-6.0, 0.0, rotate=90)
        # The exposed pad's ground via: the one via class of this substrate
        # allowed in a pad, at the pad's centre.
        self.epad_via = JLC04161H_7628.StdViaTentedFilled().at(-6.0, 0.0)
        self.j1 = Header1x8().at(14.0, 0.0, rotate=90)

        # Decoupling. Each capacitor's supply pad belongs at its pin.
        self.c_vbus_in = x7r(0.1, 50)  # VBUS_IN is rated 30 V
        self.c_vbus_in_st = ShortTrace(self.c_vbus_in.p1, self.u1.VBUS_IN)
        self.c_vddd_bulk = x7r(1, 16)
        self.c_vddd_hf = [x7r(0.1, 16) for _ in range(2)]
        self.c_vccd = x7r(1, 16)
        self.c_vddd_bulk_st = ShortTrace(self.c_vddd_bulk.p1, self.u1.VDDD)
        self.c_vddd_hf_st = [ShortTrace(c.p1, self.u1.VDDD) for c in self.c_vddd_hf]
        self.c_vccd_st = ShortTrace(self.c_vccd.p1, self.u1.VCCD)

        # Selector dividers from VDDD: VBUS_MIN 5.1 k over 1 k, ISNK_COARSE
        # 5.1 k over 5.1 k. VBUS_MAX ties to VDDD and ISNK_FINE to ground.
        self.r_vmin_up = pull(5.1)
        self.r_vmin_dn = pull(1)
        self.r_isnk_up = pull(5.1)
        self.r_isnk_dn = pull(5.1)
        # FLIP and the two HPI lines pull up to VDDD; FAULT and the gate
        # drive each leave through a series resistor.
        self.r_flip = pull(4.7)
        self.r_hpi = [pull(2.2) for _ in range(2)]
        self.r_fault = pull(10)
        self.r_fet_en = pull(1)

        self.GND = Net(
            [
                self.j1.GND_A,
                self.j1.GND_B,
                self.u1.GND,
                self.u1.VSS,
                self.u1.EPAD,
                self.epad_via,
                self.u1.ISNK_FINE,
                self.c_vbus_in.p2,
                self.c_vddd_bulk.p2,
                *(c.p2 for c in self.c_vddd_hf),
                self.c_vccd.p2,
                self.r_vmin_dn.p2,
                self.r_isnk_dn.p2,
            ],
            name="GND",
        )
        self.VBUS = Net([self.j1.VBUS, self.u1.VBUS_IN], name="VBUS")
        self.VDDD = Net(
            [
                self.u1.VDDD,
                self.u1.VBUS_MAX,
                self.r_vmin_up.p1,
                self.r_isnk_up.p1,
                self.r_flip.p1,
                *(r.p1 for r in self.r_hpi),
            ],
            name="VDDD",
        )
        self.VBUS_MIN = Net(
            [self.u1.VBUS_MIN, self.r_vmin_up.p2, self.r_vmin_dn.p1], name="VBUS_MIN"
        )
        self.ISNK_COARSE = Net(
            [self.u1.ISNK_COARSE, self.r_isnk_up.p2, self.r_isnk_dn.p1],
            name="ISNK_COARSE",
        )
        self.FLIP = Net([self.u1.FLIP, self.r_flip.p2], name="FLIP")
        self.HPI_SDA = Net([self.u1.HPI_SDA, self.r_hpi[0].p2], name="HPI_SDA")
        self.HPI_SCL = Net([self.u1.HPI_SCL, self.r_hpi[1].p2], name="HPI_SCL")
        self.FAULT_OUT = Net([self.u1.FAULT, self.r_fault.p1], name="FAULT_OUT")
        self.PD_FAULT = Net([self.r_fault.p2, self.j1.PD_FAULT], name="PD_FAULT")
        self.FET_EN = Net([self.u1.VBUS_FET_EN, self.r_fet_en.p1], name="FET_EN")
        self.FET_EN_R = Net([self.r_fet_en.p2, self.j1.FET_EN], name="FET_EN_R")
        self.VDC_OUT = Net([self.u1.VDC_OUT, self.j1.VDC_OUT], name="VDC_OUT")
        self.CC1 = Net([self.u1.CC1, self.j1.CC1], name="CC1")
        self.CC2 = Net([self.u1.CC2, self.j1.CC2], name="CC2")
        self.u1.SAFE_PWR_EN.no_connect()
        self.u1.HPI_INT.no_connect()
        self.u1.GPIO_1.no_connect()

        # Inner 1 and inner 2 are ground planes.
        self.gnd_planes = [
            Pour(rectangle(*BOARD_SIZE), layer=layer) for layer in GND_PLANE_LAYERS
        ]
        for plane in self.gnd_planes:
            self.GND += plane


class PdSinkBoard(Board):
    shape = rectangle(*BOARD_SIZE)


class PdSinkDesign(Design):
    """The PD sink on JLCPCB's four-layer 1.6 mm stackup."""

    substrate = JLC04161H_7628()
    board = PdSinkBoard()

    def __init__(self) -> None:
        self.circuit = PdSink()
        self.rules = [
            design_constraint(IsTrace).trace_width(DEFAULT_TRACE_WIDTH),
            design_constraint(IsCopper, IsCopper).clearance(DEFAULT_CLEARANCE),
        ]
