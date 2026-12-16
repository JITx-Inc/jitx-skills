"""Infineon (Cypress) CYPD3177-24LQXQT EZ-PD BCR USB-C power-delivery sink controller.

Source: Infineon/Cypress "EZ-PD BCR Datasheet", document 002-25383 Rev *B.

- Pin names and numbers: Table 1, "EZ-PD BCR Pin Descriptions", and Figure 2,
  "Pinout of 24-QFN Package (Top View)".
- Package: Figure 4, "24-pin QFN Package Outline".

D+ (17), D- (16), DNU1 (20) and DNU2 (21) are "Leave this pin unconnected"
(Table 1). EPAD is ground; GND (19) and VSS (22) are separate ground pins.
The datasheet gives no land pattern and no stencil for the exposed pad: the
mask expansion and the paste windows below are this model's choices.
"""

from typing import ClassVar

from jitx import PadMapping
from jitx.component import Component
from jitx.net import Port
from jitx.shapes.composites import rectangle
from jitx.toleranced import Toleranced
from jitxlib.landpatterns.generators.qfn import QFN, QFNLead
from jitxlib.landpatterns.ipc import DensityLevel
from jitxlib.landpatterns.leads import LeadProfile
from jitxlib.landpatterns.package import RectanglePackage
from jitxlib.landpatterns.pads import SMDPadConfig, WindowSubdivide
from jitxlib.symbols.box import BoxSymbol, Column, PinGroup, Row

EPAD_SIZE = 2.75  # D2 = E2 nominal, Figure 4
MASK_EXPANSION = 0.05


class CYPD3177(Component):
    """CYPD3177-24LQXQT, EZ-PD BCR USB-C PD sink controller, 24-pin QFN 4 x 4 mm."""

    mpn = "CYPD3177-24LQXQT"
    manufacturer = "Infineon Technologies (Cypress Semiconductor)"
    reference_designator_prefix = "U"

    VBUS_MIN = Port()
    """Pin 1: divider from VDDD selecting the minimum requested VBUS."""
    VBUS_MAX = Port()
    """Pin 2: divider from VDDD selecting the maximum requested VBUS."""
    VBUS_FET_EN = Port()
    """Pin 3: PFET gate driver, 0 V or VBUS_IN, through a series resistor."""
    SAFE_PWR_EN = Port()
    """Pin 4: PFET gate driver for the 5 V fallback contract."""
    ISNK_COARSE = Port()
    """Pin 5: divider from VDDD selecting the coarse sink current."""
    ISNK_FINE = Port()
    """Pin 6: divider from VDDD selecting the fine sink current."""
    HPI_INT = Port()
    """Pin 7: active-low HPI interrupt."""
    GPIO_1 = Port()
    """Pin 8: GPIO configurable over HPI."""
    FAULT = Port()
    """Pin 9: driven high on a voltage or current mismatch."""
    FLIP = Port()
    """Pin 10: open-drain CC orientation output."""
    VDC_OUT = Port()
    """Pin 11: monitors the switched output after the PFETs."""
    HPI_SDA = Port()
    """Pin 12: HPI I2C data."""
    HPI_SCL = Port()
    """Pin 13: HPI I2C clock."""
    CC2 = Port()
    """Pin 14: Type-C configuration channel 2."""
    CC1 = Port()
    """Pin 15: Type-C configuration channel 1."""
    D_MINUS = Port()
    """Pin 16, datasheet name D-: leave unconnected."""
    D_PLUS = Port()
    """Pin 17, datasheet name D+: leave unconnected."""
    VBUS_IN = Port()
    """Pin 18: Type-C VBUS; supplies the device and monitors the input."""
    GND = Port()
    """Pin 19: system ground."""
    DNU: ClassVar[list[Port]] = [Port() for _ in range(2)]
    """Pins 20 and 21: do not use, leave unconnected."""
    VSS = Port()
    """Pin 22: ground."""
    VDDD = Port()
    """Pin 23: internal 3.3 V regulator output; 1 uF and 2 x 100 nF."""
    VCCD = Port()
    """Pin 24: internal 1.8 V regulator output; 1 uF."""
    EPAD = Port()
    """Exposed pad: ground."""

    landpattern = (
        QFN(num_leads=24)
        .lead_profile(
            LeadProfile(
                span=Toleranced.exact(4.0),  # D = E = 4.00 BSC
                pitch=0.5,  # e = 0.50 BSC
                type=QFNLead(
                    length=Toleranced.min_typ_max(0.30, 0.40, 0.50),  # L
                    width=Toleranced.min_typ_max(0.18, 0.25, 0.30),  # b
                ),
            )
        )
        .pad_config(SMDPadConfig(soldermask=MASK_EXPANSION))
        .package_body(
            RectanglePackage(
                width=Toleranced.exact(4.0),
                length=Toleranced.exact(4.0),
                height=Toleranced.exact(0.60),
            )
        )
        .thermal_pad(
            rectangle(EPAD_SIZE, EPAD_SIZE),
            SMDPadConfig(
                soldermask=MASK_EXPANSION,
                paste=WindowSubdivide(padding=0.25, gridShape=(2, 2)),
            ),
        )
        .density_level(DensityLevel.B)
    )

    symbol = BoxSymbol(
        rows=[
            Row(
                left=[
                    PinGroup(VBUS_MIN, VBUS_MAX, ISNK_COARSE, ISNK_FINE),
                    PinGroup(CC1, CC2, FLIP),
                    PinGroup(D_PLUS, D_MINUS),
                ],
                right=[
                    PinGroup(VBUS_FET_EN, SAFE_PWR_EN, VDC_OUT, FAULT),
                    PinGroup(HPI_SDA, HPI_SCL, HPI_INT, GPIO_1),
                    PinGroup(DNU),
                ],
            )
        ],
        columns=[
            Column(
                up=PinGroup(VBUS_IN, VDDD, VCCD),
                down=PinGroup(GND, VSS, EPAD),
            )
        ],
    )

    def __init__(self) -> None:
        lp = self.landpattern
        self.pad_mapping = PadMapping(
            {
                self.VBUS_MIN: lp.p[1],
                self.VBUS_MAX: lp.p[2],
                self.VBUS_FET_EN: lp.p[3],
                self.SAFE_PWR_EN: lp.p[4],
                self.ISNK_COARSE: lp.p[5],
                self.ISNK_FINE: lp.p[6],
                self.HPI_INT: lp.p[7],
                self.GPIO_1: lp.p[8],
                self.FAULT: lp.p[9],
                self.FLIP: lp.p[10],
                self.VDC_OUT: lp.p[11],
                self.HPI_SDA: lp.p[12],
                self.HPI_SCL: lp.p[13],
                self.CC2: lp.p[14],
                self.CC1: lp.p[15],
                self.D_MINUS: lp.p[16],
                self.D_PLUS: lp.p[17],
                self.VBUS_IN: lp.p[18],
                self.GND: lp.p[19],
                self.DNU[0]: lp.p[20],
                self.DNU[1]: lp.p[21],
                self.VSS: lp.p[22],
                self.VDDD: lp.p[23],
                self.VCCD: lp.p[24],
                self.EPAD: lp.thermal_pads[0],
            }
        )
        self.D_PLUS.no_connect()
        self.D_MINUS.no_connect()
        for dnu in self.DNU:
            dnu.no_connect()
