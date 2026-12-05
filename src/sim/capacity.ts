/**
 * How much traffic a fixed-time signal can serve, and Webster's timing.
 *
 * SAT_FLOW is measured from this simulation, not taken from a manual:
 * a single saturated junction with no turning traffic discharges about
 * 1,550 cars per hour of green per lane, start-up losses included
 * (tests/capacity.test.ts re-measures it). That is in the usual range for
 * real urban lanes, which is a decent check that the driver model is sane.
 *
 * An approach with more lanes serves that many times as much. That is the
 * ideal, and tests/capacity.test.ts checks the simulation gets close to it
 * with two lanes, because drivers pick the lane with most room.
 *
 * Turning traffic is left out of the estimate on purpose. Permissive left
 * turns in a shared lane can cut capacity by a third or more, but by how much
 * depends on the oncoming flow in a way a single factor would misstate. The
 * meter says so instead of pretending to a precision it does not have.
 */

import type { Scene, Signals } from './config';
import { CLEARANCE, fixedGreens } from './signals';

export const SAT_FLOW = 1550;

export interface Load {
  /** Cars per hour the approach can serve. */
  capacity: number;
  demand: number;
  /** Demand as a fraction of capacity. */
  ratio: number;
}

/** Demand against capacity for the main and side street approaches. */
export function fixedLoad(scene: Scene, sig: Signals): { main: Load; side: Load } {
  const [g0, g1] = fixedGreens(sig);
  const cycle = g0 + g1 + 2 * CLEARANCE;
  const mk = (g: number, demand: number, lanes: number): Load => {
    const capacity = (SAT_FLOW * lanes * g) / cycle;
    return { capacity, demand, ratio: capacity > 0 ? demand / capacity : Infinity };
  };
  return { main: mk(g0, scene.mainVolume, scene.mainLanes), side: mk(g1, scene.sideVolume, scene.sideLanes) };
}

/**
 * Webster's cycle and split for the scene's demand.
 *
 * C = (1.5·L + 5) / (1 − Y), with L the lost time per cycle and Y the sum
 * of each phase's demand over saturation flow; green is then split in
 * proportion to demand. The classic method for an isolated junction. It
 * knows nothing about neighbours, so it says nothing about offsets.
 */
export function webster(scene: Scene): { cycle: number; mainShare: number } {
  const L = 2 * CLEARANCE;
  const yMain = scene.mainVolume / (SAT_FLOW * scene.mainLanes);
  const ySide = scene.sideVolume / (SAT_FLOW * scene.sideLanes);
  const Y = yMain + ySide;
  const raw = Y >= 0.9 ? 150 : (1.5 * L + 5) / (1 - Y);
  const cycle = Math.round(Math.max(40, Math.min(150, raw)));
  const mainShare = Y > 0 ? Math.max(0.2, Math.min(0.8, yMain / Y)) : 0.5;
  return { cycle, mainShare: Math.round(mainShare * 100) / 100 };
}
