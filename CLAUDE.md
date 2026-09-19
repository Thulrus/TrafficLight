# CLAUDE.md

Guidance for working in this repository.

## What this is

An interactive simulation of signalised road networks, built to make traffic
dynamics **measurable**, not just watchable. The engine was always capable of
interesting behaviour; the value of the project lives in the instrumentation
that reveals it. Treat "can you see it?" and "can you measure it?" as part of
the definition of done for any feature.

Run it: `python main.py`. Tests: `python -m pytest tests/ -q`.
Pre-flight: `python smoke.py` (headless; runs every scenario long enough for
vehicles to complete trips).

## Environment

- **`.venv` is the canonical virtualenv.** `settings.json`, `tasks.json` and
  `launch.json` all point at `.venv/bin/python3`. There is a stale `.venv2`
  from earlier work; it is gitignored and can be deleted.
- Dependencies live in `requirements.txt` and nowhere else. Do not add a
  `pip install <pkg>` to a task — add the package to `requirements.txt`.
- Anything headless needs `SDL_VIDEODRIVER=dummy` (and usually
  `SDL_AUDIODRIVER=dummy`) or pygame will try to open a window.

## VS Code tasks are part of the app's surface

**When you add a capability, add or update the matching task in the same
change.** `.vscode/tasks.json` is not incidental configuration; it is how
this project is driven day to day, and a task that references a deleted
module is worse than no task at all. Concretely:

- A new entry point, sweep axis, or analysis → a new task under the matching
  prefix (`run:`, `test:`, `experiment:`, `profile:`).
- A new scenario in `scenarios.py` → add its key to the `scenario` input's
  `options` list in `tasks.json`.
- A renamed or deleted module → fix every task and launch config that names
  it, in the same commit.
- Prefer `inputs` (pickString / promptString) over hardcoding parameters, so
  one task covers the whole axis.
- Keep `launch.json` in step: if something is worth a task, it is usually
  worth a way to debug it.

Verify a task by running its command in a shell before committing — and make
sure it runs long enough to mean something. The original smoke task stepped
each scenario for two simulated seconds, less than the time for any vehicle
to complete a trip, so it passed while the app crashed ten seconds in. A
check that never reaches the interesting part of the lifecycle is worse than
no check, because it is trusted.

Prefer a small script (`smoke.py`) over a long inline `python -c` for
anything non-trivial: one-liners hide quoting bugs and cannot be tested.

## Architecture

Cars live on a directed lane graph, positioned as `(segment, dist_along)`.
Blocking is resolved through a **per-segment spatial index** rebuilt once per
tick, so a car sees whatever is genuinely ahead regardless of which approach
that vehicle came from.

| Module | Role |
| --- | --- |
| `network.py` | `LaneSegment`, `SignalGroup`, `ConflictZone`, `Network`, spatial index |
| `car2.py` | Car following (IDM-lite) and every rule that stops a car |
| `phases2.py` | `PhaseManager` — six control schemes, coordination offsets |
| `intersection2.py` | Junction geometry, permissive & protected-left phasing |
| `grid_builder.py` | M×N grid construction, stochastic multi-hop routing |
| `spawner.py` | Per-entry demand, pending queue, unmet-demand accounting |
| `capacity.py` | Analytic capacity model behind the demand axis |
| `world.py` | `Settings` → a seeded, reproducible world |
| `metrics.py` | Time series, fundamental diagram, space-time, per-junction stats |
| `charts.py` | Chart widgets, congestion ramp, categorical palette |
| `renderer.py` | Roads, vehicles, signals, congestion heatmap |
| `ui2.py` / `ui_panels.py` | Widget primitives / tabbed panels |
| `experiment.py` | Headless runner, replication, sweeps, CSV |
| `scenarios.py` | Named situations, each posing a question |
| `main.py` | Application, fixed-timestep loop |
| `smoke.py` | Headless pre-flight: every scenario, drawn, past first exits |

`world.build_world(Settings)` is the **only** way a network gets built. The
app, the experiment runner and the in-app A/B all go through it — two runs
are only comparable if they were constructed identically. Do not add a second
construction path.

## Conventions

**Measure before you claim.** Every performance and behavioural statement in
`README.md` and `PLAN.md` is backed by a run of `experiment.py` and cites its
seed count and duration. If you write a comment or doc line asserting that
something helps, run it first. Several plausible-sounding claims in this
project turned out to be false when measured, and one — an unconditional
keep-box-clear rule — actively caused the deadlock it was meant to prevent.
Correct the claim to match the measurement rather than quietly dropping it;
the negative result is usually the interesting part.

**Replicate.** A single run can differ 15% from the next. Use 3+ seeds and
report the spread. `experiment.py` does this and marks the best value per
column; differences smaller than the spread are not real.

**Warm up.** A network starts empty, and an empty network has no delay.
`run_once` discards a warmup period; anything that measures steady state
must do the same.

