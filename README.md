# Traffic Light Lab

**[Open it in your browser →](https://thulrus.github.io/TrafficLight/)**

A traffic simulator for thinking about traffic lights: how they are
timed, how far apart they are, and whether they work together. Pick a
scenario, follow its questions, change things, and measure what happens.

It is built to be played with: by anyone who has sat at a red light
wondering why, and by teachers who want to show a class how a green wave
or a gridlock actually works.

## What you can do

- **Run a scenario.** Each one asks a question, suggests things to try,
  and explains what is going on once you have looked.
- **Compare.** Run two signal plans side by side against *exactly the same
  cars*: same arrival times, same routes, same drivers. Any difference is
  down to the lights.
- **Run the lights yourself** and try to beat an actuated controller.
- **Share a link.** Every setting lives in the URL, so a link reproduces a
  setup, and its traffic, exactly.

| Scenario | The question |
| --- | --- |
| One traffic light | How much traffic can one traffic light handle? |
| Rush hour on Main Street | What does an even split cost when demand isn't even? |
| The green wave | Does it matter when each light turns green? |
| A wave both ways? | Can lights be timed to help both directions? |
| Too close together | Why do closely spaced lights cause jams? |
| Smart lights | Can lights that react to queues beat a fixed plan? |
| Gridlock | Can a whole grid freeze with every light still working? |
| You run the lights | Can you beat the computer? |
| Sandbox | Build your own. |

## What it shows (measured)

Every number here comes from `npm run experiment`: 5 seeds, 10 simulated
minutes each after a 5-minute warm-up, mean ± standard deviation across
seeds. A difference smaller than the spread is not a finding.

| Scenario | Plan | Average delay per trip |
| --- | --- | --- |
| Rush hour (650 vs 150 cars/h) | Fixed, 50/50 split | 103 ± 21 s |
| | Actuated | **42 ± 21 s** |
| Green wave, six junctions | Uncoordinated | 89 ± 24 s eastbound · 106 ± 24 s westbound |
| | Eastbound wave | **49 ± 12 s** eastbound · 110 ± 17 s westbound |
| Two-way, 420 m spacing, 60 s cycle | All change together | 140 ± 19 s east · 145 ± 15 s west |
| | Alternating | **60 ± 20 s** east · **61 ± 18 s** west |
| Junctions 70 m apart | Independent timing | 78 ± 19 s |
| | Change together | **54 ± 18 s** (within the spread: watch, don't assume) |
| 3×3 grid, uneven demand | Fixed 60 s | 75 ± 7 s |
| | Max pressure | **50 ± 6 s** |

Gridlock, 3×3 grid at 550 cars/h per entry: drivers who block the box
locked it after 10–13 minutes; drivers who kept it clear held out for
13–26 minutes. Keeping the box clear delays gridlock in an overloaded grid
but cannot prevent it. A ring of full streets around one block can lock
with nobody in any junction. Near capacity it keeps the grid flowing.

Some results worth noticing: a one-way green wave did nothing at all for
the other direction; reacting to traffic helps most when demand is uneven;
and in the busiest even-demand grid tried during development, max
pressure did no better than fixed timing while a simple actuated
controller did.

## The model

- **Cars** follow the Intelligent Driver Model (Treiber & Kesting) in
  metres and seconds, with per-driver variation. Braking is capped at
  9 m/s², about what tyres allow, so a yellow light has a real dilemma
  zone: cars that cannot stop comfortably go through, and the rest stop.
- **Junctions** are generated from one description of an arm, rotated four
  ways. Which movements conflict is derived from geometry: movements that
  cross or merge conflict, and nothing else does.
- **A car commits** to a movement through a junction when it gets close,
  and holds it until its tail has cleared. Nothing conflicting may commit
  meanwhile, which also covers all-red clearance.
- **Left turns** wait for a gap in oncoming traffic (a per-driver critical
  gap of 3.5–5.5 s), and can "sneak" through at the end of the green.
- **Signals**: fixed time (with coordination offsets computed from one
  network clock), actuated, max pressure, and manual. Every change of
  right of way goes through yellow and all-red, whatever the controller.
- **Demand** arrives at random (Poisson), from seeded streams that the
  signals cannot affect. That is what makes comparisons fair.

Measured saturation flow is about 1,550 cars per hour of green per lane,
in the usual range for real urban lanes.

### Simplifications

One lane each way, no lane changing, no turn bays, no pedestrians, and
grids only. Left turns share the through lane, which makes them costly:
at a single junction, raising left turns from 0% to 8% raised the delay
of *through* traffic by about 70% (21 s to 36 s), because of turners
waiting in front of it (`npm run experiment -- lefts`, 5 seeds × 10 min). That is a
real effect, and it is why turn bays exist, but this model cannot yet
offer the fix.

## Development

```bash
npm ci
npm run dev          # http://localhost:5173
npm test             # invariants, every scenario, links
npm run experiment   # the measurements above
npm run build        # static site in dist/
```

Pushing to `main` runs the tests and deploys to GitHub Pages.

| Path | Role |
| --- | --- |
| `src/sim/` | The simulation: no DOM, runs anywhere |
| `src/sim/network.ts` | Junction geometry, movements, derived conflicts |
| `src/sim/world.ts` | Stepping: decisions, car following, transitions |
| `src/sim/signals.ts` | Controllers and the safe signal state machine |
| `src/sim/vehicle.ts` | Vehicles and the IDM |
| `src/sim/capacity.ts` | Capacity meter and Webster timing |
| `src/scenarios.ts` | The scenarios, with measured explanations |
| `src/ui/` | Map, charts, controls, app shell |
| `scripts/experiment.ts` | Headless, replicated measurements |
| `tests/` | Physical invariants and honest instrumentation |

## History

This started as a Python/pygame application. It was rewritten as a web
app after an audit found the old engine had no physical units and no limit
on braking (cars stopped from full speed at ~160 g), and that its green
wave offsets were applied modulo the green time instead of the cycle, so
the "wave" alternated rather than progressed. The Python version is in the
git history up to commit `5408509`.
