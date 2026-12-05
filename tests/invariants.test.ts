/**
 * Physical invariants and honest instrumentation.
 *
 * These check what must be true of any traffic, not what this version
 * happens to output: cars never overlap, never brake harder than tyres
 * allow, never enter on red, never share a junction with a conflicting
 * movement, and nothing vanishes. When one fails, first ask whether the
 * simulation is wrong. Every check here was written because the previous
 * version got it wrong, or because this one did during development.
 */

import { describe, expect, it } from 'vitest';
import { DEFAULT_SCENE, DEFAULT_SIGNALS, Scene, Signals, Strategy } from '../src/sim/config';
import { World, DT, CommitEvent } from '../src/sim/world';
import { B_MAX } from '../src/sim/vehicle';
import { ALL_RED, YELLOW } from '../src/sim/signals';
import { opposite } from '../src/sim/network';

const scene = (s: Partial<Scene>): Scene => ({ ...DEFAULT_SCENE, ...s });
const sigs = (s: Partial<Signals>): Signals => ({ ...DEFAULT_SIGNALS, ...s });

interface Watch {
  overlaps: number;
  conflictsOccupied: number;
  maxDecel: number;
  badCommits: CommitEvent[];
  staleHolds: number;
  arrivals: number;
}

/** Run a world while checking every invariant on every tick. */
function watch(w: World, seconds: number): Watch {
  const out: Watch = { overlaps: 0, conflictsOccupied: 0, maxDecel: 0, badCommits: [], staleHolds: 0, arrivals: 0 };
  w.onCommit = (e) => {
    const ok =
      e.light === 'green' ||
      (e.light === 'yellow' && (!e.canStop || e.sneaker)) ||
      (e.light === 'clearance' && e.sneaker);
    if (!ok) out.badCommits.push(e);
  };
  const prev = new Map<number, number>();
  for (let i = 0; i < seconds / DT; i++) {
    w.step();
    for (const v of w.vehicles) {
      const p = prev.get(v.id);
      if (p !== undefined) out.maxDecel = Math.max(out.maxDecel, (p - v.v) / DT);
      prev.set(v.id, v.v);
    }
    for (const e of w.net.edges) {
      for (let k = 1; k < e.vehicles.length; k++) {
        const a = e.vehicles[k - 1];
        const b = e.vehicles[k];
        if (a.s - a.length - b.s < -0.01) out.overlaps++;
      }
    }
    for (const m of w.net.movements) {
      if (!m.vehicles.length) continue;
      for (const c of m.conflicts) if (c.vehicles.length) out.conflictsOccupied++;
      for (const h of m.reserved) if (h.finished) out.staleHolds++;
    }
  }
  out.arrivals = w.net.entries.reduce((a, e) => a + e.count, 0);
  return out;
}

const CASES: [string, Partial<Scene>, Partial<Signals>][] = [
  ['single junction, fixed', { cols: 1, rows: 1, mainVolume: 600, sideVolume: 400, leftTurn: 0.1, rightTurn: 0.1 }, {}],
  ['grid, actuated', { cols: 3, rows: 2, mainVolume: 500, sideVolume: 350 }, { strategy: 'actuated' }],
  ['grid, max pressure', { cols: 3, rows: 3, mainVolume: 450, sideVolume: 450 }, { strategy: 'pressure' }],
  ['close junctions, random offsets', { cols: 3, rows: 1, spacing: 50, mainVolume: 600, sideVolume: 250 }, { coordination: 'random' }],
  ['dense grid, drivers block the box', { cols: 3, rows: 3, spacing: 100, mainVolume: 700, sideVolume: 700, leftTurn: 0.15, rightTurn: 0.15, blockBox: true }, {}],
  ['heavy turning', { cols: 2, rows: 2, leftTurn: 0.35, rightTurn: 0.35, mainVolume: 400, sideVolume: 400 }, { strategy: 'actuated' }],
];

describe('physical invariants', () => {
  for (const [name, sc, sg] of CASES) {
    describe(name, () => {
      const w = new World(scene(sc), sigs(sg));
      const r = watch(w, 900);

      it('cars never overlap in a lane', () => expect(r.overlaps).toBe(0));
      it('nobody brakes harder than tyres allow', () => {
        expect(r.maxDecel).toBeLessThanOrEqual(B_MAX + 1e-6);
        expect(w.hardBrakes).toBe(0);
      });
      it('conflicting movements are never occupied at once', () => expect(r.conflictsOccupied).toBe(0));
      it('nobody enters on red, or on a yellow they could stop for', () => expect(r.badCommits).toEqual([]));
      it('no vehicle that has left still holds a junction', () => expect(r.staleHolds).toBe(0));
      it('nothing vanishes: every arrival is finished, driving, waiting or counted lost', () => {
        const accounted = w.metrics.trips.length + w.vehicles.length + w.waiting + w.metrics.overflow;
        expect(accounted).toBe(r.arrivals);
      });
      it('traffic actually completes trips', () => expect(w.metrics.trips.length).toBeGreaterThan(50));
    });
  }
});