**Keep distinct facts distinct.** `Car.constraint` (what limits a car) and
`Car.motion` (how it is actually moving) are separate fields because
conflating them made free-flowing traffic render as "waiting" and stopped
cars render as "moving" — and every statistic inherited the error. Resist
re-merging them for convenience.

**Never discard data silently.** When offered demand exceeds what the network
can accept, that is a result (`total_dropped`), not an error to swallow.

**Demand is a fraction of capacity**, not cars per second. `Settings.load` of
1.0 means "at estimated capacity" on any grid size or signal timing, which is
what makes the congestion knee findable.

**Determinism.** `build_world` seeds the RNG from `Settings.seed`. The sim
steps at a fixed 50 Hz independent of frame rate. Keep it that way — an
A/B comparison that is not reproducible measures nothing.

### Code style

- Follow the surrounding file: 4-space indent, ~79 columns, type hints on
  new public functions, `from __future__ import annotations` at the top.
- Docstrings explain **why**, not what. The existing ones record decisions
  and the reasoning (or measurement) behind them; match that register rather
  than restating the signature.
- Charts: assign categorical colours by fixed slot, never cycled; sequential
  ramps must be monotonic in lightness; never a dual y-axis; every
  multi-series chart carries a legend. See the header of `charts.py`.
- `ui2.py` holds widget primitives and per-selection panels; `ui_panels.py`
  holds the tabbed layer. Add new controls to `ui_panels.py` and reuse the
  primitives rather than writing new ones.

## Tests

`tests/test_simulation.py` checks **physical invariants and instrumentation
honesty**, not implementation details: cars never overlap or run reds,
nothing vanishes, an oversaturated network is congested rather than
deadlocked, and reported statistics match what vehicles are actually doing.

New behaviour should come with an invariant, not a snapshot of current
output. When a test fails, first ask whether the simulation is wrong — two
of the original failures here were real bugs, one was a bad measurement in
the test itself.

### The spatial index is a within-tick structure

`network.seg_index` is rebuilt at the *start* of each tick. After `update()`
returns it is stale in two ways, and both have already caused bugs:

1. It lists cars that changed segment mid-tick under their **previous**
   segment, which produced a false "cars overlapped" test failure.
2. It lists cars that **finished their route** mid-tick. Those are gone from
   `network.cars`, and `car.route.current` raises `IndexError` for them. The
   renderer derived a segment via `cars[0].route.current` and crashed the app
   the first time any vehicle completed a trip.

Rules: anything reading the index between ticks must group from
`network.cars` instead, and nothing may reach through a car to find its
segment — index entries are `(segment, dists, cars)` and carry it directly.

### Conflicts, merges and turns

Three separate rules stop cars driving through each other, and they are not
interchangeable:

- **Following** (`_scan_ahead`) — same lane, via the spatial index.
- **Merging** (`_merge_gap`) — different segments converging on one
  successor. Priority to whoever is nearer the merge point, car id breaking
  ties, so the ordering is total and no pair can wait on each other.
- **Yielding** (`_conflict_gap`) — unprotected turns across traffic. Both
  occupancy *and* gap acceptance, evaluated one segment ahead so the
  decision is made before the stop line. A car already on the turn arc
  cannot stop, so checking only on the arc is checking too late.

If you add a movement type, work out which of the three applies to it.

## Gotchas

- `runs/` and `*.csv` are gitignored experiment output; don't commit them.
- Protected-left phasing requires 2+ lanes per direction (lane 0 becomes a
  dedicated turn bay). With one lane it falls back to permissive and says so
  via a toast — do not make that fallback silent. It also costs throughput at
  ordinary demand; that is the real trade-off, not a bug.
- There is no continuous lane-changing model. Cars pick a lane when they
  enter each link, in `_plan_one_hop`: the movement is chosen first, then a
  lane that serves it (least occupied of the candidates). A left-turn bay is
  therefore a full-length dedicated lane, not a short bay.
- Lane discipline lives in one place — the `_wire` call in `Intersection2` —
  and `lanes_for()` derives from it. Do not restate the rules elsewhere.
- Protected phasing requires a left-turn bay; without one it falls back to
  permissive and the app says so (see `RunPanel.left_turn_status`).
- Turn direction has one ground truth: **a left turn crosses the oncoming
  stream, a right turn does not.** The arm names say where traffic comes
  FROM, so the N arm carries southbound traffic and its left exit is east.
  This was wrong on the east/west arms for a long time and no amount of
  consistent naming revealed it — only the geometric test did.
- `LaneSegment.retarget_end` is for links between junctions of differing
  width only. Applying it broadly snaps any mismatched endpoint onto its
  successor, which repairs the picture and hides the fault.
- `LANE_W` in `intersection2.py` is the single source of truth for lane
  geometry; `renderer.ROAD_HALF_W` derives from it. They were independent
  constants once and drifted, so every lane was drawn over its neighbour.
- Cars enter at road speed, not from rest. A spawner is where moving traffic
  arrives from outside the model, and injecting at rest made every entry a
  bottleneck the road did not have.
