/**
 * Signal control.
 *
 * Every controller answers one question each tick: which phase *should* be
 * green? A shared state machine then gets there safely, through yellow and
 * all-red, however abruptly the answer changes. Controllers therefore cannot
 * produce an unsafe change, and swapping strategy mid-run is safe.
 *
 * Fixed-time plans are computed directly from the network clock and the
 * junction's offset. The previous version stored offsets by nudging each
 * junction's phase timer, modulo the green time rather than the cycle, and
 * its "green wave" alternated between two values instead of progressing.
 * A plan derived from the clock cannot drift, and tests check the green
 * onsets against the formula.
 */

import type { Coordination, Signals } from './config';
import { isMainArm, type Junction, type Movement, type Network } from './network';
import { stream } from './rng';

export const YELLOW = 3.5;
export const ALL_RED = 1.5;
export const CLEARANCE = YELLOW + ALL_RED;
/** Detection zone before the stop line used by actuated control, metres. */
const DETECT = 40;
/** How far upstream a waiting car registers as demand, metres. */
const CALL_ZONE = 120;

export type Light = 'green' | 'yellow' | 'clearance' | 'red';

/**
 * What a movement's signal shows. `clearance` is the all-red that follows
 * the movement's own green: red to anyone arriving, but a left-turner
 * already waiting at the line may still finish its turn (see World).
 */
export function lightFor(m: Movement): Light {
  const s = m.junction.signal;
  if (s.phase !== m.phase) return 'red';
  if (s.stage === 'green') return 'green';
  if (s.stage === 'yellow') return 'yellow';
  return 'clearance';
}

/** Green durations for a fixed-time plan, main street first. */
export function fixedGreens(sig: Signals): [number, number] {
  const avail = Math.max(10, sig.cycle - 2 * CLEARANCE);
  const main = Math.max(5, Math.min(avail - 5, avail * sig.mainShare));
  return [main, avail - main];
}

/** Where in the cycle a fixed-time junction is, given the network clock. */
export function fixedState(sig: Signals, offset: number, t: number): { phase: number; stage: 'green' | 'yellow' | 'allred'; elapsed: number } {
  const [g0, g1] = fixedGreens(sig);
  const cycle = g0 + g1 + 2 * CLEARANCE;
  let tau = (t - offset) % cycle;
  if (tau < 0) tau += cycle;
  const bounds: [number, number][] = [
    [0, g0],
    [g0 + CLEARANCE, g1],
  ];
  for (let p = 0; p < 2; p++) {
    const [start, g] = bounds[p];
    const x = tau - start;
    if (x >= 0 && x < g) return { phase: p, stage: 'green', elapsed: x };
    if (x >= g && x < g + YELLOW) return { phase: p, stage: 'yellow', elapsed: x - g };
    if (x >= g + YELLOW && x < g + CLEARANCE) return { phase: p, stage: 'allred', elapsed: x - g - YELLOW };
  }
  return { phase: 0, stage: 'green', elapsed: 0 };
}

/**
 * Offset of each junction's main-street green, seconds.
 *
 * For a wave, the green at column c starts c·spacing / speed after column 0,
 * so a car leaving one green at the wave speed arrives at the next as it
 * turns green. Two-way progression alternates half a cycle, which only works
 * when the travel time between junctions is close to half the cycle.
 */
export function computeOffsets(net: Network, sig: Signals, spacing: number, seed: number): void {
  const cycle = fixedGreens(sig).reduce((a, b) => a + b) + 2 * CLEARANCE;
  const speed = Math.max(1, sig.waveSpeed / 3.6);
  const cols = net.grid.length;
  for (const j of net.junctions) {
    j.offset = offsetFor(sig.coordination, j, cols, spacing, speed, cycle, seed);
  }
}

function offsetFor(
  mode: Coordination,
  j: Junction,
  cols: number,
  spacing: number,
  speed: number,
  cycle: number,
  seed: number,
): number {
  switch (mode) {
    case 'together':
      return 0;
    case 'random':
      return stream(seed, 'offset', j.name)() * cycle;
    case 'east':
      return ((j.col * spacing) / speed) % cycle;
    case 'west':
      return (((cols - 1 - j.col) * spacing) / speed) % cycle;
    case 'twoway':
      return j.col % 2 === 0 ? 0 : cycle / 2;
  }
}

