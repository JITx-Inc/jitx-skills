---
name: jitx-interactive-schematic
description: "Use when the user asks to organize, tidy, clean up or rearrange the schematic of a JITX design from a script, so the result stays editable in the schematic viewer: split it into sheets by function, keep decoupling capacitors and pull-ups with their IC, split a large IC's units across sheets, fix sideways power or ground symbols, mirrored parts or four-way junctions, line symbols up, retitle or reorder sheets, or change which nets are drawn as wires and which as labels. Runs Python against a live design through jitx design session and jitx design exec with the d.schematic operations (place, move_group, move_group_to_sheet, split_symbols, merge_symbols, move_symbols_to_sheet, merge_groups, relayout_group, add_sheet, set_sheet_title, split_net, merge_nets), and reads the result back with the bundled report. Not for net names, reference designators, values or schematic templates, which are set in the design's code (jitx-circuit-builder), nor for exporting the schematic."
---

# JITX Interactive Schematic

Organize the schematic from a script, as edits to the schematic the runtime
holds. Everything moved here is moved as if dragged in the schematic viewer,
and the user can keep editing it there. The runtime saves the schematic under
`designs/<design>/design-info/`; that is the work.

A schematic is read by a reviewer checking connectivity and by an engineer
finding a circuit. Most of what makes it readable is convention, not
standard: signals flow left to right, rails sit above and ground below, one
function per sheet, each IC's support parts beside it, wires inside a group
and labels between groups. `references/organization.md` holds the rules, where
they come from, and what is a default rather than a rule.

## Scope

| Task | Skill |
|---|---|
| Move, turn, flip, group and regroup symbols; sheets, titles, order; labels; wires to labels and back; read back and check | this skill |
| Net names, net symbols (`Net(symbol=...)`), reference designators, values, circuit structure | `jitx-circuit-builder` |
| Symbols themselves (pin order, units, `BoxSymbol` layout) | `jitx-component-modeler` |
| Place and route in the board layout | `jitx-interactive-layout` |

The base `jitx` skill owns setup. `jitx.run` is experimental: check a refused
call's signature with `help(jitx.run.schematic.SyncSchematic)`.

## Ask first

Good teams differ on five points. Read the schematic first: run the report
and read every sheet's symbols, labels and checks in `state.json` and
`checks.json` (`references/api.md`, Reading the result). Then ask the
questions the user has not already answered, in one message. Give each
question a line "Default: ..." with the one choice you would take, said for
this design ("the buck and PHY power sheets first", not "early"). Then the
plan you would follow with those defaults:

- the sheets as a numbered list, from 1 as the viewer numbers them, in the
  order the defaults give, each with its title and what goes on it: each
  function with its support parts (a regulator's feedback divider, an IC's
  straps and decoupling) and, for an IC split by unit, which unit. Take
  which unit each part serves from `support_map` in `checks.json`, not
  from its name. Every part `support_off_sheet` lists goes on the sheet of
  the IC it serves in the plan; name it there;
- how each group will be drawn under the defaults: which nets get labels
  and which wires, decoupling in rows by rail under each power unit,
  pull-ups and straps at their pins (`fan` on a dense pin-out), a
  regulator left to right with its divider at the feedback pin;
- the drawing fixes you will make, stated as things you will do, not
  questions: a part away from the pin it serves, a group past the frame,
  repeated labels to join (`near_labels`), crossings to untangle, long
  wires. Four-way junctions are a check after the runtime's own pass:
  say you will list any it leaves, not that you will split them.

Then stop: change nothing until they answer. Take the defaults in
`references/organization.md` ("Ask the user") without asking only when the
user said not to ask or nobody can answer (an unattended run), and say so in
the report.

1. Labels or wires: label only rails, ground and nets between sheets, or also
   long runs and dense MCU pins?
2. How many sheets: as few as fit, or one function per sheet?
3. Connectors: with the function they serve, or on a sheet of their own?
4. Rails at the top and ground at the bottom of every group, strictly, or
   only where it does not fight left-to-right flow?
5. Where power goes in the sheet order: early, after any overview, or last?

Do not ask about the rules that protect connectivity (`organization.md`,
"Always"). Apply them.

## Session

