# Interactive schematic API reference

Signatures from `jitx.run.schematic` and the capture types in
`jitx.schematic`. The module is marked experimental; when a call is refused
with an argument error, read the installed source
(`python -c "import jitx.run.schematic, inspect;
print(inspect.getsource(jitx.run.schematic.SyncSchematic))"`).

## Imports

```python
from jitx.schematic import (
    Schematic, Sheet, SchematicGroupLayout, WireCluster, Wire, Junction,
    NetLabel, NetSymbol, GRID_SIZE,
)
from jitx.run.schematic import SymbolPlacement
from jitx.run.layout import RequestRejected
from jitx.symbol import Symbol, Pin
from jitx.component import Component
from jitx.inspect import visit
from jitx.transform import Transform, IDENTITY
```

## Script shape

```python
def main(d) -> dict:
    d.capture()
    s = Schematic.of(d)
    phy = next(g for g in s.sheets[1].frame.groups if g.name == ("phy",))
    with d.schematic.batch() as b:
        b.move_group(phy, (20, 60))
        b.set_sheet_title(1, "PHY")
    return {"sheets": len(s.sheets)}
```

`exec` prints the return value as JSON. Keep it small; write bulk data to a
file under `.jitx/`.

## The capture

`d.capture()` reads the design back, schematic included; `Schematic.of(d)`
then returns it.

- `Schematic.sheets`: `Sheet`s in order, each with `index`, `title` and
  `frame`.
- `Sheet.frame`: a `SchematicGroupLayout` whose transform places the frame's
  SW corner on the page and whose `width` and `height` are the frame's. Its
  `groups` are the sheet's top-level groups. The frame is not a group: the
  group operations refuse it.