function countApproaching(j: Junction, phase: number, zone: number): number {
  let n = 0;
  for (let arm = 0; arm < 4; arm++) {
    const road = j.inRoads[arm];
    if (!road || (isMainArm(arm) ? 0 : 1) !== phase) continue;
    for (const l of road.all) {
      for (const v of l.vehicles) {
        if (l.length - v.s <= zone) n++;
        else break;
      }
    }
  }
  return n;
}

/** Queue minus downstream occupancy, summed over a phase's movements. */
function pressure(j: Junction, phase: number): number {
  let p = 0;
  for (const m of j.phases[phase]) {
    let up = 0;
    for (const v of m.inLink.vehicles) if (v.next === m) up++;
    // An outgoing lane is fed by several movements here (three, with one
    // lane each way). Charging its whole occupancy to every one of them
    // would count it several times over.
    if (m.outLink.role === 'exit') {
      p += up;
    } else {
      let feeders = 0;
      for (const x of j.movements) if (x.outLink === m.outLink) feeders++;
      p += up - m.outLink.vehicles.length / feeders;
    }
  }
  return p;
}

/** The phase a junction's controller wants green right now. */
export function desiredPhase(j: Junction, sig: Signals, t: number): number {
  const s = j.signal;
  switch (sig.strategy) {
    case 'fixed':
      return fixedTarget(sig, j.offset, t);
    case 'manual':
      return j.manualTarget;
    case 'actuated': {
      if (s.stage !== 'green') return s.phase;
      const other = 1 - s.phase;
      if (countApproaching(j, s.phase, DETECT) > 0) j.lastDetect = t;
      if (s.elapsed < sig.minGreen) return s.phase;
      const otherWaiting = countApproaching(j, other, CALL_ZONE) > 0;
      if (!otherWaiting) return s.phase; // rest in green
      if (s.elapsed >= sig.maxGreen) return other;
      return t - j.lastDetect >= sig.gap ? other : s.phase;
    }
    case 'pressure': {
      if (s.stage !== 'green') return s.phase;
      if (s.elapsed < sig.minGreen) return s.phase;
      const other = 1 - s.phase;
      const pc = pressure(j, s.phase);
      const po = pressure(j, other);
      if (s.elapsed >= sig.maxGreen && countApproaching(j, other, CALL_ZONE) > 0) return other;
      return po > pc + 1 ? other : s.phase;
    }
  }
}

/**
 * The phase whose green window contains the cycle position, or the next one
 * during clearance — so the state machine starts yellow exactly when the
 * fixed plan's green ends and reaches the next green exactly on time.
 */
function fixedTarget(sig: Signals, offset: number, t: number): number {
  const st = fixedState(sig, offset, t);
  return st.stage === 'green' ? st.phase : 1 - st.phase;
}

/** Advance the signal state machine one tick towards `target`. */
export function stepSignal(j: Junction, target: number, dt: number): void {
  const s = j.signal;
  s.elapsed += dt;
  if (s.stage === 'green') {
    if (target !== s.phase) {
      s.stage = 'yellow';
      s.elapsed = 0;
    }
  } else if (s.stage === 'yellow') {
    if (s.elapsed >= YELLOW - 1e-9) {
      s.stage = 'allred';
      s.elapsed -= YELLOW;
    }
  } else if (s.elapsed >= ALL_RED - 1e-9) {
    s.phase = 1 - s.phase;
    s.stage = 'green';
    s.elapsed -= ALL_RED;
  }
}

/** Put a fixed-time junction straight into its scheduled state. */
export function syncFixed(j: Junction, sig: Signals, t: number): void {
  const st = fixedState(sig, j.offset, t);
  j.signal.phase = st.phase;
  j.signal.stage = st.stage;
  j.signal.elapsed = st.elapsed;
}
