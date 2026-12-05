# CLAUDE.md

Guidance for working in this repository.

## What this is

A browser-based traffic signal simulator, deployed to GitHub Pages, for
the curious public and for teachers. It exists to make traffic dynamics
**measurable**, not just watchable: "can you see it?" and "can you measure
it?" are both part of done for any feature.

```bash
npm run dev          # dev server
npm test             # vitest: invariants, scenarios, links
npm run experiment   # replicated headless measurements
npm run build        # typecheck + static build to dist/
```

Pushing to `main` tests, builds and deploys (`.github/workflows/deploy.yml`).
A failing test blocks the deploy; keep it that way.

## Architecture

`src/sim/` is the simulation and must never touch the DOM: tests and the
experiment runner import it under Node. `src/ui/` renders and controls it.

| Module | Role |
| --- | --- |
| `sim/geometry.ts` | Vectors, paths. `rightOf()` is the single source of handedness |
| `sim/network.ts` | Grid construction; roads and lanes; junctions from one rotated arm; derived conflicts |
| `sim/vehicle.ts` | Vehicle state, IDM, driver traits |
| `sim/signals.ts` | Controllers + the yellow/all-red state machine; offsets |
| `sim/world.ts` | The tick: decisions, accelerations, moves, transitions, metrics |
| `sim/metrics.ts` | Trips, time series, space-time trace |
| `sim/capacity.ts` | Measured saturation flow, load meter, Webster |
| `sim/rng.ts` | Seeded, labelled random streams |
| `scenarios.ts` | Scenarios: a question each, explanations quoting measurements |
| `ui/app.ts` | Layout, loop, wiring state to worlds |
| `ui/state.ts` | App state and its URL encoding |
| `ui/mapview.ts`, `ui/charts.ts` | Canvas rendering |

`new World(scene, signals)` is the **only** way to build a simulation. The
app, the tests and the experiment runner all use it, so their numbers are
comparable. Do not add a second construction path. The old Python version
had two, which is how its app and its experiments came to run different
green waves.

## Conventions

**Measure before you claim.** Any number in `README.md` or a scenario's
`explain` text comes from `npm run experiment` and says how it was
measured. If you change the model, re-run it and correct the text. A
negative result is a result: a one-way green wave doing nothing for the
other direction is one of the best things the app shows.

**Replicate, and warm up.** Runs vary by ±20% or more. Use 5 seeds and
report the spread; differences inside it are not findings. Networks start
empty, so measurement starts after a warm-up.

**Comparisons must be fair.** Every random draw comes from a stream named
for what it is for (`arrivals:<entry>`, `vehicle:<entry>:<k>`), so two
worlds with different signals see identical traffic. Never draw traffic
randomness from a shared stream; never let signal logic consume random
numbers that traffic depends on. A test enforces this.

**Determinism.** Fixed 0.1 s steps; same settings, same run, exactly.

**Physical units.** Metres, seconds, m/s. Braking is capped at `B_MAX`.
A car that would need more is clamped and counted in `hardBrakes`, which
tests require to stay zero. If it rises, the decision logic asked a car
to do the impossible: fix the decision, not the cap.

**Never discard data silently.** Arrivals that cannot enter wait outside
and count towards delay; beyond `MAX_QUEUE` they are counted as `overflow`.
No finished trips means a gap in the delay chart, not a zero.

**Keep the text honest.** UI copy and explanations state what is true of
*this* simulation. Hedge where the spread is wide, and say what the model
cannot do (see README "Simplifications").

### Code style

- TypeScript strict, 2-space indent, ~110 columns as in the existing files.
- Comments and docstrings explain **why**: the decision and the evidence.
  Several of the existing ones record a bug and the measurement that
  found it; match that register.
- Charts: fixed A/B colour slots, never cycled; one y-axis per chart; a
  legend for multi-series charts; units on axes. Green on screen means a
  signal; vehicles use the red→amber→blue speed ramp in `ui/colors.ts`.
- No UI framework. `ui/dom.ts` and `ui/controls.ts` are the primitives.

## VS Code tasks are part of the surface

When you add a capability, add or update its task in `.vscode/tasks.json`
(and `launch.json` where debugging makes sense) in the same change. A new
scenario's key goes into the `scenario` input lists in both files. Verify
a task by running its command. Make sure checks run long enough to reach
the interesting part: the old smoke check ran two simulated seconds and
passed while the app crashed the first time a car finished a trip.

## Tests

`tests/` checks physical invariants and honest instrumentation, never
snapshots of output: no overlaps, braking within limits, no entry on red,
conflicting movements never occupied together, no stale reservations,
conservation of vehicles, onsets of a green wave matching the formula,
yellow and all-red on every change, and every scenario completing trips.
New behaviour gets an invariant. When a test fails, ask first whether the
simulation is wrong: during the rewrite, two failures were real engine
bugs and one was a false premise in the test itself.

## How a car gets through a junction (read before touching `world.ts`)

- Within `HORIZON` of the stop line a car asks `canGo`. If allowed and
  within comfortable stopping distance (+3 m) it **commits** and is added
  to the movement's `reserved` list until its tail clears the far side.
- A car can hold **several** movements at once. With close junctions it
  commits to the next before its tail clears the last; a single slot
  overwrote the earlier hold, which never released and froze the junction.
- A turning car yields by **gap acceptance** against cars with right of
  way, including ones that have already committed but are still on their
  approach. Only cars at or in the junction block outright.
- "Room on the far side" (when drivers keep the box clear) counts every
  car on, or committed to, the exit link at its standstill length.
  Projecting moving leaders forward let cars in that then stopped with
  their tails in the box.
- Gridlock means frozen for longer than any light can stay red. Shorter
  freezes are ordinary saturation.

## Lanes (read before touching lane logic)

- A `Road` is one direction of a street segment; its `lanes` are separate
  single-file `Link`s, index 0 innermost, plus an optional `bay` (lane -1)
  that only exists from `opensAt` to the stop line. Each lane lists the
  `turns` allowed from it; a movement always starts from one lane.
- A car carries a turn `plan`, not a fixed lane route. `routeFrom()`
  rebuilds its concrete edges from the plan on every lane change. Two
  compared worlds share `intent` (the original plan), not edge ids.
- With one lane and no bays, nothing calls the lane code, and runs are
  bit-identical to the one-lane model the older measurements came from.
  Keep it that way, or re-measure everything.
- Lane changes only enter gaps where neither car brakes harder than
  `B_SAFE_MANDATORY`, never in front of a committed car, and never into
  room the junction behind has promised to cars already committed. Cars
  that must merge line up with a gap and are let in (`wantsLane`,
  `yieldTo`). Without both, about a third of turns on busy grids were missed.
- A car still in the wrong lane at `GIVE_UP` metres takes its lane's turn
  and is counted in `missedTurns`. A rise in that number means the lane
  logic regressed, not that drivers got worse.

## Gotchas

- Screen coordinates: +x east, **+y south**. Arms are 0 E, 1 N, 2 W, 3 S.
  An arm is named for where traffic comes *from*. A left turn crosses the
  oncoming stream and a right turn does not: there is a test for that.
- Lanes are single-file FIFO arrays (`edge.vehicles[0]` is the front).
  Nothing may reorder them. A lane change removes a car from one array and
  inserts it into another at the place its position gives it.
- Fixed-time state is a pure function of the network clock and offset
  (`fixedState`). Never store offsets by nudging a timer.
- `runs/`, `*.csv`, `dist/` and `node_modules/` are not committed.
