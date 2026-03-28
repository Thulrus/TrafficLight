# Traffic Simulation v2 — Architecture & Progress

## Status Legend
- ✅ Complete
- 🔄 In Progress
- ⬜ Not Started

---

## Architecture Overview

The v2 system replaces queue-based car logic with a **lane graph**: a directed
graph of `LaneSegment` objects that all cars travel along. Blocking detection
is fully spatial rather than by list-index, so cars from any direction can
correctly yield to each other.

### Module Map

| File | Purpose | Stage | Status |
|---|---|---|---|
| `network.py` | LaneSegment, ConflictZone, SignalGroup, Network | 1 | ✅ |
| `car2.py` | Route, Car, IDM-lite following model | 1 | ✅ |
| `spawner.py` | Per-entry-point car generation with individual controls | 1 | ✅ |
| `renderer.py` | Dot-on-line drawing, camera-aware | 1 | ✅ |
| `stage1_sim.py` | Stage 1 entry point (single road, no signals) | 1 | ✅ |
| `intersection2.py` | Intersection owning signal groups + phase manager | 2 | ✅ |
| `phases2.py` | PhaseManager with pluggable timing schemes | 2 | ✅ |
| `stage2_sim.py` | Stage 2 entry point (intersection + signals) | 2 | ✅ |
| `grid_builder.py` | Constructs Network from grid params | 4 | ✅ |
| `ui2.py` | Full control panel with per-spawner widgets | 7 | ⬜ |
| `main.py` | Final combined entry point | 4 | ✅ |
| `intersection2.py` | Turn paths + ConflictZones (Stage 3) | 3 | ✅ |
| `phases2.py` | PhaseManager (Stage 2) | 2 | ✅ |
| `stage3_sim.py` | Stage 3 entry point | 3 | ✅ |

---

## Core Data Structures

### LaneSegment
A directed polyline (list of waypoints) on the road network.  All car
positions, signal stop lines, conflict zone registrations, and routing
connections are expressed in terms of segments.

```
LaneSegment
  seg_id            : str
  waypoints         : List[(x, y)]
  length_px         : float              # computed from waypoints
  stop_line_dist    : float | None       # dist along seg where cars halt for red
  successors        : List[LaneSegment]  # where a car can continue
  signal_group      : SignalGroup | None
  conflict_zones    : List[ConflictZone] # zones this seg passes through

  pos_at(dist)      → (x, y)            # interpolate position along polyline
  direction_at(dist)→ (dx, dy)          # unit direction vector at dist
```

### Car & Route
A `Route` is an ordered list of `LaneSegment`s from spawn to exit.  A `Car`
stores its position as `(route.current_segment, dist_along)` — one float
locates it precisely anywhere on the network.

Cars use an **IDM-lite** following model:
- Free road: accelerate toward `max_speed` proportional to `(1 - (v/v0)⁴)`
- Following: decelerate based on gap and relative speed
- Stop line: treated as a stationary lead vehicle at zero speed

Each car tracks `state` (MOVING / WAITING_CAR / WAITING_LIGHT /
WAITING_CONFLICT) and `blocker` (what is stopping it), enabling rich stats.

### SignalGroup
Controls the state (RED / YELLOW / GREEN) of one or more stop lines
simultaneously.  Each `LaneSegment` has at most one `SignalGroup`.

### ConflictZone
A small circular area where two or more paths physically cross.  A car may
only enter if no other car currently occupies the zone, eliminating
perpendicular pass-through bugs without any direction-specific logic.

### Network
Top-level container: `segments`, `signal_groups`, `conflict_zones`,
`intersections`, `spawners`, and a single flat **`cars` list** (ALL cars from
ALL intersections).  The flat list is what enables cross-path blocking.

---

## Per-Spawner Controls

Every `Spawner` has independently adjustable parameters accessible from the
UI by clicking the spawner's entry dot:

| Parameter | Type | Description |
|---|---|---|
| `spawns_per_second` | float | Base arrival rate (e.g. 0.5 = one car every 2 s) |
| `rate_multiplier` | float | **Per-spawner** UI slider; lets one entry be a busy street while others are quiet |
| `global_multiplier` | float | Linked to the global density slider; scales all spawners equally |
| `straight_fraction` | float 0–1 | Share of cars going straight |
| `left_fraction` | float 0–1 | Share turning left; right = 1 − straight − left |
| `route_weights` | dict[seg_id → float] | Weighted distribution over destination exits (O-D demand matrix, Stage 4+) |

**Effective rate** = `spawns_per_second × rate_multiplier × global_multiplier`

This allows simulating scenarios like:
- Light background traffic everywhere + one high-demand on-ramp
- Unbalanced directional flow (N→S heavy, E→W light)
- Rush-hour peaks by ramping `rate_multiplier` over time

---

## Implementation Stages

### Stage 1 — Lane graph + straight-through cars, no signals ✅ *COMPLETE*
**Goal:** Prove that IDM-lite produces natural stop-and-go queuing on a single
road segment.  No intersections, no turns, no signals.

