/**
 * Situations worth investigating, each built around a question.
 *
 * A sandbox with a dozen sliders asks people to invent an experiment before
 * they know what the system can do. A scenario sets up a situation where
 * something specific happens and asks about it out loud.
 *
 * Any number quoted in `explain` was measured with `npm run experiment`
 * (5 seeds, 10 simulated minutes after a 5-minute warm-up). Re-run it after
 * changing the model and correct the text to match. The point of the
 * explanations is that they are true of this simulation, not that they
 * sound right.
 */

import type { Scene, Signals } from './sim/config';

export interface Scenario {
  key: string;
  title: string;
  question: string;
  /** What is set up, in a sentence or two. */
  setup: string;
  tryThis: string[];
  /** Revealed on request: what is going on, and what was measured. */
  explain: string;
  scene: Partial<Scene>;
  a: Partial<Signals>;
  /** Present when the scenario is a side-by-side comparison. */
  b?: Partial<Signals>;
  labels?: [string, string];
  /** Which chart tells this story best. */
  focus: 'spacetime' | 'delay';
  /** Experiments time how long the grid takes to lock, with and without box blocking. */
  gridlockTiming?: boolean;
}

export const SCENARIOS: Scenario[] = [
  {
    key: 'one-light',
    title: 'One traffic light',
    question: 'How much traffic can one traffic light handle?',
    setup: 'A single junction with a fixed-time signal that splits its green evenly between the two streets.',
    tryThis: [
      'Drag “Main street traffic” up a little at a time. Watch the queues on the east and west approaches.',
      'Keep an eye on the capacity meter in the Signals panel. What happens to delay as it nears 100%?',
      'Now give the main street a bigger share of the green. How much traffic can it take now?',
    ],
    explain:
      'A light can only pass cars while it is green, and a queue drains at a fairly fixed rate, so each street has a hard ceiling: the discharge rate times its share of the cycle. Below that ceiling the queue clears every cycle and delay barely moves. As demand approaches it, delay starts climbing steeply. Past it, the queue grows every cycle and never clears. Cars waiting to turn left across oncoming traffic lower the ceiling further, because everyone behind them waits too.',
    scene: { cols: 1, rows: 1, mainVolume: 450, sideVolume: 250, leftTurn: 0.05, rightTurn: 0.08 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.5 },
    focus: 'delay',
  },
  {
    key: 'rush-hour',
    title: 'Rush hour on Main Street',
    question: 'Main Street is packed and the side street is nearly empty, but the light splits its time evenly. What does that cost?',
    setup: 'Left: a fixed-time light, 50/50. Right: an actuated light that keeps the green while cars keep arriving.',
    tryThis: [
      'Compare the delay of the two sides once they have run for a few minutes.',
      'Switch the left side to fixed time with a 75% main-street share. Can a well-tuned fixed light match the actuated one?',
      'Now raise the side-street traffic. Which approach copes better when demand changes?',
    ],
    explain: 'A fixed light hands out green by the clock, whether or not anyone is waiting. Here half of every cycle goes to a side street that rarely needs it, while Main Street’s queue grows. An actuated light holds green while cars keep arriving and gives it up once the side street has someone waiting and Main Street has a gap. Measured over 5 runs of 10 minutes, average delay fell from 103 s to 42 s, and the actuated light served 11% more cars per hour, because the fixed one could not keep up with Main Street at all. A fixed light retimed to favour Main Street closes much of the gap, until demand shifts. Then it is wrong again.',
    scene: { cols: 1, rows: 1, mainVolume: 650, sideVolume: 150, leftTurn: 0.05, rightTurn: 0.08 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.5 },
    b: { strategy: 'actuated' },
    labels: ['Fixed, even split', 'Actuated'],
    focus: 'delay',
  },
  {
    key: 'green-wave',
    title: 'The green wave',
    question: 'Six lights with identical timing. Does it matter when each one turns green?',
    setup: 'A main street with six junctions. Left: each light starts its cycle at a random moment. Right: each turns green just as eastbound traffic arrives from the previous one.',
    tryThis: [
      'Watch the space-time diagram. Each dot is a car; time runs left to right. Eastbound cars climb, westbound cars fall.',
      'On the right, eastbound platoons ride diagonal bands of green. On the left they stop again and again.',
      'Look at the westbound traffic on the right. Who pays for the eastbound wave?',
    ],
    explain: 'Each light is set to turn green just as eastbound traffic released by the previous one arrives, so a platoon can cross the whole street without stopping. Measured over 5 runs, eastbound cars driving the full length lost 49 s on average with the wave, against 89 s with random timing. Westbound cars lost 110 s against 106 s: no benefit at all, within the run-to-run spread. A one-way wave is a choice about who gets priority, which is why one-way street pairs and wave-friendly spacing matter so much to signal engineers.',
    scene: { cols: 6, rows: 1, spacing: 300, mainVolume: 350, sideVolume: 100, leftTurn: 0.04, rightTurn: 0.04 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'random' },
    b: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'east', waveSpeed: 50 },
    labels: ['Uncoordinated', 'Green wave east'],
    focus: 'spacetime',
  },
  {
    key: 'two-way',
    title: 'A wave both ways?',
    question: 'A green wave helps one direction. Can lights be timed to help both?',
    setup: 'Junctions 420 m apart: 30 seconds of driving at 50 km/h, exactly half of a 60-second cycle. Left: every light changes at the same moment. Right: neighbouring lights alternate, half a cycle apart.',
    tryThis: [
      'Compare both directions on the two space-time diagrams. Where do cars stop on the left?',
      'Change the junction spacing to 300 m. Does the two-way plan still work?',
      'Try changing the cycle length instead to restore it. What cycle matches 300 m?',
    ],
    explain: 'When it takes exactly half a cycle to drive from one light to the next, a car leaving a green in either direction arrives at the next light just as its green begins, if neighbouring lights alternate. Running them all together does the opposite: you reach every light just as it turns red. Measured over 5 runs, alternating cut the delay of cars driving the whole street from 140 s to 60 s eastbound and from 145 s to 61 s westbound, and halved the number of stops. The trick depends on spacing, speed and cycle length all fitting together, which is why real two-way progression is rare and why cities sometimes set cycle lengths from block lengths.',
    scene: { cols: 5, rows: 1, spacing: 420, mainVolume: 400, sideVolume: 100, leftTurn: 0.04, rightTurn: 0.04 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'together' },
    b: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'twoway' },
    labels: ['All change together', 'Alternating'],
    focus: 'spacetime',
  },
  {
    key: 'too-close',
    title: 'Too close together',
    question: 'Why do traffic lights that are close together cause jams?',
    setup: 'Three junctions only 70 m apart, with room for about eight cars between them. Left: each light runs on its own schedule. Right: all three change together.',
    tryThis: [
      'Watch the short blocks between junctions on the left. What happens when a queue reaches the junction behind it?',
      'Turn on “Drivers block the box” in the Traffic panel and watch the left side again.',
      'Then try the spacing slider. How far apart do the lights need to be before it stops mattering?',
    ],
    explain: 'The space between two close junctions holds only a handful of cars. If the downstream light is red when the upstream one is green, the queue fills that space and backs into the junction behind it, which then cannot discharge even on green. Lights that change together give each block one green at a time. Measured over 5 runs, average delay was 78 s with independent timing and 54 s changing together, with more cars served. The runs vary a lot (±18 s), so watch a few cycles before you judge. When drivers also block the box, the spillback spreads to the cross street.',
    scene: { cols: 3, rows: 1, spacing: 70, mainVolume: 500, sideVolume: 200, leftTurn: 0.05, rightTurn: 0.05 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'random' },
    b: { strategy: 'fixed', cycle: 60, mainShare: 0.6, coordination: 'together' },
    labels: ['Independent timing', 'Change together'],
    focus: 'spacetime',
  },
  {
    key: 'smart-grid',
    title: 'Smart lights',
    question: 'Can lights that react to queues beat a fixed plan across a whole grid?',
    setup: 'A 3×3 downtown grid, with busier east–west streets. Left: every light runs the same fixed 60-second plan. Right: each light compares the queue it would serve against the room on the far side, and serves the street with the most “pressure”.',
    tryThis: [
      'Let both run for a few minutes and compare delay and throughput.',
      'Push both traffic sliders up. Which side breaks down first?',
      'Try the actuated controller on the left. Is it the reacting that helps, or how it reacts?',
    ],
    explain: 'A fixed plan cannot tell a busy approach from an empty one. Max pressure counts the cars waiting on each movement, subtracts how full the road beyond is, and serves whichever street scores higher. Measured over 5 runs, average delay fell from 75 s to 50 s, while both served the same 3,500 cars an hour, because neither was overloaded. With even demand the advantage is smaller, and in the busiest even case tried during development max pressure did no better than fixed time while actuated control did. Reacting helps most where demand is uneven.',
    scene: { cols: 3, rows: 3, spacing: 200, mainVolume: 380, sideVolume: 200, leftTurn: 0.05, rightTurn: 0.08 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.5 },
    b: { strategy: 'pressure' },
    labels: ['Fixed plan', 'Max pressure'],
    focus: 'delay',
  },
  {
    key: 'gridlock',
    title: 'Gridlock',
    question: 'Can a whole grid freeze solid, with every light still working?',
    setup: 'A dense grid with more traffic than it can carry, and drivers who enter a junction even when there is no room on the other side. Run it at 10× speed.',
    tryThis: [
      'Wait for it. Watch the junctions where cars sit in the middle of the box.',
      'Turn off “Drivers block the box” in the Traffic panel (this restarts the run). Does it still freeze? How long does it take?',
      'What does that suggest about the “Don’t block the box” signs painted on real junctions?',
    ],
    explain: 'A driver who enters a junction with no room beyond stops inside it, and holds it against the cross street. That stalls the cross street, whose queue reaches the next junction, and so on. Measured over 5 runs, this grid locked after 10–13 minutes when drivers block the box. Keeping the box clear does not make a grid immune: with more traffic than the streets can carry, they fill, and a ring of full streets around one block can lock with nobody in any junction, each front car waiting to turn into the next full street. It held out longer, 13–26 minutes, and near capacity (try 300 cars/hour) it kept flowing while box-blocking drivers still locked it sometimes.',
    scene: { cols: 3, rows: 3, spacing: 100, mainVolume: 550, sideVolume: 550, leftTurn: 0.15, rightTurn: 0.15, blockBox: true },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.5 },
    focus: 'delay',
    gridlockTiming: true,
  },
  {
    key: 'you-vs-computer',
    title: 'You run the lights',
    question: 'Can you beat the computer at running a traffic light?',
    setup: 'Same junction, same cars. Left: you. Click the junction to switch its lights. Right: an actuated controller.',
    tryThis: [
      'Click the junction on the left to give the other street green. The light goes through yellow and all-red first.',
      'Try to keep your average delay below the computer’s.',
      'Then try a strategy: long greens, or short ones? Is switching more often better or worse?',
    ],
    explain:
      'Every switch costs about five seconds of yellow and all-red in which nobody moves, plus a couple more while the new queue gets going. Switch too often and you spend the cycle on changeovers. Switch too rarely and the other street’s queue grows long and its delay climbs. The actuated controller plays it simply: it holds green while cars keep arriving and gives up after a gap of a few seconds.',
    scene: { cols: 1, rows: 1, mainVolume: 450, sideVolume: 300, leftTurn: 0.05, rightTurn: 0.08 },
    a: { strategy: 'manual' },
    b: { strategy: 'actuated' },
    labels: ['You', 'Computer (actuated)'],
    focus: 'delay',
  },
  {
    key: 'sandbox',
    title: 'Sandbox',
    question: 'Build your own situation.',
    setup: 'A small grid with ordinary settings. Everything is adjustable.',
    tryThis: [
      'Change the layout under Streets, the demand under Traffic, and how the lights run under Signals.',
      'Turn on Compare to run a second signal plan against the same traffic.',
      'Use Share to copy a link to exactly this setup.',
    ],
    explain: 'Anything goes. Every run is reproducible: the same settings and seed always produce the same traffic.',
    scene: { cols: 3, rows: 2, spacing: 200, mainVolume: 350, sideVolume: 220, leftTurn: 0.05, rightTurn: 0.08 },
    a: { strategy: 'fixed', cycle: 60, mainShare: 0.55 },
    focus: 'delay',
  },
];

export function scenarioByKey(key: string): Scenario {
  return SCENARIOS.find((s) => s.key === key) ?? SCENARIOS[0];
}
