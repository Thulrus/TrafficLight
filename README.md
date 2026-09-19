# Traffic Control Laboratory

An interactive simulation of signalised road networks, built to make the
dynamics of traffic control visible: how queues form and clear, how a network
tips from free flow into congestion, and why no single signal-control strategy
wins everywhere.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## What it is for

Most traffic simulations show you traffic. This one is built to answer
questions about traffic, so the instrumentation is the point:

- **Demand is expressed as a fraction of network capacity**, not raw cars per
  second. That makes the interesting regime findable — throughput tracks
  demand almost exactly up to a load of 1.0 and saturates just above it, so
  you can hunt for the knee instead of stumbling into a permanent jam.
- **The road carries a congestion heatmap**, binned along each segment, so a
  queue's growth and discharge is visible as movement rather than as a number.
- **Every run is measurable and comparable.** Runs can be snapshotted, A/B
  tested headlessly across control schemes on identical seeds, and exported.

## The six control schemes

| Scheme | Rule for ending green |
|---|---|
| `fixed` | after exactly `green_time` seconds |
| `adaptive` | when the current phase empties, or the next has more demand |
| `actuated` | when no vehicle has crossed the detector for `gap_time` |
| `max_pressure` | when the next phase's queue-minus-backlog exceeds the current's |
| `sotl` | gap-out, but only once the red queue has reached `kappa` |
| `demand_responsive` | Webster's optimal cycle, resplit each cycle |

**What a scheme is worth depends entirely on the demand it faces.**
Measured on a 2×2 grid, 3 seeds × 240 s (`avg_delay`, seconds):

| Scheme | Balanced demand | Asymmetric (EW 3× NS) |
|---|---|---|
| fixed | 11.4 | 47.6 |
| adaptive | 10.9 | **20.7** |
| actuated | **9.7** | 24.5 |
| max_pressure | 10.2 | 27.6 |
| sotl | 11.1 | 26.8 |
| demand_responsive | 16.6 | 43.2 |

Two things to notice. Under **balanced** demand every scheme bar one lands
within about 1.5 s of the others — close to the seed-to-seed spread, so
there is essentially nothing to choose between them, and the elaborate ones
buy nothing. Under **asymmetric** demand the same schemes separate sharply:
`adaptive` more than halves delay against `fixed` (20.7 s vs 47.6 s) and
carries 41% more traffic (76.7 vs 54.3 cars/min).

So the interesting result is not a ranking. It is that responsive control is
worth almost nothing when demand is even, and worth a great deal when it is
not — and that Webster's method, the one with the most theory behind it, is
the worst of the six in both cases at these settings. Reproduce with:

```bash
python experiment.py --scenario scheme_shootout --seeds 3
python experiment.py --scenario asymmetric      --seeds 3
```

## Scenarios

Each preset poses a question whose answer is discoverable by running it:

| Scenario | Question |
|---|---|
| Free flow | What does a network below capacity look like? |
| The knee | Where exactly does free flow tip into congestion? |
| Hysteresis loop | Cause a jam, remove the cause — does it retrace its path? |
| Asymmetric demand | What does even green cost when demand is uneven? |
| Green wave | When do signal offsets matter, and when are they noise? |
| The left-turn problem | One lane, heavy left demand — what actually fixes it? |
| Gridlock risk | Can a network deadlock with every driver behaving correctly? |
| Incident | How far upstream does one blocked lane reach? |
| Scheme shootout | Is there a single best control strategy? |

## Green waves are conditional

Coordinating signal offsets along a corridor is famously valuable, but only
under a condition that is easy to miss. Measured on the 5-junction corridor
(3 seeds x 300 s after warmup, mean delay in seconds):

| Junction travel time as % of cycle | Synced | Best wave | Spread |
|---|---|---|---|
| 6% (340 px spacing, 18 s green) | 41.0 | 40.9 | **3%** — noise |
| 17% (900 px, 18 s green) | 30.3 | 23.5 | 34% |
| 26% (900 px, 10 s green) | 20.0 | **15.5** | 39% |

When green is a wide share of a short cycle and blocks are short, arriving at
the "wrong" moment costs almost nothing and offsets do not pay at all. As
travel time between junctions grows against the cycle, a tuned wave takes
roughly a third off delay. The `Green wave` scenario ships in the third
regime; shorten the spacing or lengthen the green and watch the benefit
disappear in front of you.

## Left turns, and how to fix them

Left turns are the most interesting thing in this simulation, because a
handful of cars can dominate a junction's behaviour.

**Permissive (default).** The turn has no signal of its own. The driver must
find an acceptable gap in oncoming traffic before committing — a real gap
test against what is *approaching*, decided before the stop line, not merely
a check that the junction is currently empty. The required gap varies per
driver (a "critical gap" averaging ~2.6 s), so some accept turns others
refuse.

On a shared lane that waiting is not private: everything behind the turner
waits too, so a queue forms that was caused by two or three cars.

**A left-turn bay** gives turners their own lane. It is a per-intersection
setting — real networks build a bay at the junction that has a problem, not
everywhere — configurable from the Run tab for the whole grid, or from Tune
for one selected intersection.