```bash
mkdir -p .jitx
jitx design session my_pkg.main.MyDesign > .jitx/my_pkg.main.MyDesign.log 2>&1 & echo $! > .jitx/my_pkg.main.MyDesign.pid
jitx design session --ready my_pkg.main.MyDesign --timeout 150
jitx design exec my_pkg.main.MyDesign organize.py         # runs main(d)
jitx design exec my_pkg.main.MyDesign organize.py -f fix  # runs fix(d)
jitx design session --stop my_pkg.main.MyDesign
```

Starting, restarting and stopping a session, and keeping a script from
stalling it, work as in `jitx-interactive-layout` (Session): one session per
design, one `exec` at a time, `def main(d)` (not `async`), each `exec` under a
time limit sized to the step, end only the session whose pid you saved. A
sheet move can make the runtime lay sheets out again, which on a large design
takes minutes: give a step that moves groups between sheets a limit of ten
minutes or more, and wait for it rather than starting another.
The session runs one exec at a time and queues the rest. Ending an `exec`
command at its time limit does not stop its script: the session keeps
running it, and every exec sent after waits behind it. When a limit
passes, wait with `jitx design session --ready <design> --timeout 900`,
which returns once the script is done, then run the report; never end
the session to get past a slow step.

With a user watching, open the schematic viewer before the first batch:
`jitx ui open --schematic --design <design> &` (base `jitx` skill,
Visualizers).

## Operations

Positions are page positions in integer grid units from the page's SW corner;
rotations are 0, 90, 180 or 270 counter-clockwise; `flip` mirrors across the
vertical axis. Targets come from a capture: `d.capture()`, then
`Schematic.of(d)` (`references/api.md`).

| Operation | Does |
|---|---|
| `place(symbol, (x, y), rot, flip=, sheet=)` | Move or turn one symbol unit; `sheet=` moves it to another sheet in a group of its own |
| `move_group(group, (x, y), rot, flip=)` | Move a group and everything in it; `(x, y)` is its SW corner |
| `move_group_to_sheet(group, sheet)` | Move a group to another sheet, or one past the last to add a sheet |
| `split_symbols(symbols)` | Take units out of their groups into a new group, one per source group, keeping positions |
| `merge_symbols(symbols)` | Put units on one sheet into one group |
| `move_symbols_to_sheet(symbols, sheet)` | Move units to another sheet as a new group |
| `merge_groups(groups)`, `split_group(group)`, `reparent_group(group, parent)` | Regroup |
| `relayout_group(group)` | Let the runtime lay out a top-level group's contents again; compacts a group whose units were split out |
| `replicate_group(sources, targets)` | Draw repeated sub-circuits the same way |
| `organize_ports(group or symbol)` | Pull in a symbol's port wiring |
| `place_label(label, (x, y), rot)` | Move a label or net symbol at a wire's end |
| `split_net(wire)`, `merge_nets(labels)` | Draw a wire as two labels; draw labelled pieces as one wire |
| `add_sheet(after=)`, `delete_sheet(i)`, `set_sheet_title(i, text)` | Sheets |

- `with d.schematic.batch() as b:` sends edits together, in order, all or
  nothing; a refusal raises `RequestRejected` naming the edit.
- Placements and group moves keep ids. Every other edit (splits, merges,
  sheet moves, regrouping) can renumber them: capture again before the next
  edit that names a wire, label or group, and never put two such edits in one
  batch.
- A captured object is only valid for the capture it came from. Capture once
  per step and look everything up in that one capture.

## Bundled scripts

```bash
jitx design exec <design> <skill>/scripts/schematic_report.py              # state.json, checks.json
jitx design exec <design> <skill>/scripts/schematic_report.py -f baseline  # record the drawn netlist
python <skill>/scripts/schematic_align.py <design> ls                      # names and positions
```

- `schematic_report.py` writes the state and runs the checks below. Its
  first run records the netlist as drawn; run it before your first edit.
  It keeps the baseline and step log in
  `.jitx/interactive-schematic/<design>/`; to start a design over, move
  that folder aside first.
  `checks.json` also holds `support_map`: for each pull-up, strap, crystal,
  load capacitor or transistor, the IC units it connects to through a
  signal net (`U2` or `U2/1`). Plan sheets from it. Its summary's
  `since_last` lists the checks that got worse or better since the run
  before, and `changed_sheets` the sheets whose symbols changed. Its
  `cost` is one number for the whole layout, lower is better: a weighted
  sum of wire corners, crossings, wire length, net labels and net
  symbols (counted alike), symbols that line up with no other, sheets, drawing area, empty frame area and
  symbols past the frame. `terms` shows which part of it is largest,
  and `cost_before` is the run before's total.
