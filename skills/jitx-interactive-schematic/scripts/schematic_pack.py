"""Packs whole schematic groups onto sheets, in rows, inside each sheet's frame.

Call it from your own script run by ``jitx design exec``:

    import runpy
    globals().update(runpy.run_path("<skill>/scripts/schematic_pack.py"))

    def main(d):
        # Sheet 1 gets these top-level groups, read left to right and top to
        # bottom; "|" starts a new row.
        return pack(d, 1, ["phy.power", "phy", "|", "phy.ldo"])

``sheet`` is an existing sheet's index, or one past the last to add a sheet.
A group is named by its path, as ``schematic_align.py``'s ``names`` lists it.
Every group named moves to the sheet as a whole, keeping its own layout. A
group already on another sheet is moved there first. The groups go in the
order given, each row as tall as its tallest group, rows ``gap`` apart and
``margin`` in from the frame. The bottom-right corner, where the title block
is drawn, is kept clear (``title_block``: width and height in grid units).
The rows then move together to the middle of the frame, as far as the
title block allows (``centred=False`` keeps them at the top left).

If a group does not fit, nothing is moved and ``pack`` raises ``ValueError``
naming the groups that would land past the frame. Split along a function
boundary (another sheet, or a group split with ``split_symbols``), then pack
again. Never cut a group by position.

``plan_sheets(sizes, frame)`` splits groups, in order, into sheets that fit,
for a part drawn as many units: pack each sheet's list in turn.

``delete_empty_sheets(d)`` removes sheets with no groups left, last first.
"""

from __future__ import annotations

import runpy
from collections.abc import Callable, Sequence
from functools import wraps
from pathlib import Path
from typing import Any

ROW_BREAK = "|"


def pack_rows(
    sizes: Sequence[tuple[int, int] | None],
    frame: tuple[int, int, int, int],
    margin: int = 10,
    gap: int = 8,
    title_block: tuple[int, int] = (90, 20),
) -> tuple[list[tuple[int, int]], list[int]]:
    """Returns each item's SW corner, and the indexes of items that do not fit.

    ``sizes`` holds (width, height) per item, or None for a row break.
    ``frame`` is (x0, y0, x1, y1) on the page. Rows run left to right from the
    top-left inside corner. An item that would cross the right edge starts a
    new row; one that would reach into the title block, or below the bottom
    margin, does not fit.
    """
    x0, y0, x1, y1 = frame
    left, right, top, bottom = x0 + margin, x1 - margin, y1 - margin, y0 + margin
    tb_left, tb_top = x1 - title_block[0], y0 + title_block[1]
    corners: list[tuple[int, int]] = []
    misfits: list[int] = []
    x, row_top, row_height = left, top, 0
    for i, size in enumerate(sizes):
        if size is None:
            if row_height:
                x, row_top, row_height = left, row_top - row_height - gap, 0
            corners.append((x, row_top))
            continue
        w, h = size
        if x > left and x + w > right:
            x, row_top, row_height = left, row_top - row_height - gap, 0
        sw = (x, row_top - h)
        in_title = sw[0] + w > tb_left and sw[1] < tb_top
        if x + w > right or sw[1] < bottom or in_title:
            misfits.append(i)
        corners.append(sw)
        x += w + gap
        row_height = max(row_height, h)
    return corners, misfits


def plan_sheets(
    sizes: Sequence[tuple[int, int]],
    frame: tuple[int, int, int, int],
    margin: int = 10,
    gap: int = 8,
    title_block: tuple[int, int] = (90, 20),
) -> list[list[int]]:
    """Splits items, in the order given, into sheets that ``pack_rows`` fits.

    Returns the indexes of ``sizes`` on each sheet. Each sheet takes items
    until the next one would not fit, then a new sheet starts. An item that
    fits no sheet gets a sheet of its own. Use it to keep a part's units in
    unit order across sheets, then ``pack`` each sheet with the same
    ``margin`` and ``gap``.
    """
    sheets: list[list[int]] = []
    current: list[int] = []
    for i in range(len(sizes)):
        trial = current + [i]
        _, misfits = pack_rows([sizes[j] for j in trial], frame, margin, gap, title_block)
        if misfits and current:
            sheets.append(current)
            current = [i]
        else:
            current = trial
    if current:
        sheets.append(current)
    return sheets


