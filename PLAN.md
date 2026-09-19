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
| Left-turn bays, per intersection | ✅ |
| Lane choice by intended movement | ✅ |
| Multi-lane roads | partial — no continuous lane changing |
| Roundabouts / T-junctions | ⬜ |

## What was measured

Numbers below are from `experiment.py`; all are reproducible.

**Performance.** The old forward scan was O(N²) — 91% of runtime, capping a
4×4 grid at 89 ticks/s. A per-segment spatial index made it 6–15× faster
(2×2: 486 → 2985 ticks/s; 4×4: 89 → 1304), which is what makes 6×6 grids and
batch sweeps practical.

**Capacity.** `capacity.py` estimates network capacity analytically,
including a penalty for permissive left turns — without it the estimate ran
~33% high and the measured knee sat at a load of 0.75 rather than near 1.0,
which quietly makes a "fraction of capacity" axis meaningless. With the
penalty the estimate is 1.33 cars/s against a measured knee of ~1.35.

**Responsive control only pays when demand is uneven.** Average delay,
3 seeds × 240 s:

| Scheme | Balanced | Asymmetric |
|---|---|---|
| fixed | 11.4 | 47.6 |
| adaptive | 10.9 | **20.7** |
| actuated | **9.7** | 24.5 |
| max_pressure | 10.2 | 27.6 |
| sotl | 11.1 | 26.8 |
| demand_responsive | 16.6 | 43.2 |

Balanced: all but `demand_responsive` sit within ~1.5 s, near the seed
spread — nothing to choose between them. Asymmetric: `adaptive` halves delay
against `fixed` and carries 41% more traffic (76.7 vs 54.3 cars/min).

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

**Unprotected left turns must accept a gap**, decided before the stop line
(a car on the turn arc can no longer stop). Adding that cost 5% of
throughput on a single-lane approach and 19% on two lanes, where a yielding
turner blocks the through traffic sharing its lane. Left-turn demand drives
it: 129.8 -> 81.2 cars/min going from 10% to 60% left share.

**Left-turn bays are the fix; the protected arrow usually is not.** At equal
absolute demand, busy: shared lane 75.5 cars/min at 31.3 s delay, turn bay
100.4 at 14.4 s, turn bay plus protected phase 66.3 at 65.1 s. Under light
demand the bay makes almost no difference (76.2 vs 73.8) — it removes a
bottleneck, and a network with spare capacity does not have one. Bays are
per-intersection. Protected phasing requires a bay, which is both the
real-world dependency and what makes it work — it needs a lane it can hold
at red without stopping through traffic.

**Through lanes share one offset from approach to departure.** When the bay
was first added as an approach-only lane the departures stayed put, so every
straight-through car stepped sideways by a lane width inside the junction,
and departure lane 0 fed the next junction's *bay* rather than its through
lane. Links between junctions of differing width now taper.

**Cars choose their lane on entering each link.** The lane used to be fixed
at spawn and carried through every hop, so a car could never turn left
anywhere if it started in the wrong lane — which makes a dedicated turn lane
unreachable. There is still no continuous lane-changing model.

**Protected left turns are still a net loss at ordinary demand.** Four
phases double the cycle and halve each movement's green share: 117.2 -> 68.8
cars/min at 2 lanes, load 0.75. They require 2+ lanes per direction (lane 0
becomes a dedicated bay); with one lane the app falls back to permissive and
says so.

**Converging movements need an explicit merge rule.** Three box arcs can
feed one departure lane, and cars on different arcs cannot see each other
through the ordinary forward scan — they used to overlap at the merge point.
Priority now goes to whoever is closer to it, with car id breaking ties, so
the ordering is total and no pair can deadlock.

**Left and right were swapped on the east and west arms.** Every label
agreed with every other label and all of them were wrong together, so naming
could not catch it. The invariant that does: a left turn crosses the
oncoming stream, a right turn does not. Cars in an east/west turn bay turned
right, the protected phase greened the wrong movement, and permissive
yielding applied to traffic that had right of way.

**A blanket geometry taper was hiding it.** Snapping every segment's end
onto its successor repaired the picture while leaving the geometry wrong.
The taper is now restricted to links between junctions, where road width
genuinely changes.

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