- `SchematicGroupLayout`: `name` (the parts of its name after its parent's,
  e.g. `("ldo",)`; empty for the group holding the design's own parts),
  `width`, `height`, `transform` (SW corner, relative to the parent's SW
  corner), `symbols`, `annotations`, `clusters`, `groups`.
- `WireCluster`: the `wires`, `junctions` and `label` of one connected piece
  of a net. `d.nets.find(cluster)` gives the net; `.name` its name.
- `Wire`: `points`, and `start` and `end`, each a `Pin`, `Junction`,
  `NetLabel` or `NetSymbol`.
- A symbol in a group is the component's own `Symbol`, with its transform
  set.

Every transform is relative to the group around it. A page position adds
them up from the frame: `page = frame.transform * group.transform * ...`,
and a symbol's is `page * symbol.transform`. Pins:
`visit(symbol, Pin, transform=page * symbol.transform)` gives each pin's
trace, and the pin's connection point is `trace.transform * pin.at` moved
`pin.length` along `pin.direction`.

Which component and unit a captured symbol belongs to is not on the public
API: the bundled scripts read it from `jitx._translate.symbol`
(`SymbolComponent.get(symbol).component`, `SymbolUnitIndex.get(symbol).index`).
Use `schematic_align.py`'s `items` or `find` rather than reading it
yourself.

A capture's objects belong to that capture. Two captures give two sets of
objects for the same symbols: look up everything a step needs in one
capture, and capture again after a structural edit.

## Operations

On `d.schematic` (sent at once) and on `d.schematic.batch()` (sent together
when the `with` block ends, in order, all or nothing). Positions are integer
grid units on the page; rotations 0, 90, 180, 270 counter-clockwise; `flip`
mirrors across the vertical axis before rotating.

### Symbols

- `place(symbol_or_component, (x, y) | Transform | None, rotation=None, *, unit=None, flip=None, sheet=None) -> SymbolPlacement`:
  absolute rotation and flip; omitted keeps the current one. With a
  component, `unit=` picks the unit (0-based). `sheet=` moves the unit to
  another sheet in a group of its own. In a batch it returns a pending
  handle whose `.placement` is set when the batch is sent.
- `split_symbols(symbols)`: takes units out of their groups. Units from one
  source group go together into one new group beside it, so units taken
  from three groups make three new groups. The new groups keep the source
  group's name. Positions are kept.
- `merge_symbols(symbols)`: two or more units on one sheet into one group;
  whole groups are taken when all their symbols are given.
- `move_symbols_to_sheet(symbols, sheet)`: units to an existing sheet, or
  one past the last to add one, as a new group at the same position.
- `organize_ports(group | symbol | component, *, unit=None)`: pulls in the
  port wiring of a symbol, or of every multi-port symbol in a group.

### Groups

- `move_group(group, (x, y) | Transform, rotation=None, *, flip=None)`: the
  group's SW corner after turning goes to `(x, y)`. Rotation and flip turn
  the group from how it is now. Nested groups move with it, so move a
  parent before its children and give every target as a page position.
  The wires inside a group move with it unchanged.
- `move_group_to_sheet(group, sheet)`: to an existing sheet, or one past
  the last to add one. The group keeps its position and lands at the new
  sheet's top level; the runtime resolves any overlap. On a large design
  the runtime then lays sheets out again, which can take minutes.
- `merge_groups(groups)`: two or more groups on one sheet into one. The
  merged group can land anywhere on the sheet, even past the frame: move it
  or `pack` the sheet after.
- `split_group(group)`: its children move up to its parent.
- `reparent_group(group, parent | None)`: under another group on the same
  sheet, or to the top level.
- `relayout_group(group)`: the runtime lays out a top-level group's
  contents again. Use it after splitting units out of a group or merging
  groups: it closes the gaps they leave. It also sets every symbol's
  rotation back to the runtime's choice, which often puts ground on top:
  relayout first, then turn and place (`decap_rows`, `rotate`), never the
  other way round.
- `replicate_group(sources, targets)`: rearranges each target like a source
  (pairwise when the counts match). A group wired to something outside it,
  or shaped differently, is left as it is with a warning. All targets
  must be on one sheet; for copies on several sheets, call it once per
  sheet. The source may be on another sheet.

### Labels, nets and annotations

- `place_label(label, (x, y) | Transform | None, rotation=None, *, flip=None)`:
  a `NetLabel` or `NetSymbol` at a wire's end; the net's wires are rerouted
  to it. A label on a wire (`WireCluster.label`) moves with the wire and
  cannot be placed. A label stays on its sheet.
- `split_net(wire)`: deletes one wire, which must leave the net in exactly
  two pieces, each with a pin; the pieces then carry the net's label.
- `merge_nets(label | labels)`: deletes the labels and joins their pieces
  with wire. One label merges its piece with the nearest piece of the same
  net; several labels merge those pieces, which must be on one sheet.
- `place_annotation(annotation, (x, y) | None, rotation=None, *, flip=None, width=None, height=None)`.

Splitting and merging nets changes how a net is drawn, never which pins it
joins.

Turning a symbol with `place` reroutes its wires but leaves its net labels
where they were, which can wrap a wire round the symbol. After turning
parts, read the labels back and `place_label` each rail label above its
parts and each ground label below them (`decap_rows` does this for the
capacitors it turns). Label ids change after every edit, even within one
batch, so place labels in a batch of their own after a new capture.

Moving a symbol and moving it back restores its position, not its wires:
the runtime may keep a new route. Read the report after an undo as after
any other edit.

### Sheets

- `add_sheet(*, after=None)`: `None` appends, `-1` inserts first.
- `delete_sheet(index)`. Delete from the last index down: indexes after a
  deleted sheet shift.
- `set_sheet_title(index, title)`.

A sheet emptied by moves can stay as an empty sheet: delete it
(`schematic_pack.py`'s `delete_empty_sheets`).

## Ids and batches

Wires, labels, groups and annotations are named by ids from the capture
they came from. Placements and group moves keep ids. Every other edit can
renumber them, also for later edits in the same batch. A stale id is
refused, never applied to the wrong object. So:

- Batch placements and group moves freely.
- Send one structural edit (split, merge, sheet move, regroup) per request,
  and capture again before the next edit that names a wire, label or group.

A refused request raises `RequestRejected`; read its `message`. From a
batch, its `operation` is the index of the edit that failed.

## Reading the result

The report reads everything from the captured schematic, the same data an
export of the schematic draws from. `state.json` gives each symbol's
`body`, the box its drawing covers, and its `texts` (`ref`, `value` and
any other text, such as pin names), each with the box it takes on the page.
The checks compare those boxes with each other, with the labels and wires,
and with the frame.

To read a symbol's drawing yourself: `visit(symbol, Shape,
transform=page * symbol.transform)` gives each shape's trace. For a shape
whose `geometry` is a `Text`, the text is placed by
`trace.transform * shape.transform`, with its `string` (`>REF` and
`>VALUE` are filled in when drawn), `size` and `anchor`. Any other shape's
page bounds are `(trace.transform * shape).to_shapely().bounds`.

The user sees the result in the schematic viewer:
`jitx ui open --schematic --design <design> &`.

## Sheet size

The frame comes from the design's paper size: a `jitx.paper.Paper` field
on the design class, ANSI A when there is none. ANSI A gives a frame of
200 by 150 grid units, ISO A5 145 by 97. The operations cannot change it.
When `sparse_sheets` lists sheets whose drawing covers a small part of the
frame, name the change for the user to make in the design's code:

```python
from jitx.paper import Paper

class MyDesign(Design):
    paper = Paper.ISO_A5
```