def centre(
    corners: list[tuple[int, int]],
    sizes: Sequence[tuple[int, int] | None],
    frame: tuple[int, int, int, int],
    margin: int = 10,
    title_block: tuple[int, int] = (90, 20),
) -> list[tuple[int, int]]:
    """Returns the corners moved together so the block they make sits in the
    middle of the frame, or as near it as keeps every item clear of the
    title block. Corners of row breaks move with the rest."""
    boxes = [(c, s) for c, s in zip(corners, sizes) if s is not None]
    if not boxes:
        return corners
    x0 = min(c[0] for c, _ in boxes)
    y0 = min(c[1] for c, _ in boxes)
    x1 = max(c[0] + s[0] for c, s in boxes)
    y1 = max(c[1] + s[1] for c, s in boxes)
    fx0, fy0, fx1, fy1 = frame
    dx = ((fx0 + fx1) - (x0 + x1)) // 2
    dy = ((fy0 + fy1) - (y0 + y1)) // 2
    tb_left, tb_top = fx1 - title_block[0], fy0 + title_block[1]

    def clear(ox: int, oy: int) -> bool:
        return all(
            c[0] + ox >= fx0 + margin
            and c[1] + oy >= fy0 + margin
            and c[0] + ox + s[0] <= fx1 - margin
            and c[1] + oy + s[1] <= fy1 - margin
            and not (c[0] + ox + s[0] > tb_left and c[1] + oy < tb_top)
            for c, s in boxes
        )

    # Halve the vertical move until the block clears the title block.
    for oy in (dy, dy // 2, dy // 4, 0):
        if clear(dx, oy):
            return [(c[0] + dx, c[1] + oy) for c in corners]
    return corners


def _top_groups(d: Any) -> tuple[dict[str, tuple[Any, int]], dict[int, tuple[int, int, int, int]]]:
    """Returns the top-level groups by name, as schematic_align.py names them,
    and each sheet's frame."""
    import runpy
    from pathlib import Path

    from jitx.schematic import Schematic

    align = runpy.run_path(str(Path(__file__).with_name("schematic_align.py")))
    everything = align["items"](d)
    schematic = Schematic.of(d)
    if schematic is None:
        raise RuntimeError("the runtime sent no schematic")
    frames: dict[int, tuple[int, int, int, int]] = {}
    tops: set[int] = set()
    for sheet in schematic.sheets:
        f = sheet.frame
        fx, fy = (int(v) for v in f.transform.translation)
        frames[sheet.index] = (fx, fy, fx + f.width, fy + f.height)
        tops |= {id(g) for g in f.groups}
    groups = {
        i.name: (i.obj, i.sheet)
        for i in everything
        if i.kind == "group" and id(i.obj) in tops
    }
    return groups, frames


def _answered(fn: Callable[..., Any]) -> Callable[..., Any]:
    # Edits wait until the last report's undo or stop has an answer.
    @wraps(fn)
    def run(d: Any, *args: Any, **kwargs: Any) -> Any:
        report = runpy.run_path(str(Path(__file__).with_name("schematic_report.py")))
        report["require_answered"](str(d.name))
        return fn(d, *args, **kwargs)

    return run


@_answered
def pack(
    d: Any,
    sheet: int,
    order: Sequence[str],
    *,
    margin: int = 10,
    gap: int = 8,
    title_block: tuple[int, int] = (90, 20),
    centred: bool = True,
) -> dict[str, Any]:
    """Moves the named top-level groups to ``sheet`` and packs them in rows,
    then, with ``centred``, moves the rows together to the middle of the
    frame."""
    groups, frames = _top_groups(d)
    if sheet == len(frames):
        # One past the last sheet: the move appends it, with the last
        # sheet's frame.
        frames[sheet] = frames[sheet - 1]
    if sheet not in frames:
        raise ValueError(f"no sheet {sheet}; sheets are {sorted(frames)}, or {len(frames)} to add one")
    names = [n for n in order if n != ROW_BREAK]
    missing = [n for n in names if n not in groups]
    if missing:
        raise ValueError(f"not top-level groups: {missing}; known: {sorted(groups)}")
    sizes = [None if n == ROW_BREAK else (groups[n][0].width, groups[n][0].height) for n in order]
    corners, misfits = pack_rows(sizes, frames[sheet], margin, gap, title_block)
    if centred and not misfits:
        corners = centre(corners, sizes, frames[sheet], margin, title_block)
    if misfits:
        raise ValueError(
            f"these do not fit on sheet {sheet}: {[order[i] for i in misfits]}; "
            "split along a function boundary and pack again"
        )
    moving = [n for n in names if groups[n][1] != sheet]
    if moving:
        with d.schematic.batch() as b:
            for n in moving:
                b.move_group_to_sheet(groups[n][0], sheet)
        # Moving between sheets is a structural edit: read the ids again.
        groups, frames = _top_groups(d)
    placed = {}
    with d.schematic.batch() as b:
        for name, corner in zip(order, corners):
            if name == ROW_BREAK:
                continue
            b.move_group(groups[name][0], corner)
            placed[name] = list(corner)
    return {"sheet": sheet, "moved_sheet": moving, "placed": placed}



def capture_schematic(d: Any) -> None:
    """Captures the design's schematic. With a py-jitx that can, the layout's
    copper is left out, which is much faster on a large routed board."""
    import inspect

    if "copper" in inspect.signature(d.capture).parameters:
        d.capture(copper=False)
    else:
        d.capture()


@_answered
def delete_empty_sheets(d: Any) -> list[int]:
    """Deletes sheets with no groups, last first. Returns their old indexes."""
    from jitx.schematic import Schematic

    capture_schematic(d)
    schematic = Schematic.of(d)
    if schematic is None:
        raise RuntimeError("the runtime sent no schematic")
    empty = [s.index for s in schematic.sheets if not s.frame.groups]
    for index in sorted(empty, reverse=True):
        d.schematic.delete_sheet(index)
    return empty