- [x] `LaneSegment` with polyline geometry and `pos_at` / `direction_at`
- [x] `Route` + `Car` with IDM-lite acceleration
- [x] `_scan_ahead` spatial forward blocker detection
- [x] `Spawner` with per-spawner rate / multiplier controls
- [x] `renderer.py` dot-on-line drawing
- [x] `stage1_sim.py` runnable demo with pan/zoom camera
- [x] Headless smoke test (cars queue naturally, no overlaps)

---

### Stage 2 — Intersections + signal groups, straight traffic only ✅ *COMPLETE*
**Goal:** Add a signalised intersection.  Cars stop at red stop lines and
proceed on green.  No turns yet.

- [x] `SignalGroup` RED/YELLOW/GREEN state control
- [x] Stop-line distance on approach segments; `_signal_gap()` in `Car` (brakes on RED+YELLOW)
- [x] `Intersection2` class owning approaches, departures, signal groups
- [x] `PhaseManager` — fixed-time cycling (GREEN → YELLOW → ALL-RED → next GREEN)
- [x] Clearance interval (all-red between phases)
- [x] Multi-segment routes (approach → departure, straight through); `Spawner.departure`
- [x] Cross-segment lookahead in `_scan_ahead` (prevents rear-end at segment boundary)
- [x] `Network.update` ticks intersection phase managers automatically
- [x] Headless smoke test: 0 red-light crossings, 0 overlaps, cars exit, avg wait > 0

---

### Stage 3 — Turn paths + conflict zones ✅ *COMPLETE*
**Goal:** Cars make left and right turns inside intersections.

- [x] Left/right turn `LaneSegment` arcs (3-pt polyline in each box quadrant)
- [x] `occupancy_zones` on `LaneSegment` for asymmetric priority
- [x] `ConflictZone` registration: left turn blocks on oncoming straight
- [x] `WAITING_CONFLICT` state and `blocker` tracking in `Car`
- [x] `route_templates` on `Spawner` for weighted random turn selection
- [x] `iter_spawner_templates()` on `Intersection2`
- [x] `Network.update` clears conflict zones each tick (via `add_conflict_zone`)
- [x] Headless smoke test: 0 violations, 0 overlaps, all turn types exercised

---

### Stage 4 — Grid builder + multi-intersection routing ✅ *COMPLETE*
**Goal:** Build a configurable M×N grid from parameters.  Cars route across
multiple intersections with a green-wave stagger.

- [x] `GridBuilder` constructs approach/departure/turn segments per node
- [x] Straight-through multi-hop route templates (3 segs/inter × n_inters)
- [x] Green-wave offset: `timer[c] = (cols-1-c) × (spacing/wave_speed)`
- [x] `main.py` 2×2 grid entry point with per-intersection HUD
- [x] Headless smoke: conservation ✓ overlaps 0 ✓ stop-line 0 ✓ multi-hop ✓

---

### Stage 5 — Adaptive + actuated signals ✅ *COMPLETE*
- [x] Adaptive: extend green toward max-wait direction; min/max green enforced
- [x] Actuated: gap-out timer; loop detector within 80 px of stop line
- [x] Per-intersection `scheme` param: `'fixed'` | `'adaptive'` | `'actuated'`
- [x] Runtime toggle in `main.py` (A key cycles scheme, rebuilds grid)
- [x] Headless smoke: all-scheme conservation ✓ overlaps 0 ✓ violations 0 ✓ variable green ✓

---

### Stage 6 — Multi-lane roads *(NOT STARTED)*
- [ ] Parallel `LaneSegment`s for same physical road (2-lane-per-direction)
- [ ] `GridBuilder` `lanes_per_road` parameter
- [ ] Cars assigned a lane at spawn, keep it for full trip
- [ ] Signal groups control all lanes of a direction simultaneously

---

### Stage 7 — Polish & stretch goals *(NOT STARTED)*
- [ ] Congestion heat map (segment occupancy → colour overlay)
- [ ] Per-spawner statistics panel (avg wait, throughput, queue length)
- [ ] CSV export of per-intersection stats
- [ ] Variable intersection types in one grid (T-junction, roundabout)
- [ ] Click-any-car inspector (shows route, state, blocker, wait time)

---

## Graphics Conventions (v2)

| Element | Rendering |
|---|---|
| Lane segment | Thin polyline in direction-coded colour (N/S = teal, E/W = gold) |
| Stop line | Short perpendicular tick; colour matches signal group state |
| Signal group indicator | Small filled circle near stop line (RED / YELLOW / GREEN) |
| Car — MOVING | Light green circle + direction nub |
| Car — WAITING_CAR | Yellow circle |
| Car — WAITING_LIGHT | Orange circle |
| Car — WAITING_CONFLICT | Light blue circle |
| Conflict zone | Faint grey circle (debug overlay, toggle with D key) |
| Selected car | Highlighted ring + tooltip in side panel |

---

## Old System (v1) Files — Kept for Reference

The following files were the v1 implementation and are no longer run:
`car.py`, `intersection.py`, `world.py`, `world_grid.py`, `road.py`,
`phases.py`, `simulation.py`.  They will be removed once Stage 4 is complete.

`camera.py`, `const.py`, and `ui.py` are reused by v2.
