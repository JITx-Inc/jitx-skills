# Reading the layout back

## State file

[`layout_report.py`](../scripts/layout_report.py) reads the tree into `state.json`: each route
with `source_key` and `destination_key` (the key of the pad, via or control
point each end attaches to), each pad, via and control point with `placed`,
each pour with its `fill_pieces` (0 for no copper, null while the fill has
not come back).

## Issues

```python
report = rd.issues(categories=None, satisfied=False, wait=5.0)
report.complete                      # every category finished computing
report.status(IssueCategory.ROUTING) # CategoryStatus.PENDING or COMPLETE
report.errors                        # error-severity issues
report.of(UnmetTimeDiff)             # by class, subclasses included
report.referencing(obj)              # issues naming obj, by identity
for issue in report: issue.text, issue.severity, issue.objects
```

- `satisfied=True` also returns signal-integrity measurements that pass,
  which is how to read remaining margin.
- `wait` is how long to wait for pending categories. A report with a pending
  category is partial.
- `issue.objects` is a list of `IssueObject(role, ref, instance)`. `ref` is
  often empty; `instance` is the Python object, matched by identity against
  `rd.query` results.
- `DroppedRoute`, `UnrealizedRoute`, `UnsquiggledRoute` and
  `MissingStructureModel` carry a `cause` string; `layout_report.py` copies
  it, and the timing issues' path refs when the runtime names them, into
  each issue entry.

| Class | Family | Means |
|---|---|---|
| `MissingRoute` | connectivity | A topology segment has no route |
| `UnroutedTopology` | topology | A signal path needs two points no route joins yet |
| `DuplicateRoute` | connectivity | Two routes join the same points |
| `UnconnectedTopology` | connectivity | A topology is not connected end to end |
| `UnassignedPin` | connectivity | A pin on a constrained path has no assignment |
| `BlockedPath` | connectivity | No path found for a requested route |
| `DroppedRoute` | connectivity | A route in the design code was dropped; `cause` is `not-on-layer`, `not-in-topology`, `different-nets`, `never-connectable` or `conflicting` |
| `UnmodelledVirtualConnection` | connectivity | A virtual connection on a topology segment has no pin model, so its step cannot be timed |
| `UnmetTime` | timing | Delay along one path; ranges in seconds |
| `UnmetTimeDiff` | timing | Skew between `longer_path` and `shorter_path`; seconds |
| `UnmetLoss` | loss | Insertion loss; dB |
| `UnrealizedRoute` | realization | A route could not be realized; geometry in `shapes` |
| `UnsquiggledRoute` | realization | Length tuning could not fit a serpentine |
| `GeometricOverlap` | geometry | Copper overlaps where it must not |
| `OverlappingStructure`, `MissingStructureModel` | routing structure | Routing-structure problems |
| `AmbiguousTouchingStructure` | routing structure | Several routing structures meet at a point |
| `MissingRoutingStructure` | routing structure | A route segment on a constrained path has no routing structure |
| `AmbiguousTopology`, `MissingPinModel`, `EquivalentPaths` | topology | Topology definition problems |

The family is the issue's base class (`report.of(TimingIssue)` gets both
timing types). The report's categories (`IssueCategory`) partition it for
completion status and do not classify issues.

Signal-integrity issues carry `measured_range`, `acceptable_range` (low,
high) and `satisfied`. `layout_report.py` converts them to picoseconds or dB
and adds `margin`: the distance from the measured range to the nearest
acceptable bound, negative when outside.

No issue type reports a plain net, outside any topology, that has no route.
Check those yourself.