describe('signals', () => {
  it('a fixed-time green wave turns each light green on schedule', () => {
    const sc = scene({ cols: 5, rows: 1, spacing: 300, mainVolume: 0, sideVolume: 0 });
    const sig = sigs({ coordination: 'east', waveSpeed: 50, cycle: 60 });
    const w = new World(sc, sig);
    const onsets: number[][] = w.net.grid.map(() => []);
    const was = w.net.grid.map((col) => col[0].signal.phase === 0 && col[0].signal.stage === 'green');
    for (let i = 0; i < 300 / DT; i++) {
      w.step();
      w.net.grid.forEach((col, c) => {
        const s = col[0].signal;
        const g = s.phase === 0 && s.stage === 'green';
        if (g && !was[c]) onsets[c].push(w.t);
        was[c] = g;
      });
    }
    const travel = 300 / (50 / 3.6);
    for (let c = 1; c < 5; c++) {
      // Successive onsets at one junction are a cycle apart...
      expect(onsets[c][1] - onsets[c][0]).toBeCloseTo(60, 0);
      // ...and each junction trails the one before by the travel time.
      const lag = (((onsets[c][1] - onsets[c - 1][1]) % 60) + 60) % 60;
      expect(lag).toBeCloseTo(travel % 60, 0);
    }
  });

  for (const strategy of ['fixed', 'actuated', 'pressure', 'manual'] as Strategy[]) {
    it(`every change of right of way goes through yellow and all-red (${strategy})`, () => {
      const w = new World(scene({ cols: 2, rows: 2, mainVolume: 500, sideVolume: 400 }), sigs({ strategy }));
      const stageStart = new Map<number, { stage: string; t: number }>();
      const violations: string[] = [];
      for (let i = 0; i < 600 / DT; i++) {
        if (strategy === 'manual' && i % 150 === 0) for (const j of w.net.junctions) w.toggle(j);
        w.step();
        for (const j of w.net.junctions) {
          const prev = stageStart.get(j.id);
          const s = j.signal;
          if (!prev || prev.stage !== s.stage) {
            if (prev) {
              const lasted = w.t - prev.t;
              if (prev.stage === 'yellow' && lasted < YELLOW - DT) violations.push(`short yellow ${lasted}`);
              if (prev.stage === 'allred' && lasted < ALL_RED - DT) violations.push(`short all-red ${lasted}`);
              const order: Record<string, string> = { green: 'yellow', yellow: 'allred', allred: 'green' };
              if (order[prev.stage] !== s.stage) violations.push(`${prev.stage} -> ${s.stage}`);
            }
            stageStart.set(j.id, { stage: s.stage, t: w.t });
          }
        }
      }
      expect(violations).toEqual([]);
    });
  }
});

describe('junction geometry', () => {
  const w = new World(scene({ cols: 1, rows: 1 }), sigs({}));
  const j = w.net.junctions[0];
  const move = (a: number, turn: string) => j.movements.find((m) => m.inArm === a && m.turn === turn)!;

  it('a left turn crosses the oncoming stream and a right turn does not, on every arm', () => {
    for (let a = 0; a < 4; a++) {
      const oncoming = move(opposite(a), 'through');
      expect(move(a, 'left').conflicts).toContain(oncoming);
      expect(move(a, 'right').conflicts).not.toContain(oncoming);
    }
  });

  it('turns go to the driver’s own left and right', () => {
    // Arms: 0 east, 1 north, 2 west, 3 south. From the north you drive
    // south, so left is east and right is west.
    expect(move(1, 'left').outArm).toBe(0);
    expect(move(1, 'right').outArm).toBe(2);
    expect(move(2, 'left').outArm).toBe(1); // eastbound turns left to the north
    expect(move(0, 'left').outArm).toBe(3); // westbound turns left to the south
  });

  it('crossing streets conflict, and opposing left turns pass without conflict', () => {
    expect(move(1, 'through').conflicts).toContain(move(0, 'through'));
    expect(move(1, 'left').conflicts).not.toContain(move(3, 'left'));
  });

  it('every lane ends where the next one starts', () => {
    for (const m of w.net.movements) {
      const a = m.inLink.path.pointAt(m.inLink.length);
      const b = m.path.pointAt(0);
      expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeLessThan(1e-6);
      const c = m.path.pointAt(m.length);
      const d = m.outLink.path.pointAt(0);
      expect(Math.hypot(c.x - d.x, c.y - d.y)).toBeLessThan(1e-6);
    }
  });
});