- `schematic_align.py`: `apply(d, *ops)` runs a list of edits from as few
  captures as they allow: `("place", "R12", (x, y), rot)` (a fifth item
  flips), `("label", "GND#2", (x, y))` or `("label", ("GND", x, y), (x2,
  y2))`, `("merge", label)` and `("split", "PVDD_SW", (x, y))`. Places go
  in one batch, then label moves from a fresh capture (name a label by
  where it is after the places); each merge and split then captures
  again. `merge` on one label joins its piece to the nearest piece of its
  net; `merge_nets` given several labels deletes all of them. Use it for any step that places parts or labels by
  coordinate, rather than a loop of your own. A label that sits on a wire
  (`items` marks it `on_wire` in its `text`) moves with the wire: merge it,
  or move the wire's parts.
- `schematic_align.py`: `items`, `find`, `names`, and `align(d, "x"|"y",
  *names, step=)` and `rotate(d, *names, angle=)` to line things up in rows
  and columns. Names: `U2`, `U2/1` (a unit), `phy.ldo` (a group), `phy@U2`
  (one of several groups with the same name), `GND#2` (a label).
  `at_pins(d, "U2/1", "R8", "R1*")` puts each pull-up or strap resistor on
  a short straight stub out from the IC pin it serves; use it where the
  pins it serves are 4 or more grid units apart. Where they are closer
  (a box symbol's pins are 2 apart), use `fan(d, "U2/1", "R11", "R15",
  ...)`: each part stands upright in its own column, pull-ups in a row
  above the pins with the rail at the top, pull-downs in a row below with
  ground at the bottom, ordered so their wires do not cross; call it once
  per side of the IC. Move other parts off that side of the IC first: if
  any are in the way, the last line `fan` returns names them, and the rows
  end up far out with long crossing wires. `divider(d, "U1", "R2", "R3", "C13")` stands a
  feedback divider in a column beside the pin it feeds, rail resistor on
  top, a feed-forward capacitor named after them beside it, merges the
  divider's group into the IC's when they differ, wires the shared net to
  the pin and gives the rail and ground ends labels of their own; `pack`
  the sheet after, since the merge can put the group past the frame.
  `join_labels(d)` joins each cluster the report lists in `near_labels`
  with wire under one label. `untangle(d, sheet=2)` tries every group
  and box symbol on the sheet flipped and every two-pin part on its side
  turned end for end, and keeps each change that lowers the crossings
  without raising the cost; `untangle(d, "J1", "R12", ...)` tries only
  those named. Flipping a box symbol or a group is how most crossings go
  away: its pins face the other way and its text stays upright. Where a rail
  wire crosses other wires (`rail_crossings`), `rail_labels(d, "R2")` gives
  that pin its own label instead (`label_ends(d, "V3V3", "R8", ...)` for one net). Not for decoupling: a power unit has more capacitors than
  rail pins. `decap_rows(d, "U2", "C34", "C1*", ...)` puts them in a row
  per rail under the unit, each upright with ground at the bottom, in the
  order named (by reference designator); `at=(x, y)` starts the rows there instead
  (a regulator's input capacitors left of it, output capacitors right of
  its inductor). A label on a capacitor pin moves with it: rail labels
  above, ground labels below; `join_labels` then leaves one rail label
  and one ground label per row. `undo(d)` puts every symbol back where
  the report before last found it; it does not take back merges, splits
  or sheet moves (`merge_groups` also nests one group inside the other),
  so make those in a step of their own. `keep(d, "why")` keeps a step the
  report said to undo.
- `schematic_pack.py`: `pack(d, sheet, [groups..., "|", ...])` puts whole
  groups on a sheet in rows, clear of the frame and title block, and refuses
  when they do not fit; `plan_sheets(sizes, frame)` splits groups, in
  order, into sheets that fit; `delete_empty_sheets(d)`.

Load them in your own script with
`globals().update(runpy.run_path("<skill>/scripts/schematic_align.py"))`.

## Read back after every step

Accepted is not done: the runtime pushes groups apart and reroutes wires
after each edit. A step is one batch or one helper call. After each step:

1. Run the report. Read `next`, `cost` against `cost_before`,
   `since_last` and the checks below.
2. For every sheet in `changed_sheets`, read its checks in `checks.json`
   against `checks-prev.json`, and its symbols, labels and wires in
   `state.json`: is it easier to follow than before the step?
3. If `next` says `undo` (the cost or `near_labels`, `label_clash`,
   `wires_through_symbols` or `group_overlaps` rose), or the sheet reads
   worse, undo the step (`undo`, then the report again) and try another
   move. Keep a step `next` says to undo only when you can name a reason:
   `keep(d, "the reason")`. After a merge, split, regrouping or sheet
   change, which `undo` cannot take back, a rise in cost alone is kept,
   and `fix` names a watched check that rose: repair it in the next step. `stop` means the netlist changed: undo,
   always. Until you call `undo` or `keep`, the helpers refuse the next
   edit, and the next report marks the step `unanswered`.
   Then, for each sheet in `untangle_sheets` (crossings above zero), run
   its `untangle(d, sheet=)` as a step of its own, unless you ran it on
   that sheet since its last change.
4. The report adds one line per run to `step_log` (`steps.jsonl`): cost
   before and after, what got worse and better, the sheets, `next`, and
   `undo` and `keep` add their answers. Hand it in with, for each line,
   the step that ran.

Looking once at the end finds problems too late to undo them one by one.

The checks:

| Check | Means | Do |
|---|---|---|
| `netlist_changed` | a drawn net gained or lost a pin since the baseline | Stop; undo the step that did it |
| `unlabelled_pieces` | a net drawn in pieces with a piece that carries no label | Label it, or merge the pieces |
| `four_way` | four or more wire ends meet at a point | Move a symbol or label one or two grid units so the joint becomes two T-junctions |
| `mirrored_transistors` | a transistor or MOSFET drawn mirrored | Turn it back; a mirrored P-channel reads like an N-channel |
| `mirrored` | a drawn symbol (a diode, a regulator drawn as such) drawn mirrored; box symbols and R, C, L and FB parts are not listed, since flipping one is a normal move | Unmirror it; rotate it if its pins must face the other way |
| `ground_not_below` | a capacitor or resistor on ground drawn with ground at its top or side | Turn it so ground is at the bottom (`rotate`) |
| `turned_net_symbols` | a ground or supply symbol not at rotation 0 | Turn it back to 0 |
| `wires_through_symbols` | a wire crosses a symbol body | Move the symbol or its group |
| `group_overlaps`, `off_frame` | groups overlap, or reach past the sheet frame | `pack`, or split the sheet by function. A symbol in `larger_than_sheet` cannot fit any sheet: say so, and that splitting it into units is a change to its component in code (jitx-component-modeler) |
| `tight_gaps` | two groups closer than 4 grid units | Move them apart; leave an even gap between groups |
| `sheet_balance` | a sheet's groups sit off-centre, or a group lines up with no other | Move the groups so they line up at an edge or centre and sit centred in the frame |
| `support_off_sheet` | a decoupling capacitor, pull-up or similar is on a sheet without its IC | Move it to its IC's sheet. If your sheet plan put it there, change the plan |
| `support_far` | a support part more than 30 grid units from the unit it serves (`support_map`) | Move it next to that unit (`at_pins`, `decap_rows`) |
| `rail_crossings` | a rail or ground wire crosses other nets' wires, with the two-pin parts on that wire | When the user wants labels for rails and ground: `rail_labels` on the resistors it names (a row of pull-ups or pull-downs), so each ends in its own label. On a decoupling row, move the row instead |
| `crossings` | two wires of different nets cross without a dot. `lattice` marks a crossing of two straight runs, clear of bends: a clean grid of straight wires, aligned parts and aligned labels reads well and may cost crossings to give labels room. `tangled_crossings` are the rest, near a bend, and only they count in the cost and in `untangle_sheets` | For tangled crossings, run the call `untangle_sheets` gives for each sheet. Then start with the nets in `crossing_nets`; move a part so its pins face the pins they connect to, in the same order. Keep each change that lowers the count, undo the rest. Avoid every crossing you can |
| `near_labels` | labels of one net close together in one group | `join_labels`: one label per cluster, wire for the rest. Too many labels is the most common complaint about a schematic |
| `long_wires` | a wire to a pin longer than a quarter of the frame's width | Move the part next to the pin it serves (`at_pins`, `fan`, `decap_rows`). If it serves pins far apart, label both ends (`split_net`) |
| `sparse_sheets` | a sheet's groups cover under a third of its frame | Information only. The frame size is the design's paper size, a `jitx.paper.Paper` field on the design class; mention it if the user asks about the drawing's size |
| `label_clash` | label text runs over another label, a symbol, or a symbol's reference or value text | Move the label (`align`, `place_label`) |
| `text_clash` | a symbol's reference or value text runs over another symbol, its text, a label, a wire, or past the frame | Move the symbol, or what its text runs over, a grid unit or two; turn a two-pin part so its text sits clear |
| `crowded_labels` | label text with less than a grid unit of clear space to another label or a wire of another net | Give it room: move the label out along its wire, or the wire's part, so labels sit in an aligned column clear of other wires |
| `bent_label_wires` | a wire that ends at a label and bends, where the label is within 3 grid units of the line of the wire's other end | Move the label (`place_label` or `apply`) in line so the wire runs straight |
| `labels_near_wires` | a label within 3 grid units of a wire of its own net in another piece | Join it to that wire (`merge`) and drop the label |
| `tiny_jogs` | a wire segment of 1 or 2 grid units between two bends | Nudge a part or label so the jog goes; a larger, clear bend reads better than a small jog |
| `ground_runs` | a ground wire that steps down and across past its parts (two or more bends, 6 across and 4 down) | Give each part or row its own ground symbol below it (`label_ends(d, "GND", ...)`, `split_net`) |
| `heavy_wires` | one wire joining two or more pins of an IC to two or more two-pin parts, over 20 grid units | Split it by weight (`split_net`): a label at the IC's pins and one on the parts. Keep a wire when one end is a single pin |
| `turned_boxes` | an IC, connector, ESD part or test point at a rotation other than 0 | Try rotation 0: text upright, ground pins down, and parts such as an ESD device line up with the connector they protect. Keep it when it costs a bend or two and no tangled crossing. Preferred, not required |
| `same_sheet_labels` | a signal net drawn with labels that stay on one sheet | When the user wants wires inside groups, `merge_nets` its labels |
| `label_balance` | wires and labels per group | Compare with the user's answer on labels |
| `unaligned_rows` | two-pin parts on the same pair of nets as others on their sheet that sit outside the largest row or column of them | Move each onto the row (`align`), then repair the rails (`rail_shape`, below) |
| `sideways_pins` | a two-pin part whose wire leaves its pin sideways or doubles back | Turn it a quarter turn (`rotate`) |
| `parallel_wires` | one net drawn as two parallel wires side by side, each a bus (a rail split in two) | Move the parts on one of them so both meet one wire, or nudge the row so the runtime routes one wire |
| `far_labels` | a label at the end of a wire longer than 15 grid units from its pin | Move the label next to its pin (`place_label`), or move the part to the label |
| `lying_dividers` | a resistor divider between a rail and ground with a resistor lying on its side | Stand both upright between the rail and ground, in line with the capacitors on those rails (`divider`) |
| `labelled_partners` | a two-pin part joined by labels to the one pin of a box symbol its net reaches | Put the part beside that pin, turned to face it, and `merge_nets` so it is wired straight to the pin. Several on one side of the box form an aligned column |
| `rail_shape` | per rail or ground net and sheet: wires, corners, length | Compare before and after a move with `rails_worse`. The runtime reroutes the rails after every move; when a rail got worse, nudge the moved part or its neighbours a grid unit at a time until it is no worse, and undo the move if it cannot be repaired |
| `kinks_added` (summary) | nets of any kind that gained corners since the run before | A move reroutes every net the moved parts touch, not only the rails. Nudge each part on a listed net one grid unit out and back; the router redraws it. Stop once the net is back to its old corner count |
| `mixed_long_runs` | an IC unit whose long runs to two-pin parts on its sheet are partly label pairs and partly long wires | Make them all labels or all wires: when one becomes a label pair, label the other long ones in that area too |
| `decap_far` | a capacitor on a rail that reaches only one IC pin, far from that pin | Put it beside that pin, turned to face it |
| `same_part_bends` | a wire between two pins of one part that bends: connector units facing away from each other, or a loop around a symbol | Turn and mirror the units so the pins face each other and the wire runs straight; for a loop around one symbol (an ESD part's pass-through pins), label both pins |
| `branches_one_side` | a connector pin whose net feeds two or more series parts, all on one side of it | Put the connector in the middle and run each branch outward, one to each side, on one straight line |

The runtime removes four-way junctions when it lays a sheet out and warns
when it cannot, so `four_way` lists only what it left. The report reads
each symbol's drawing, its body and its reference and value text, from the
schematic, so the checks measure what a reader sees on the sheet.

## Organize

1. Baseline: run the report before any edit. Read the sheets, groups and
   symbols; list the functions the design has (each regulator, each IC with
   its support parts, each connector, each interface).
2. Ask the five questions (above). Plan the sheets: which functions go on
   which sheet, in what order, with titles. Split a large IC by unit: its
   power unit with its decoupling on one sheet, signal units with the
   circuits they talk to. Plan by function; never cut a group by position.
3. Regroup: `split_symbols` and `merge_symbols` or `merge_groups` until each
   group is one function, then `relayout_group` on groups whose contents
   were taken from elsewhere.
4. Arrange inside each group: the IC in the middle, inputs left and outputs
   right, rails above and ground below.
   - Decoupling capacitors in a row per rail right under the power unit,
     in reference designator order, wired to their rail (`decap_rows`). A few
     capacitors wired straight to the rail are fine. When many share the
     same nets, arrange them as a grid of a few equal groups, each wired
     to its own rail and ground labels, the groups aligned with each other.
     Split the set by consecutive designators (C17-C24, then C25-C32), not
     by value.
   - A label for a row's shared net sits at the end of the row, turned to
     match the row.
   - After every move, compare `rail_shape` before and after. Moving a
     part reroutes its rails; repair them with small nudges before going
     on (`rails_worse` names the rails that got worse). Moving a block
     reroutes every net it touches: check `kinks_added` too. Re-placing
     a part where it already is also makes the router redraw a kinked
     wire.
   - Match units exactly: `U2` names the first unit only, `U2/1` the
     second; a pattern on `U2` alone also hits `U2/1`.
   - A script cannot draw or drag a wire; the runtime routes every
     wire. When the router draws a staircase (a ground bus under
     staggered parts) that moving parts and labels does not straighten,
     leave it and tell the user it needs a drag in the viewer.
   - A regulator left to right: input capacitors (`decap_rows` with
     `at=`), the regulator, its feedback divider standing upright between
     the rails and its feed-forward capacitor beside it, at the feedback
     pin (`divider`), the inductor, output
     capacitors (`decap_rows` with `at=`). When the boot capacitor's
     pins (SW and CB) sit on either side of the feedback pin, a wire
     out of FB crosses it: keep FB's label at the pin, stand the boot
     capacitor past the end of that label, and wire the divider on the
     output rail with an FB label of its own.
   - One capacitor each on several rails whose pins are next to each
     other (AVDD, VR_DIG, DVDD): put the capacitors in a row beside the
     pins at heights a step apart, so the wires nest as L shapes, with
     ground ends labelled. `decap_rows` stacks one row per rail and can
     land them on the IC.
   - A reset or boot circuit with switches and test points on adjacent
     IC pins: `split_symbols` it into a group and `relayout_group` it.
     Switch and test-point boxes are drawn larger than their body in the
     report, so placing them by hand next to the pins can join nets.
   - Pull-ups of one IC in one aligned row on one rail wire with one
     label, each dropping straight to its pin; pull-downs and other
     small parts to ground likewise in one row on one ground wire under
     the IC. Crossings between these drops and the IC's pin wires are
     fine: the user prefers the aligned rows. A part with labels on
     both ends and no wire reads as floating; put it in a row instead.
   - A strap pin with both a pull-up and a pull-down is a divider. Put
     several of them in a group of their own (`split_symbols`) as a
     block of divider columns: pull-ups in a row on one rail wire,
     pull-downs in a row on one ground wire, each strap net labelled on
     its middle wire, and the IC with a label on each strap pin. `fan`
     on such pins crosses its own wires.
   - Consecutive pins of an IC on the same rail share one wire and one
     label, when that wire runs straight. A wire that bends and jogs
     across the pins reads worse than a label on each pin. An IC with
     many pins on one rail (nine 3V3 pins) gets one label for them.
   - In one area, long runs are all labels or all wires
     (`mixed_long_runs`).
   - A support part sits by the pin it serves: a feed-forward capacitor
     by the feedback pin, a reset RC by the reset pin, a capacitor on a
     dedicated supply pin beside that pin (`decap_far`). A boot or strap
     circuit hangs from its rail in one column: the capacitor and
     resistor below the rail wire, the switch below them. Pull-ups of a
     small IC can lie on their side, stacked beside it.
   - Ground along the bottom: when the crystal's load capacitors, a
     switch and the IC's ground pins sit near one line, join them with
     one ground wire along the bottom instead of a ground label each. A
     long ground wire along the bottom is as good as a rail along the
     top.
   - A crystal at the IC's clock pins, its two nets drawn as nested L
     shapes that do not cross; move the crystal up or down until they
     don't.
   - Connector halves (a USB-C part's two units) sit side by side,
     turned and mirrored so their pins face each other and pairs like
     USB_DP run straight across the gap (`same_part_bends`). Mirroring is
     a normal move for box symbols and passives.
   - When one input splits into branches (a diplexer's common jack into
     a low-pass and a high-pass filter), put the input in the middle and
     run the branches outward on one straight line, ground along the
     bottom of each half (`branches_one_side`). Two branches stacked on
     one side read as two separate circuits.
   - A capacitor on one pin of a box symbol sits beside that pin, turned
     to face it and wired straight to it. When pins are too close for a
     column without the value text overlapping, stagger the parts along
     their wires; keep the wires straight.
   - Small support circuits (a regulator's divider, its switch-node
     chain) are blocks of their own, joined to the rest by labels at
     their ends. Supply on top, ground at the bottom.
   - Repeated sub-circuits (four microphones, each with its capacitor,
     ESD diode and series resistor) are one group each: `split_symbols`
     each set, `relayout_group` each new group, then `move_group` them
     into a grid. Rearranging parts inside one big shared group leaves
     its labels where they were, and the router loops the shared rails
     across the whole group. `label_ends` costs one capture per part;
     on a large design, splitting into groups is faster.
     `replicate_group` copies a layout only between instances of one
     circuit. On blocks split out of one circuit it changes nothing and
     gives no warning: lay out one block, then place the others from the
     same offsets to their IC.
   - Parts with one part number can use different pins (two ESD arrays
     with K1 and K2 swapped). Read each part's `pin_nets` in `state.json`
     before turning a set of them the same way.
   - The report's pin positions can be a grid unit off from where the
     runtime ends the wire. After placing a part on a pin's row, read its
     wires in `state.json`: a wire with a one-unit leg at the part is a
     jog. Move the part one unit to remove it.
   - A series resistor on a box symbol's pin, with labelled pins 2 apart
     on either side, goes past the end of the longest neighbouring label,
     on a straight wire from the pin. Next to the pin it covers the
     neighbours' labels.
   - To wire a capacitor to an IC pin that carries the runtime's label,
     `merge_nets` that label with the capacitor's label. The pin's label
     stays: `place_label` it above the capacitor.
   - Series parts between a connector and labels (AC-coupling capacitors
     on a connector's lanes, pins 2 apart) go in the connector's group:
     `merge_groups` the connector's group and theirs, then
     `relayout_group`. The runtime stands them in a staircase beside the
     connector, wired to its pins, with the labels on the far side.
     Placing them by hand at pins 2 apart is cramped.
   - Wires that loop around a connector to join its ground pins:
     `relayout_group` the connector's group first. It draws each ground
     set as a comb with one symbol. `rail_labels` there leaves the
     symbols where the loop ran, with jogs.
   - A part moved with `place` leaves its labels behind: move them
     (`place_label`) or `merge_nets` them in the same step.
   - A single crossing that reads clearly is fine when removing it would
     make the layout unwieldy.
   - Where a pull-up must sit at its own pin instead (a strap on a dense
     pin-out), use `at_pins` or `fan`. Then, when the user wants labels for rails,
     `rail_labels` on the resistors `rail_crossings` names.
   - Then `join_labels`, so each cluster of one net's labels keeps one,
     and `untangle(d, sheet=)` each sheet in `untangle_sheets`.
   See `organization.md`, Groups.
5. Sheets: `pack` each sheet's groups in reading order; titles with
   `set_sheet_title`; remove sheets left empty.
   - A part drawn as many units (an FPGA's banks, a memory's channels),
     each unit in a group of its own: keep the units in unit order.
     `plan_sheets` on their sizes, then `pack` each sheet's list with the
     same `margin` and `gap` (6 and 5 fit more per sheet).
   - `pack` measures a group by its box. A group with a few parts far
     from the rest can refuse a sheet that looks half empty: move those
     parts in, or split the group by function.
   - A block still wider than a sheet after `relayout_group` (a battery
     charger with its protection ICs and FETs): `split_symbols` it by
     function, `relayout_group` each half, and `pack` the halves.
6. Labels and wires per the user's answer: `merge_nets` to draw labelled
   pieces in one group as a wire, `split_net` to break a long wire across a
   group into labels. Place labels on short stubs, aligned, each wire
   running straight into its label.
   - Split a wire by the weight on each side: when both ends carry several
     pins or parts (four supply pins of an IC and a row of capacitors),
     split it into a label at the pins and one on the parts, so the area
     is not a busy cluster (`heavy_wires`). Keep the wire when one end is
     a single pin.
   - Ground as a symbol under each part or row, not one wire stepping down
     and across past other parts (`ground_runs`).
   - Labels need room: an aligned column of labels clear of other wires,
     even when that adds crossings, as long as the crossings form a clean
     lattice of straight wires (`crowded_labels`, `crossings`). Labels of
     related nets (`AMP_CTRL.pdn`, `AMP_CTRL.fault`) line up in one
     column. Turn a label upright where it would otherwise take width the
     area does not have.
   - Too many labels on one side of an IC is hard to read. A boot or
     bypass capacitor between two nearby pins of an IC sits beside those
     pins, wired to both, even when its wires cross a pin wire between
     them, rather than two label pairs.
   - Repeated channels (an amplifier's A and B outputs, each with its boot
     capacitors, filter inductor and connector) are drawn the same way,
     mirrored about the line between them.
   - Rotation 0 for ICs, connectors, ESD parts and test points when it
     costs a bend or two (`turned_boxes`). An ESD part beside a connector,
     at rotation 0, lines its signals up with the connector's.
7. Read back after every step (above), keeping the step log.
   Read every sheet's checks once more before calling it done.

## Edit

When the user has arranged parts by hand and asks for something on top,
treat their placements as fixed. Change only what was asked and what the
request forces, and say what that was. Do not rerun earlier organizing
scripts: they would undo the user's work.

## Done

- Empty: `netlist_changed`, `unlabelled_pieces`, `mirrored_transistors`,
  `turned_net_symbols`, `wires_through_symbols`, `group_overlaps`.
- `off_frame` empty except a symbol in `larger_than_sheet`, reported.
- `support_off_sheet` empty, except a part that does not serve that IC (it
  serves a connector or another IC): name the part and what it serves.
- `ground_not_below` empty when the user wants rails up and ground down
  strictly; otherwise each one left sits on a straight rail that turning
  would tangle, and you name it.
- `support_far`, `label_clash`, `text_clash` and `tight_gaps` empty; `sheet_balance`
  empty, or each sheet left is named with why; `same_sheet_labels` empty when
  the user wants wires inside groups; `crossings` reported with its
  count before and after.
- `four_way` empty. For each one left, say what you moved to split it and
  why that failed. One may stay on a small net where splitting it would
  make several T-junctions and there is no better place for the joint.
- Every sheet titled by its function and its checks read.
- `near_labels` and `long_wires` empty, or each one left named with why.
- `mixed_long_runs`, `decap_far`, `same_part_bends` and
  `branches_one_side` empty, or each one left named with why.
- `tiny_jogs`, `bent_label_wires`, `labels_near_wires`, `ground_runs`,
  `heavy_wires`, `crowded_labels` and `turned_boxes` empty, or each one left
  named with why.
- `crossings`: every sheet in `untangle_sheets` had `untangle(d, sheet=)`
  run on it after its last change; report the tangled count at the start
  and at the end, and the lattice crossings left.
- `rail_crossings` empty when the user wants labels for rails and ground,
  except decoupling rows, each named.
- Report: the answers to the five questions (or the defaults taken), the
  sheet plan with titles, what was regrouped, `steps.jsonl` with each
  line's step and kept or undone, the checks
  and their counts, what you read, and what you did not change and
  why. Do not say done
  while a check above fails; say what is left.
