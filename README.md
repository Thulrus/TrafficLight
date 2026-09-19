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

## Left turns

Left turns are modelled two ways, and which you get is a setting.

**Permissive (default).** The turn has no signal of its own. The driver must
find an acceptable gap in oncoming traffic before committing — a real gap
test against what is *approaching*, decided before the stop line, not merely
a check that the junction is currently empty. The required gap varies per
driver (a "critical gap" of about 2.6 s on average), so some accept turns
others refuse.

That waiting is not free, because a yielding left-turner blocks the lane
behind it. Raising left-turn demand on a two-lane approach (3 seeds ×
240 s, load 0.75):

| Left-turn demand | Throughput |
|---|---|
| low (`left_turn_bias` 0.10) | 129.8/min |
| default (0.25) | 117.5/min |
| heavy (0.60) | 81.2/min |

**Protected (4-phase).** Left turns get their own phase and never conflict.
It needs at least two lanes per direction, because lane 0 becomes a
dedicated turn bay; with one lane it falls back to permissive and says so.

Removing the conflict does not make it free — quite the opposite at ordinary
demand, because four phases double the cycle and halve every movement's
share of green:

| Phasing | 2 lanes | 3 lanes |
|---|---|---|
| permissive | **117.2/min**, 12.8 s | **167.9/min**, 13.8 s |
| protected left | 68.8/min, 42.1 s | 104.1/min, 39.3 s |

So protected phasing is a trade, not an upgrade: it buys safety and
predictability for left-turners at a substantial cost in capacity, and only
pays when left-turn demand is heavy enough that permissive turners are
blocking their approach outright.

## Reading the charts## Reading the charts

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