**A protected phase** removes the conflict entirely with a dedicated left
arrow on a fourth phase. It requires a bay — a protected arrow with no turn
lane to hold at red is not a configuration anyone builds — and it costs:
four phases double the cycle and halve every movement's share of green. The
Run tab states which of the three treatments is actually in force, because
"protected" quietly means "permissive" when there is no bay to go with it.

Measured at equal absolute demand, 3 seeds × 240 s (throughput cars/min,
delay seconds):

| Treatment | Light demand | Busy demand |
|---|---|---|
| shared lane, permissive | 73.8 · 14.5 s | 75.5 · 31.3 s |
| **turn bay, permissive** | 76.2 · 11.0 s | **100.4 · 14.4 s** |
| turn bay + protected phase | 60.7 · 48.8 s | 66.3 · 65.1 s |

The bay is worth little when the network is quiet — there is spare capacity
either way — and worth a great deal once it is busy: **+33% throughput and
delay cut from 31 s to 14 s**. That is the signature of a bottleneck being
removed rather than demand being shuffled around.

So the fix for a left-turn queue is usually the lane, not the arrow. The
protected phase is a trade — it buys predictability for turners at a real
cost to everyone else, and only pays when left-turn demand is heavy enough
that even a bay cannot clear it. The `The left-turn problem` scenario sets
this up to try.

Two simplifications worth knowing. There is no continuous lane-changing
model: cars pick their lane when they enter each link, so a bay is a
full-length dedicated lane rather than the short bay of a real junction.
And a road is one lane wider on each arm of a junction that has bays, so
where a bay junction meets a plain one the link tapers between the two
widths.

## Reading the charts## Reading the charts## Reading the charts

- **Throughput** — served vs offered, as a trailing-window rate. When the blue
  line stops tracking the orange one, the network is refusing work.
- **Fundamental diagram** — flow against density, the phase portrait of the
  network. Drive demand up and back down and it traces a *loop* rather than
  retracing one curve: congestion clears more slowly than it forms.
- **Space-time** — corridor position against time, coloured by congestion.
  Stop-and-go waves appear as stripes travelling *backwards* against the
  traffic; a working green wave appears as clean forward diagonals.
- **Queues by intersection** — which junction is actually the problem.

## Controls

| | |
|---|---|
| Left-click | select intersection / entry point / road |
| Left-drag, middle-drag | pan |
| Right-click | select a car — shows its route and what is blocking it |
| Scroll | zoom on the map, scroll on the panel |
| `SPACE` | pause |
| `+` / `-` | simulation speed |
| `F`, `Home` | fit view |
| `X` | block or clear the selected road (incident) |
| `H` | toggle heatmap |
| `D` | debug overlay (conflict zones) |
| `1`–`4` | switch tab |

## Headless experiments

```bash
# Compare all control schemes on a scenario
python experiment.py --scenario asymmetric --seeds 5 --out runs/asym.csv

# Find the capacity knee
python experiment.py --sweep-load 0.3:1.5:13 --seeds 3

# Sweep green time or green-wave speed
python experiment.py --sweep-green 8:40:9
python experiment.py --sweep-offset 20:200:10
```

Results report the standard deviation across seeds. A single run of a
stochastic simulation can differ 15% from the next, so differences smaller
than the spread are not real.

## Architecture

| Module | Role |
|---|---|
| `network.py` | `LaneSegment`, `SignalGroup`, `ConflictZone`, `Network` + spatial index |
| `car2.py` | IDM-lite car-following, route following, blocking rules |
| `phases2.py` | `PhaseManager` — the six schemes, coordination offsets |
| `intersection2.py` | Four-arm junction geometry, permissive & protected-left phasing |
| `grid_builder.py` | Builds an M×N grid; stochastic multi-hop route planning |
| `spawner.py` | Per-entry demand generation with a pending queue |
| `capacity.py` | Analytic capacity model behind the demand axis |
| `world.py` | `Settings` → a built, seeded, reproducible world |
| `metrics.py` | Time series, fundamental diagram, space-time, per-junction stats |
| `charts.py` | Chart widgets and the congestion colour ramp |
| `renderer.py` | Roads, vehicles, signals, congestion heatmap |
| `ui2.py` / `ui_panels.py` | Widget primitives / tabbed panels |
| `experiment.py` | Headless runner, replication, sweeps, CSV |
| `main.py` | Application |

Cars are located as `(segment, distance_along)` on a directed lane graph, and
blocking is resolved through a per-segment spatial index rebuilt each tick —
so a car sees whatever is genuinely in front of it, whichever approach that
vehicle came from. The simulation steps at a fixed 50 Hz independently of
frame rate, so results are reproducible from a seed.

## Tests

```bash
python -m pytest tests/ -q
```

The suite checks physical invariants rather than implementation details: cars
never overlap or cross a red light, nothing vanishes, an oversaturated network
is congested rather than deadlocked, and the reported statistics match what
the vehicles are actually doing.
