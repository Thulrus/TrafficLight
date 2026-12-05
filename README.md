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
- **Change the streets**: one to three lanes each way on the main and
  side streets, and left-turn lanes at every junction.
- **Run the lights yourself** and try to beat an actuated controller.
- **Share a link.** Every setting lives in the URL, so a link reproduces a
  setup, and its traffic, exactly.

| Scenario | The question |
| --- | --- |
| One traffic light | How much traffic can one traffic light handle? |
| Left-turn lanes | What is a lane of their own worth to left-turners, and everyone behind them? |
| A wider street | Would a second lane fix a jammed main street? A third? |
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

The signal comparisons below run with left-turn lanes, so that a few
turners stuck at the front of a shared lane do not decide the result.

| Scenario | Plan | Average delay per trip |
| --- | --- | --- |
| Rush hour (650 vs 150 cars/h) | Fixed, 50/50 split | 51 ± 17 s (103 ± 21 s without turn lanes) |
| | Actuated | **19 ± 3 s** |
| Green wave, six junctions | Uncoordinated | 79 ± 20 s eastbound · 92 ± 23 s westbound |
| | Eastbound wave | **38 ± 5 s** eastbound · 92 ± 3 s westbound |
| Two-way, 420 m spacing, 60 s cycle | All change together | 126 ± 4 s east · 127 ± 4 s west |
| | Alternating | **42 ± 4 s** east · **39 ± 7 s** west |
| Junctions 70 m apart | Independent timing | 48 ± 17 s |
| | Change together | **27 ± 3 s** |
| 3×3 grid, uneven demand | Fixed 60 s | 62 ± 2 s |
| | Max pressure | **43 ± 5 s** |

Streets, under one fixed plan (`npm run experiment -- turn-lanes more-lanes lanes capacity`):

| Situation | Streets | Result |
| --- | --- | --- |
| One junction, 12% turning left | Shared lane | 60 ± 24 s delay |
| | Left-turn lanes | **26 ± 4 s** |
| Same, 30% turning left | Shared lane | 106 ± 16 s |
| | Left-turn lanes | **54 ± 17 s** (the turn lanes overflow) |
| Three junctions, 1,200 cars/h on Main Street | 1 lane each way | 150 ± 8 s, 174 cars stuck outside |
| | 2 lanes | **46 ± 1 s** |
| | 3 lanes | **37 ± 1 s** |
| Same at 1,800 cars/h | 2 lanes | 109 ± 6 s, 81 cars stuck outside |
| | 3 lanes | **53 ± 3 s** |
| One junction, saturated, 50/50 split | 1 / 2 / 3 lanes | 1,284 / 2,580 / 3,868 cars/h on Main Street |

Gridlock, 3×3 grid at 550 cars/h per entry: drivers who block the box
locked it after 10–13 minutes; drivers who kept it clear held out for
13–26 minutes. Keeping the box clear delays gridlock in an overloaded grid
but cannot prevent it. A ring of full streets around one block can lock
with nobody in any junction. Near capacity it keeps the grid flowing.

Some results worth noticing: a one-way green wave did nothing at all for
the other direction; reacting to traffic helps most when demand is uneven;
in the busiest even-demand grid tried during development, max pressure
did no better than fixed timing while a simple actuated controller did;
and once a street's queue clears every cycle, more lanes buy little,
because lanes cannot shorten a red light. Left-turn lanes also made runs
far more repeatable: with turners sharing a lane, a handful of them stuck
at the front decided how a run went.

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
- **Lanes.** Each lane is single-file. Left turns go from the left-turn
  lane, or the innermost lane if there is none; right turns from the
  outermost; straight on from any through lane. Drivers enter the lane
  with most room, change lanes for their next turn, and move into a
  shorter queue when it clearly pays. A lane change only uses a gap that
  neither car needs to brake harder than 4 m/s² for, and drivers let a
  car that has to change lanes in. A driver who still cannot reach the
  right lane by the stop line goes where the lane goes; the app and the
  experiments count these missed turns. There were practically none in
  the measurements above; they happen mostly on blocks too short to
  change lanes in.
- **Signals**: fixed time (with coordination offsets computed from one
  network clock), actuated, max pressure, and manual. Every change of
  right of way goes through yellow and all-red, whatever the controller.
- **Demand** arrives at random (Poisson), from seeded streams that the
  signals cannot affect. That is what makes comparisons fair.

Measured saturation flow is about 1,550 cars per hour of green per lane,
in the usual range for real urban lanes. Two and three lanes pass 2.0 and
3.0 times what one does.

### Simplifications

No pedestrians, no protected turn arrows (left turns always wait for a
gap), grids only, and demand that stays fixed however good the streets
get: in reality, extra lanes tend to attract extra traffic over time.
Lane changes happen in one step, though the map eases them sideways.

Without turn lanes, left turns share the innermost lane, which makes them
costly. At a single junction, raising left turns from 0% to 12% raised
the delay of *through* traffic from 21 s to 59 s, because of turners
waiting in front of it; with a left-turn lane it rose only to 23 s
(`npm run experiment -- lefts`, 5 seeds × 10 min).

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
