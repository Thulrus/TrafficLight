/**
 * Headless experiments: run scenarios across seeds and report the spread.
 *
 *   npm run experiment                      every comparison scenario
 *   npm run experiment -- green-wave        one scenario
 *   npm run experiment -- --seeds 10 --minutes 20 green-wave
 *   npm run experiment -- lefts             what shared-lane left turns cost
 *
 * A single run of a stochastic simulation can differ noticeably from the
 * next, so every number is a mean over seeds with its standard deviation.
 * A difference smaller than the spread is not a finding. Measurement starts
 * after a warm-up, because an empty network has no delay to measure.
 */

import { DEFAULT_SCENE, DEFAULT_SIGNALS, Scene, Signals } from '../src/sim/config';
import { World } from '../src/sim/world';
import { SCENARIOS } from '../src/scenarios';

const args = process.argv.slice(2);
const opt = (name: string, def: number) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? Number(args[i + 1]) : def;
};
const SEEDS = opt('seeds', 5);
const MINUTES = opt('minutes', 10);
const WARMUP = opt('warmup', 5);
const only = args.filter((a, i) => !a.startsWith('--') && !(i > 0 && args[i - 1].startsWith('--')));

interface Result {
  delay: number;
  stops: number;
  throughput: number;
  waiting: number;
  eastDelay: number;
  westDelay: number;
  gridlocked: number;
}

export function measure(scene: Scene, sig: Signals): Result {
  const w = new World(scene, sig);
  w.advance(WARMUP * 60);
  const start = w.t;
  const startTrips = w.metrics.trips.length;
  w.advance(MINUTES * 60);
  const trips = w.metrics.trips.slice(startTrips);
  // Trips that drove the whole middle-row main street end to end: the
  // traffic a green wave is designed for, in each direction.
  const c = w.net.corridor;
  const west = c.junctions[0].junction;
  const east = c.junctions[c.junctions.length - 1].junction;
  const along = (from: string, to: number) => {
    const ts = trips.filter((t) => t.from === from && t.to === to);
    return ts.length ? ts.reduce((a, t) => a + t.delay, 0) / ts.length : NaN;
  };
  const n = trips.length;
  const mean = (f: (t: (typeof trips)[number]) => number) => (n ? trips.reduce((a, t) => a + f(t), 0) / n : 0);
  return {
    delay: mean((t) => t.delay),
    stops: mean((t) => t.stops),
    throughput: (n / (w.t - start)) * 3600,
    waiting: w.waiting,
    eastDelay: along(`${west.name}-west`, c.east[c.east.length - 1].id),
    westDelay: along(`${east.name}-east`, c.west[c.west.length - 1].id),
    gridlocked: w.gridlocked ? 1 : 0,
  };
}

function stats(xs: number[]): string {
  const m = xs.reduce((a, b) => a + b, 0) / xs.length;
  const sd = Math.sqrt(xs.reduce((a, b) => a + (b - m) ** 2, 0) / Math.max(1, xs.length - 1));
  return `${m.toFixed(1).padStart(7)} ± ${sd.toFixed(1).padEnd(5)}`;
}

function report(label: string, results: Result[]): void {
  const col = (k: keyof Result) => stats(results.map((r) => r[k]));
  console.log(
    `  ${label.padEnd(24)} delay ${col('delay')} s   stops ${col('stops')}   ` +
      `thru ${col('throughput')} /h   EB ${col('eastDelay')} WB ${col('westDelay')}  waiting ${col('waiting')}   gridlocked ${results.filter((r) => r.gridlocked).length}/${results.length}`,
  );
}

console.log(`${SEEDS} seeds × ${MINUTES} min after ${WARMUP} min warm-up\n`);

/**
 * What left turns in a shared lane cost everyone else: one junction,
 * 450/250 cars/h, delay of through trips against the share turning left.
 */
function leftTurnCost(): void {
  console.log('Left turns in a shared lane  [lefts]');
  for (const left of [0, 0.04, 0.08]) {
    const through: number[] = [];
    const turning: number[] = [];
    for (let seed = 1; seed <= SEEDS; seed++) {
      const w = new World(
        { ...DEFAULT_SCENE, cols: 1, rows: 1, mainVolume: 450, sideVolume: 250, leftTurn: left, rightTurn: 0, seed },
        DEFAULT_SIGNALS,
      );
      const live = new Map<number, World['vehicles'][number]>();
      const steps = Math.round(((WARMUP + MINUTES) * 60) / 0.1);
      for (let i = 0; i < steps; i++) {
        w.step();
        const now = new Set(w.vehicles.map((v) => v.id));
        for (const [id, v] of live) {
          if (now.has(id)) continue;
          live.delete(id);
          if (w.t < WARMUP * 60) continue;
          const d = Math.max(0, w.t - v.arrival - v.freeFlowTime);
          ((v.route[1] as { turn: string }).turn === 'left' ? turning : through).push(d);
        }
        for (const v of w.vehicles) live.set(v.id, v);
      }
    }
    const mean = (xs: number[]) => (xs.length ? (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(1) : '–');
    console.log(`  ${String(Math.round(left * 100)).padStart(2)}% turning left: through trips ${mean(through)} s (n ${through.length}), left turners ${mean(turning)} s (n ${turning.length})`);
  }
  console.log();
}
if (!only.length || only.includes('lefts')) leftTurnCost();
for (const sc of SCENARIOS) {
  if (only.length && !only.includes(sc.key)) continue;
  console.log(`${sc.title}  [${sc.key}]`);
  const variants: [string, Partial<Signals>][] = [[sc.labels?.[0] ?? 'A', sc.a]];
  if (sc.b) variants.push([sc.labels?.[1] ?? 'B', sc.b]);
  for (const [label, sig] of variants) {
    if (sig.strategy === 'manual') {
      console.log(`  ${label.padEnd(24)} (manual: skipped)`);
      continue;
    }
    const results: Result[] = [];
    for (let seed = 1; seed <= SEEDS; seed++) {
      results.push(measure({ ...DEFAULT_SCENE, ...sc.scene, seed }, { ...DEFAULT_SIGNALS, ...sig }));
    }
    report(label, results);
  }
  if (sc.gridlockTiming) {
    // How long until the grid locks, with and without box blocking.
    for (const blockBox of [true, false]) {
      const times: string[] = [];
      for (let seed = 1; seed <= SEEDS; seed++) {
        const w = new World({ ...DEFAULT_SCENE, ...sc.scene, blockBox, seed }, { ...DEFAULT_SIGNALS, ...sc.a });
        while (!w.gridlocked && w.t < 3600) w.advance(10);
        times.push(w.gridlocked ? `${Math.round(w.t / 60)} min` : 'never');
      }
      console.log(`  ${(blockBox ? 'drivers block the box' : 'box kept clear').padEnd(24)} locked after: ${times.join(', ')}  (1 h limit)`);
    }
  }
  console.log();
}
