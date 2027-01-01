# Organizing a schematic

Few of these rules come from a standard. IEEE 315 is a symbol catalogue,
ASME Y14.44 covers reference designators, and IEC 61082-1 lists layout
clauses without fixing them. Vendor reference schematics (ST, TI, NXP,
Raspberry Pi) and style guides (Altium, Circuit Cellar, *The Art of
Electronics*) agree on a core set and call it guidance. Apply the core set,
and ask the user about the points where they differ.

## Always

These protect how a reader understands connectivity. Apply them without
asking.

- Symbols sit on the grid. Every position the operations take is a whole
  grid unit, so this holds unless a symbol came in off grid.
- A crossing without a dot is not a connection. Four wires meeting at one
  dot read like a crossing; the runtime splits these into two T-junctions
  when it lays a sheet out, and the report lists any it could not
  (`four_way`). Shift a symbol or label one or two grid units to split one.
- A net broken into labels carries the same label at every piece. The
  report lists pieces without one (`unlabelled_pieces`).
- Text is never mirrored. The viewer keeps a box symbol's pin names upright
  when the symbol is mirrored, so mirroring a box symbol only moves its pins
  to the other side, which is fine. Drawn symbols are different: transistors
  and MOSFETs keep their usual orientation, since a mirrored P-channel
  MOSFET reads like an N-channel; NPN emitters usually point down, PNP
  emitters up. Turn a drawn symbol rather than mirror it.
- Supply symbols point up and ground symbols point down, never sideways.
  At rotation 0 they are drawn that way.
- No wire runs through a symbol or its text.
- The drawn netlist does not change. Every operation here moves drawing,
  not connectivity; the report compares the pins each net reaches with the
  baseline (`netlist_changed`).

Where two rules pull apart, the one that keeps the wiring clean wins: a
row of capacitors on one straight rail reads better upside down than
upright in a tangle.

Composition counts once each group is right: groups lined up on common
edges, even gaps between them, the content spread over the sheet rather
than packed in one corner, and the same decoupling style on every sheet.

## Groups

A group is one function: an IC and its support parts, a regulator, a
connector and its protection. Wires leave a group only to reach another
group.

- Keep each IC's decoupling capacitors, pull-ups, crystal and load
  capacitors beside it, on its sheet. Never collect passives on a sheet of
  their own.
- Decoupling: one row per rail, under or beside the pins it serves, the
  rail wire above the row and ground below, largest value first. Rows in
  reference designator order tangle the wiring; sort by net first.
- Pull-ups and strap resistors each at the pin they serve, on a short
  stub level with it, lined up in a column beside the pins. A stack of
  resistors away from the pins, wired back to them, tangles.
- An IC's own regulator parts (an external pass transistor its LDO pin
  drives, that transistor's pull-up and the output capacitors) belong with
  the IC's power unit, not on a regulator sheet of their own.
- Crystal and load capacitors as one cluster at the IC's clock pins.
- Regulator, left to right: input capacitors, regulator, feedback and
  compensation network at the feedback pin, output capacitors. A second
  regulator of the same kind is drawn the same way (`replicate_group`).
- Signal flow left to right: inputs and input connectors on the left,
  outputs on the right. IEC allows the reverse where it helps the layout.
- Rails at the top of the group, ground at the bottom.
- Test points beside the net they probe.
- Spacing: at least one grid unit between symbols, labels and pins,
  preferably two; whitespace between groups. Do not spread a group so far
  that its wires clutter the sheet.
- Line up symbols that belong together in rows and columns
  (`schematic_align.py`): a row of capacitors at one height, a column of
  pull-ups at one x, labels on stubs at one x.

## Sheets

- One function per sheet, titled by function ("3.3 V buck", "PHY power"),
  never by reference designator.
- Sheet count follows the functions, not the part count: a board of about
  30 parts fits one sheet; vendor boards use 5 to 9 sheets, a processor
  board 20 or more. About 60 symbols is a full A4 sheet; split along a
  function boundary before that, never through a regulator or a decoupling
  group.
- Split a large IC by unit: the power unit with its decoupling on one
  sheet, each signal unit with the circuits it talks to.
- Mounting holes and other parts with no net go on the first sheet or an
  overview sheet.
- Put sheets that share many nets next to each other, and their labels on
  the facing edges.

## Wires and labels

- Wires inside a group. Labels for rails, ground, nets between sheets, and
  long runs between groups.
- A label sits on a short stub at the pin, aligned with its neighbours, not
  at the end of a long dangling wire.
- Labels of one net close together in one group are clutter: join them
  with a wire and keep one label (`near_labels`). A rail row of
  capacitors gets one rail label and one ground label, not one per
  capacitor.
- Avoid wires that cross without a dot. Flip a box symbol (its text stays
  upright), turn a part end for end, or move it so its pins face the pins
  they connect to in the same order.
- A long wire that reaches one part means the part is in the wrong place:
  move it to its pin (`long_wires`).
- The most common reviewer complaint is "label soup": blocks joined only by
  labels, so the reader cannot see where a net goes. Pull-ups hidden behind
  labels draw the same complaint.
- A measurable target from the Raspberry Pi CM4IO files: power and analog
  groups are almost all wire (about 100 wires to 5 labels per sheet), and
  dense MCU pin-out sheets use about one label for every two wires. Read
  `label_balance`: a power group that is mostly labels should become wires
  (`merge_nets`); an MCU sheet of long crossing wires should become labels
  on stubs (`split_net`).

## Ask the user

Ask these once, before the first change. When you cannot ask, take the
default and say so in the report.

| Question | One side | Other side | Default |
|---|---|---|---|
| How readily do wires become labels? | Reviewers: wires everywhere except supplies and references | Altium, CATI: labels cut clutter, suit multi-function MCU pins | Labels for rails, ground and nets between sheets; wires inside groups |
| How many sheets? | As few as fit, one page if it can | One function per sheet | One function per sheet; a design of under about 40 symbols stays on one |
| Where do connectors go? | With the function they serve (Raspberry Pi) | On a sheet of their own (ST, TI, NXP expansion headers) | With their function |
| Rails top and ground bottom, strictly? | Always (Altium, *The Art of Electronics*) | Can fight left-to-right flow | Yes, except where it would fold the signal path |
| Where does power go in the sheet order? | Early, after any overview (NXP, TI) | Last (Raspberry Pi) | Early |

## Out of reach

The operations cannot change net names, reference designators, value text,
notes, the title block, sheet size (the design's `paper` field,
`references/api.md`), or the symbols themselves. Hierarchical
sheet symbols, buses and off-page connector graphics are not drawn; labels
stand in for them. Where one of these is what the schematic needs, name it
in the report for the user to change in the design's code.
