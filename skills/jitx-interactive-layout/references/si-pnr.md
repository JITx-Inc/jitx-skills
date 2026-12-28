# Place and route under SI constraints

For DDR, LPDDR, wide parallel buses and high-speed differential links.
`general-pnr.md` still applies. Constraints are owned by
`jitx-interconnect-constraints`, swap rules by `jitx-pin-assignment`; read
both from the source.

Timing, skew, delay and loss bounds are constraints on the signals in the
design's code, and their results come from `rd.issues()`
([`layout_report.py`](../../jitx-layout-checks/scripts/layout_report.py) `-f issues_all`, every result with its `margin`). Your own
delay estimates guide the routing; the issue margins decide pass or fail.
A bound the design states nowhere in code is not checked: say so, hand it
to `jitx-interconnect-constraints`, and route to it meanwhile. A group with
no measurement is unmeasured, not passing.

## What good looks like

- Power first. The decoupling of the balls the interface escapes past is
  placed (often tied to its ball by a `ShortTrace` and parked off the board
  for you), and those power and ground balls and capacitors are fanned out
  to their planes, before any signal fanout: they take via sites and
  channels the signals would otherwise use. A plane is a pour: when the
  plane layers have none, make them with the power fanout (ground on each
  ground layer, a region per rail on the power layers, each covering its
  balls' and capacitors' vias); a pour with no via of its net reads empty
  until one lands. Check each is one piece.
- One pin assignment for the whole interface, even when the task is one
  lane: solve every group's assignment together, from the eligible pool
  in `provide`/`require` and its swap rules
  ([protocol-pin-flexibility.md](../../jitx-pin-assignment/references/protocol-pin-flexibility.md)),
  so no group takes pins or channels another group needs, then route the
  groups in scope. Prefer the assignment that equalizes delay in each group
  and keeps routes from crossing. Say what the assignment leaves for the
  groups not routed yet. Solve it after both ends are placed, and solve it
  again as the layout firms up: when fanout vias, decoupling or a routed
  group leave another group short of pins or channels, re-solve rather
  than route around it. Where the far end is not placed yet, place it
  for the assignment: its position and rotation decide which balls face
  each other.
  [Pin selection](general-pnr.md#pin-selection) gives where the
  candidates come from (`route_ends`) and how the selection is checked
  (`pin_selection`).
- Fewest layers. Every layer a signal uses brings its own velocity, loss
  and via transitions into the matching, and every via down to it blocks
  channels on the layers it passes. So the interface goes on as few signal
  layers as it can be routed on, and a split across layers is the last
  resort, not the first plan.
  - Search before you split. Try routings that reach the density one
    layer needs: re-solve the pin assignment, rotate or move the far part,
    move fanout vias, change the escape pattern, route neighbours
    differently. Keep trying while an attempt still improves.
  - Score attempts with fast surrogates, not full routes: the signals
    crossing each cut line between two obstacles against the traces of
    the routing structure that fit through it (after fanout vias and
    decoupling take their share); crossings in the pin ordering, since an
    ordering with no crossings routes on one layer; a coarse grid router
    over the layer's free area. Check a surrogate against the real router
    on a few routes before trusting it, and write each attempt with its
    score to the plan file.
  - Split only when the best attempt still overflows, and then along group
    boundaries, never inside a group: a group is the signals matched to
    each other (a byte lane with its strobe, a command bus with its clock,
    the pairs of an Ethernet PHY), and every signal in it takes the same
    layer and the same via transitions.
  - Say how many layers you used, the attempts you scored before
    splitting, and the overflow that forced each split. Check: every
    route of a group in `state.json` is on its layer between its end vias.
- Differential pairs coupled. A signal the design gives a differential
  routing structure (a clock, a strobe, a lane) is routed as a coupled
  pair: `pair_insertion` near the pads, `pair_point`s along the path, an
  insertion near the far pads, on the pair's structure. Two single routes
  that meet the skew bound are not a coupled pair: if coupling fails, say
  so as a failure with what blocked it. Plan P/N skew apart from group
  skew, and keep the pad-to-insertion legs equal: the router deskews the
  short leg in an enveloped coupled section between pair points, with
  clear room one bump high, so plan the group against the deskewed leg.
  An assignment re-solve does not track insertion invert state, and
  `invert` cannot be read back: run [`layout_checks.py`](../../jitx-layout-checks/scripts/layout_checks.py) `-f pair_sides` and act on each row as
  `api.md` (Differential pairs) says for its state.
- Vias by the via plan (`general-pnr.md`): each signal's vias next to its
  end pads, the same transitions for every signal of a group.
- Length matching in sketches: JITX meanders within an envelope until the
  bound holds, so plan room, not length. Estimate each route's delay from
  its sketch (the path the router pulls tight, at each layer's structure
  delay, plus via and pin models). Give a section (a straight route
  between two control points, with room beside it no sketch crosses) to
  every route that must gain delay for its group to sit inside the bound
  by more than the estimate's error (half the bound's width at most),
  never the longest member of a skew group, sized by `envelope_overhead`; others take
  `0`. The error is the largest gap between estimate and `issues_all` on
  routes already laid; on a first plan take 3 ps (48 of 53 sketch estimates on one
  LPDDR4 byte-lane board were within it; the cap still applies)
  and correct it after the first evaluation. Lay section ends, then
  routes, in batches of tens (`jitx-design-session`, Limitations);
  evaluate (`issues_all`), repair and re-evaluate. `UnsquiggledRoute`
  means no room.

Expect to write solvers as project scripts, each writing its decisions to
a file: pin assignment, via breakout, route paths. `UnassignedPin` lists
constrained pins with no assignment yet. `force=True` only on spots the
solver checked.

## Done for an SI group

Its decoupling placed and fanned out before its signals; every path routed
and measured; every skew, delay and loss check met with margins reported;
each differential pair coupled on its structure; no `UnsquiggledRoute` or
blocked route; sections only on routes the estimate said must gain
delay, and every margin read from `issues_all` after laying.
