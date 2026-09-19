# Traffic Control Laboratory — architecture & status

## Where this stands

The v2 lane-graph simulation is complete and instrumented. The work since
then turned a correct simulation into a usable instrument: the engine already
produced interesting dynamics, but nothing in the application could reveal
them.

| Area | Status |
|---|---|
| Lane graph, IDM-lite car following, turns, conflict zones | ✅ |
| Grid builder, multi-hop stochastic routing | ✅ |
| Six signal-control schemes | ✅ |
| Spatial index (per-segment, bisect lookup) | ✅ |
| Capacity model + demand-as-fraction-of-capacity | ✅ |
| Split `constraint` / `motion` state taxonomy | ✅ |
| Congestion heatmap, roads, oriented vehicles, signal heads | ✅ |
| Time series, fundamental diagram, space-time, per-junction queues | ✅ |
| Scenario presets with questions | ✅ |
| Headless experiment runner, replication, sweeps, CSV | ✅ |
| Run history + in-app A/B across schemes | ✅ |
| Live coordination offsets (green wave) | ✅ |
| Protected left-turn phasing (4-phase) | ✅ |
| Incidents (block a lane, traffic reroutes) | ✅ |
| Keep-box-clear rule (toggle) | ✅ |
| Tabbed UI, fixed-timestep loop | ✅ |
| Test suite (physical invariants) | ✅ |
| Multi-lane roads | partial — lanes exist; no lane changing |
| Roundabouts / T-junctions | ⬜ |

## What was measured

Numbers below are from `experiment.py`; all are reproducible.

**Performance.** The old forward scan was O(N²) — 91% of runtime, capping a
4×4 grid at 89 ticks/s. A per-segment spatial index made it 6–15× faster
(2×2: 486 → 2985 ticks/s; 4×4: 89 → 1304), which is what makes 6×6 grids and
batch sweeps practical.

**Capacity.** `capacity.py` estimates network capacity analytically. Measured
against a demand sweep (3 seeds × 300 s), throughput tracks offered demand
almost exactly to a load of 1.1 and saturates at ~117 cars/min thereafter;
delay is flat at ~12 s to load 1.1, then 18 → 23 → 33 → 40 s. The knee sits
at ~1.15, so the demand axis is honest to roughly 15%.

**No control scheme wins everywhere.** Average delay, 3 seeds × 240 s:

| Scheme | Balanced | Asymmetric |
|---|---|---|
| fixed | 12.4 | 53.2 |
| adaptive | 8.6 | **39.1** |
| actuated | 13.0 | 42.2 |
| max_pressure | **8.5** | 41.3 |
| sotl | 11.4 | 43.9 |
| demand_responsive | 19.0 | 58.3 |

The ranking flips. Under asymmetric demand `actuated`/`sotl` carry 21% more
traffic (87.7 vs 72.5 cars/min) at half the unmet demand.

**Green waves are conditional.** Offsets only pay when travel time between
junctions is a large share of the cycle. On a 5-junction corridor (3 seeds x
300 s), the spread across wave speeds is 3% at 6% of cycle — pure noise — but
34% at 17% and 39% at 26%, where a tuned wave cuts delay from 20.0 s to
15.5 s.

**Keep-box-clear does not help here.** The rule costs a few percent of
throughput on the dense-grid scenario rather than saving any — and an
unconditional version of it *caused* a hard deadlock, by holding back the
very cars whose movement would have released a left-turner waiting in the
box. It now has a bounded hold, and remains a toggle because finding this
out is more valuable than the rule.

**Protected left turns are a net loss at ordinary demand.** Four phases
double the cycle and halve each movement's green share: 149.4 -> 66.9
cars/min, 11.7 -> 45.0 s delay at load 0.7. They also require 2+ lanes per
direction (lane 0 becomes a dedicated bay); with one lane the junction loses
~95% of capacity, and the app now falls back to permissive and says so.

## Module map

| File | Purpose |
|---|---|
| `network.py` | `LaneSegment`, `SignalGroup`, `ConflictZone`, `Network`, spatial index |
| `car2.py` | Car following, route following, signal/conflict/keep-clear/incident rules |
| `phases2.py` | `PhaseManager`, six schemes, coordination offsets |
| `intersection2.py` | Junction geometry, permissive and protected-left phasing |
| `grid_builder.py` | M×N grid construction, stochastic multi-hop routing |
| `spawner.py` | Per-entry demand, pending queue, unmet-demand accounting |
| `capacity.py` | Analytic capacity model behind the demand axis |
| `world.py` | `Settings` → seeded, reproducible world |
| `metrics.py` | Time series, fundamental diagram, space-time, per-junction stats |
| `charts.py` | Chart widgets, congestion ramp, categorical palette |
| `renderer.py` | Roads, vehicles, signals, binned congestion heatmap |
| `ui2.py` | Widget primitives and per-selection panels |
| `ui_panels.py` | Tabbed panels (Run / Charts / Tune / Compare) |
| `experiment.py` | Headless runner, replication, sweeps, CSV export |
| `scenarios.py` | Named situations, each posing a question |
| `main.py` | Application, fixed-timestep loop |
| `tests/` | Physical invariants and instrumentation honesty |

## Design notes worth keeping

**Cars are located on a lane graph**, as `(segment, dist_along)`. Blocking is
resolved through a per-segment index rebuilt each tick, so a car sees
whatever is genuinely ahead regardless of which approach it came from. The
old lateral-displacement filter was removed: within one segment every car is
in the same lane by construction, and the filter mis-rejected leaders around
sharp turn arcs.

**`constraint` and `motion` are separate.** What limits a car and how it is
actually moving are different facts; conflating them made free-flowing
traffic render as "waiting" and dead-stopped cars render as "moving", and
every statistic inherited the error.

**Demand is a fraction of capacity**, not cars per second. This is what makes
the knee findable rather than something you fall off.

**Unmet demand is counted, not dropped.** When offered demand exceeds what
the network can accept, that is a result to display.

## Next

- Lane changing (lanes exist but cars keep their lane for the whole trip)
- Roundabouts and T-junctions in the same grid
- Pedestrian phases
- Save/load a configuration to disk
