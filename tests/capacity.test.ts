/**
 * The capacity meter is only honest if its saturation flow matches the
 * simulation's. Re-measure it: a single junction, no turns, demand far
 * beyond capacity, cars counted per hour of green.
 */

import { describe, expect, it } from 'vitest';
import { DEFAULT_SCENE, DEFAULT_SIGNALS } from '../src/sim/config';
import { World } from '../src/sim/world';
import { CLEARANCE, fixedGreens } from '../src/sim/signals';
import { SAT_FLOW, webster } from '../src/sim/capacity';

describe('capacity', () => {
  it('SAT_FLOW matches the measured discharge rate within 6%', () => {
    const sig = { ...DEFAULT_SIGNALS, cycle: 60, mainShare: 0.5 };
    const [g0, g1] = fixedGreens(sig);
    const cycle = g0 + g1 + 2 * CLEARANCE;
    let total = 0;
    for (let seed = 1; seed <= 3; seed++) {
      const w = new World({ ...DEFAULT_SCENE, cols: 1, rows: 1, mainVolume: 1200, sideVolume: 1200, leftTurn: 0, rightTurn: 0, seed }, sig);
      w.advance(300);
      const n0 = w.metrics.trips.length;
      w.advance(1800);
      // Four lanes, half an hour: cars per lane per hour of green.
      total += ((w.metrics.trips.length - n0) / 4 / 0.5) / (g0 / cycle);
    }
    const measured = total / 3;
    expect(Math.abs(measured - SAT_FLOW) / SAT_FLOW).toBeLessThan(0.06);
  });

  it('two lanes serve close to twice what one does', () => {
    // Drivers choose the lane with most room, and change into a shorter
    // queue, so a second lane is used nearly as fully as the first.
    const sig = { ...DEFAULT_SIGNALS, cycle: 60, mainShare: 0.5 };
    const served = (mainLanes: number) => {
      let n = 0;
      for (let seed = 1; seed <= 3; seed++) {
        const w = new World({ ...DEFAULT_SCENE, cols: 1, rows: 1, mainLanes, sideLanes: 1, mainVolume: 2400, sideVolume: 100, leftTurn: 0, rightTurn: 0, seed }, sig);
        w.advance(300);
        const n0 = w.metrics.trips.filter((t) => t.from.endsWith('east') || t.from.endsWith('west')).length;
        w.advance(1200);
        n += w.metrics.trips.filter((t) => t.from.endsWith('east') || t.from.endsWith('west')).length - n0;
      }
      return n;
    };
    const ratio = served(2) / served(1);
    expect(ratio).toBeGreaterThan(1.85);
    expect(ratio).toBeLessThan(2.1);
  });

  it('Webster gives the busier street more green and a longer cycle as demand rises', () => {
    const light = webster({ ...DEFAULT_SCENE, mainVolume: 300, sideVolume: 200 });
    const busy = webster({ ...DEFAULT_SCENE, mainVolume: 600, sideVolume: 400 });
    expect(busy.cycle).toBeGreaterThan(light.cycle);
    expect(light.mainShare).toBeGreaterThan(0.5);
  });
});