describe('reproducibility and fair comparison', () => {
  const sc = scene({ cols: 2, rows: 2, mainVolume: 450, sideVolume: 350 });

  it('the same settings produce exactly the same run', () => {
    const a = new World(sc, sigs({}));
    const b = new World(sc, sigs({}));
    a.advance(400);
    b.advance(400);
    expect(a.metrics.trips).toEqual(b.metrics.trips);
  });

  it('different signals face identical traffic: same arrivals, same intended routes', () => {
    const seen = (sig: Signals) => {
      const w = new World(sc, sig);
      const out = new Map<string, string>();
      for (let i = 0; i < 400 / DT; i++) {
        w.step();
        for (const e of w.net.entries) {
          for (const v of [...e.queue, ...e.link.vehicles]) {
            out.set(`${v.entryId}#${v.arrival.toFixed(6)}`, v.route.map((r) => r.id).join(','));
          }
        }
      }
      return out;
    };
    const fixed = seen(sigs({ strategy: 'fixed' }));
    const pressure = seen(sigs({ strategy: 'pressure' }));
    expect(fixed.size).toBeGreaterThan(100);
    // Arrivals seen by both runs must agree on everything.
    let shared = 0;
    for (const [k, route] of fixed) {
      if (pressure.has(k)) {
        shared++;
        expect(pressure.get(k)).toBe(route);
      }
    }
    expect(shared).toBeGreaterThan(fixed.size * 0.9);
  });
});

describe('behaviour', () => {
  it('a junction below capacity stays bounded: queues clear every cycle', () => {
    const w = new World(scene({ cols: 1, rows: 1, mainVolume: 300, sideVolume: 200, leftTurn: 0.05, rightTurn: 0.05 }), sigs({}));
    w.advance(300);
    let peak = 0;
    for (let i = 0; i < 1500; i++) {
      w.advance(1);
      peak = Math.max(peak, w.vehicles.length + w.waiting);
    }
    expect(peak).toBeLessThan(60);
    expect(w.waiting).toBeLessThan(5);
  });

  // Keeping the box clear does not make a grid immune to gridlock: driven
  // over capacity for long enough, a ring of full streets around one block
  // can lock with nobody in any junction (each front car waits to turn into
  // the next full street). What it does, measured, is keep a grid near
  // capacity flowing, and serve more traffic than drivers who block.
  const nearCapacity = { cols: 3, rows: 3, spacing: 100, mainVolume: 300, sideVolume: 300, leftTurn: 0.1, rightTurn: 0.1 };

  it('near capacity, a grid whose drivers keep the box clear keeps flowing', () => {
    for (let seed = 1; seed <= 3; seed++) {
      const w = new World(scene({ ...nearCapacity, seed }), sigs({}));
      w.advance(1500);
      expect(w.gridlocked).toBe(false);
      const before = w.metrics.trips.length;
      w.advance(300);
      expect(w.metrics.trips.length - before).toBeGreaterThan(150);
    }
  });

  it('blocking the box costs throughput', () => {
    const served = (blockBox: boolean) => {
      let n = 0;
      for (let seed = 1; seed <= 3; seed++) {
        const w = new World(scene({ ...nearCapacity, blockBox, seed }), sigs({}));
        w.advance(1200);
        n += w.metrics.trips.length;
      }
      return n;
    };
    expect(served(false)).toBeGreaterThan(served(true) * 1.05);
  });

  it('the headline delay is the mean of the trips it summarises', () => {
    const w = new World(scene({}), sigs({}));
    w.advance(900);
    const h = w.headline(300);
    const recent = w.metrics.trips.filter((t) => t.t >= w.t - 300);
    expect(h.trips).toBe(recent.length);
    expect(h.delay).toBeCloseTo(recent.reduce((a, t) => a + t.delay, 0) / recent.length, 6);
    expect(h.hoursLost * 3600).toBeGreaterThanOrEqual(w.metrics.completedDelay);
  });
});
