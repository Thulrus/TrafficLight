/**
 * The road network: links between junctions, movements through them.
 *
 * Every junction is generated from one description of an arm, rotated four
 * ways. Nothing is written out per direction. The old version hand-wired
 * each arm and got left and right swapped on two of them for a long time;
 * here an arm cannot disagree with another, because there is only one.
 *
 * Which movements conflict is derived, not listed. Each movement is a chord
 * between its entry and exit points on the junction's boundary; two chords
 * cross exactly when their endpoints interleave around it, and two movements
 * merge when they share an exit. That single rule covers through-vs-through,
 * left-vs-oncoming, and right-vs-opposing-left alike.
 */

import { Path, Vec, add, cross, dot, intersectLines, len, rightOf, scale, sub, vec } from './geometry';
import type { Scene } from './config';
import type { Vehicle } from './vehicle';

export const LANE_W = 3.5;
/** Half the junction box: from centre to the stop line. */
export const BOX_HALF = 9;
/** Length of the road outside the grid where traffic arrives and leaves. */
export const EDGE_LEN = 160;
/** Lateral acceleration drivers accept on a turn, m/s². */
const TURN_LAT_ACC = 3.0;

/** Arm 0 = east, 1 = north, 2 = west, 3 = south. Unit vector outwards. */
export const ARM_DIR: Vec[] = [vec(1, 0), vec(0, -1), vec(-1, 0), vec(0, 1)];
export const ARM_NAME = ['east', 'north', 'west', 'south'];
export const opposite = (arm: number) => (arm + 2) % 4;

export type Turn = 'through' | 'left' | 'right';

interface EdgeBase {
  id: number;
  path: Path;
  length: number;
  /** Speed limit on this edge, m/s. */
  vMax: number;
  /** Front-most first. Lanes are single-file, so order never changes. */
  vehicles: Vehicle[];
}

export interface Link extends EdgeBase {
  kind: 'link';
  role: 'entry' | 'internal' | 'exit';
  from: Junction | null;
  fromArm: number;
  to: Junction | null;
  toArm: number;
}

export interface Movement extends EdgeBase {
  kind: 'move';
  junction: Junction;
  inArm: number;
  outArm: number;
  turn: Turn;
  /** Lower goes first when two permitted movements conflict. */
  rank: number;
  inLink: Link;
  outLink: Link;
  conflicts: Movement[];
  /** Index of the signal phase that serves this movement. */
  phase: number;
  /** Vehicles holding this movement, from commitment until clear of it. */
  reserved: Vehicle[];
}

export type Edge = Link | Movement;

export type Stage = 'green' | 'yellow' | 'allred';

export interface SignalState {
  phase: number;
  stage: Stage;
  /** Seconds spent in the current stage. */
  elapsed: number;
}

export interface Junction {
  id: number;
  /** Grid label, e.g. "B2". */
  name: string;
  col: number;
  row: number;
  center: Vec;
  inLinks: (Link | null)[];
  outLinks: (Link | null)[];
  movements: Movement[];
  /** phases[p] = the movements green in phase p. Phase 0 is the main street. */
  phases: Movement[][];
  signal: SignalState;
  /** Controller memory: last time a car was seen in a detection zone. */
  lastDetect: number;
  /** Manual control: the phase the player asked for. */
  manualTarget: number;
  /** Offset (fixed time) currently in force, seconds. */
  offset: number;
}

export interface Entry {
  id: string;
  link: Link;
  main: boolean;
  /** Arrivals per second. */
  rate: number;
  nextArrival: number;
  count: number;
  /** Vehicles that have arrived but found no room to enter yet. */
  queue: Vehicle[];
  arrivalsRng: () => number;
}

/** A piece of carriageway to draw: a centreline with two lanes. */
export interface RoadPiece {
  a: Vec;
  b: Vec;
}

export interface Corridor {
  /** Eastbound edges along the middle row, in order. */
  east: Edge[];
  /** Westbound edges along the middle row, in order. */
  west: Edge[];
  /** Cumulative start of each eastbound edge, metres from the west end. */
  eastStart: number[];
  westStart: number[];
  total: number;
  /** Stop-line positions of each junction, metres from the west end. */
  junctions: { junction: Junction; pos: number; eastMove: Movement }[];
  row: number;
}

export interface Network {
  junctions: Junction[];
  grid: Junction[][];
  links: Link[];
  movements: Movement[];
  edges: Edge[];
  entries: Entry[];
  roads: RoadPiece[];
  bounds: { minX: number; minY: number; maxX: number; maxY: number };
  corridor: Corridor;
}

const COL_LETTERS = 'ABCDEFGHIJ';

function turnOf(dIn: Vec, dOut: Vec): Turn | null {
  const c = cross(dIn, dOut);
  const d = dot(dIn, dOut);
  if (d > 0.9) return 'through';
  if (d < -0.9) return null; // U-turn: not offered
  // +y is south, so a clockwise-looking cross product is a left turn.
  return c < 0 ? 'left' : 'right';
}

const RANK: Record<Turn, number> = { through: 0, right: 1, left: 2 };

/** True when angle x lies strictly inside the counter-clockwise arc a→b. */
function inArc(x: number, a: number, b: number): boolean {
  const TAU = Math.PI * 2;
  const norm = (t: number) => ((t % TAU) + TAU) % TAU;
  const span = norm(b - a);
  const off = norm(x - a);
  return off > 1e-9 && off < span - 1e-9;
}

export function buildNetwork(scene: Scene, rngForSeed: (k: string) => () => number): Network {
  const { cols, rows, spacing } = scene;
  const limit = scene.speedLimit / 3.6;
  const half = LANE_W / 2;
  let nextId = 0;

  const junctions: Junction[] = [];
  const grid: Junction[][] = [];
  for (let c = 0; c < cols; c++) {
    grid.push([]);
    for (let r = 0; r < rows; r++) {
      const j: Junction = {
        id: nextId++,
        name: `${COL_LETTERS[c]}${r + 1}`,
        col: c,
        row: r,
        center: vec(c * spacing, r * spacing),
        inLinks: [null, null, null, null],
        outLinks: [null, null, null, null],
        movements: [],
        phases: [[], []],
        signal: { phase: 0, stage: 'green', elapsed: 0 },
        lastDetect: 0,
        manualTarget: 0,
        offset: 0,
      };
      junctions.push(j);
      grid[c].push(j);
    }
  }

  // Lane centres where each arm meets the box. Inbound traffic drives
  // towards the centre (direction −u) and keeps to its own right.
  const inPoint = (j: Junction, arm: number) => {
    const u = ARM_DIR[arm];
    return add(add(j.center, scale(u, BOX_HALF)), scale(rightOf(scale(u, -1)), half));
  };
  const outPoint = (j: Junction, arm: number) => {
    const u = ARM_DIR[arm];
    return add(add(j.center, scale(u, BOX_HALF)), scale(rightOf(u), half));
  };
  const neighbour = (j: Junction, arm: number): Junction | null => {
    const d = ARM_DIR[arm];
    const c = j.col + Math.round(d.x);
    const r = j.row + Math.round(d.y);
    if (c < 0 || r < 0 || c >= cols || r >= rows) return null;
    return grid[c][r];
  };

  const links: Link[] = [];
  const mkLink = (
    path: Path,
    role: Link['role'],
    from: Junction | null,
    fromArm: number,
    to: Junction | null,
    toArm: number,
  ): Link => {
    const l: Link = {
      kind: 'link',
      id: nextId++,
      path,
      length: path.length,
      vMax: limit,
      vehicles: [],
      role,
      from,
      fromArm,
      to,
      toArm,
    };
    links.push(l);
    return l;
  };

  const entries: Entry[] = [];
  const roads: RoadPiece[] = [];

  for (const j of junctions) {
    for (let arm = 0; arm < 4; arm++) {
      const u = ARM_DIR[arm];
      const n = neighbour(j, arm);
      if (n) {
        const l = mkLink(Path.line(outPoint(j, arm), inPoint(n, opposite(arm))), 'internal', j, arm, n, opposite(arm));
        j.outLinks[arm] = l;
        n.inLinks[opposite(arm)] = l;
        if (j.id < n.id) {
          roads.push({ a: add(j.center, scale(u, BOX_HALF)), b: add(n.center, scale(u, -BOX_HALF)) });
        }
      } else {
        const exitStart = outPoint(j, arm);
        j.outLinks[arm] = mkLink(Path.line(exitStart, add(exitStart, scale(u, EDGE_LEN))), 'exit', j, arm, null, -1);
        const entryEnd = inPoint(j, arm);
        const entry = mkLink(Path.line(add(entryEnd, scale(u, EDGE_LEN)), entryEnd), 'entry', null, -1, j, arm);
        j.inLinks[arm] = entry;
        roads.push({ a: add(j.center, scale(u, BOX_HALF)), b: add(j.center, scale(u, BOX_HALF + EDGE_LEN)) });
        const main = arm === 0 || arm === 2;
        const id = `${j.name}-${ARM_NAME[arm]}`;
        entries.push({
          id,
          link: entry,
          main,
          rate: (main ? scene.mainVolume : scene.sideVolume) / 3600,
          nextArrival: 0,
          count: 0,
          queue: [],
          arrivalsRng: rngForSeed(`arrivals:${id}`),
        });
      }
    }
  }

  // Movements, and the conflicts between them.
  const movements: Movement[] = [];
  for (const j of junctions) {
    for (let a = 0; a < 4; a++) {
      const inLink = j.inLinks[a];
      if (!inLink) continue;
      for (let b = 0; b < 4; b++) {
        if (b === a) continue;
        const outLink = j.outLinks[b]!;
        const dIn = scale(ARM_DIR[a], -1);
        const dOut = ARM_DIR[b];
        const turn = turnOf(dIn, dOut);
        if (!turn) continue;
        const p0 = inPoint(j, a);
        const p1 = outPoint(j, b);
        let path: Path;
        let vMax = limit;
        if (turn === 'through') {
          path = Path.line(p0, p1);
        } else {
          const ctrl = intersectLines(p0, dIn, p1, dOut) ?? scale(add(p0, p1), 0.5);
          path = Path.bezier(p0, ctrl, p1);
          // A 90° arc between the two points has radius chord/√2.
          const radius = len(sub(p1, p0)) / Math.SQRT2;
          vMax = Math.min(limit, Math.sqrt(TURN_LAT_ACC * radius));
        }
        const m: Movement = {
          kind: 'move',
          id: nextId++,
          path,
          length: path.length,
          vMax,
          vehicles: [],
          junction: j,
          inArm: a,
          outArm: b,
          turn,
          rank: RANK[turn],
          inLink,
          outLink,
          conflicts: [],
          phase: a === 0 || a === 2 ? 0 : 1,
          reserved: [],
        };
        j.movements.push(m);
        j.phases[m.phase].push(m);
        movements.push(m);
      }
    }

    const ang = (p: Vec) => Math.atan2(p.y - j.center.y, p.x - j.center.x);
    for (const m1 of j.movements) {
      for (const m2 of j.movements) {
        if (m1 === m2 || m1.inArm === m2.inArm) continue;
        if (m1.outArm === m2.outArm) {
          m1.conflicts.push(m2); // merge
          continue;
        }
        const a1 = ang(inPoint(j, m1.inArm));
        const b1 = ang(outPoint(j, m1.outArm));
        const a2 = ang(inPoint(j, m2.inArm));
        const b2 = ang(outPoint(j, m2.outArm));
        if (inArc(a2, a1, b1) !== inArc(b2, a1, b1)) m1.conflicts.push(m2); // cross
      }
    }
  }

  // Middle-row corridor, for the space-time diagram.
  const row = Math.floor(rows / 2);
  const eastEdges: Edge[] = [];
  const westEdges: Edge[] = [];
  const cjs: Corridor['junctions'] = [];
  const findMove = (j: Junction, a: number, b: number) =>
    j.movements.find((m) => m.inArm === a && m.outArm === b)!;
  eastEdges.push(grid[0][row].inLinks[2]!);
  for (let c = 0; c < cols; c++) {
    const j = grid[c][row];
    const m = findMove(j, 2, 0);
    eastEdges.push(m, j.outLinks[0]!);
  }
  westEdges.push(grid[cols - 1][row].inLinks[0]!);
  for (let c = cols - 1; c >= 0; c--) {
    const j = grid[c][row];
    westEdges.push(findMove(j, 0, 2), j.outLinks[2]!);
  }
  const starts = (es: Edge[]) => {
    const out: number[] = [];
    let acc = 0;
    for (const e of es) {
      out.push(acc);
      acc += e.length;
    }
    return { out, acc };
  };
  const es = starts(eastEdges);
  const ws = starts(westEdges);
  for (let c = 0; c < cols; c++) {
    const j = grid[c][row];
    const m = findMove(j, 2, 0);
    cjs.push({ junction: j, pos: es.out[eastEdges.indexOf(m)], eastMove: m });
  }

  // The view frames the junctions with some approach road showing. The
  // full entry roads run on out of frame.
  const pad = Math.min(EDGE_LEN, 110);
  return {
    junctions,
    grid,
    links,
    movements,
    edges: [...links, ...movements],
    entries,
    roads,
    bounds: {
      minX: -pad,
      minY: -pad,
      maxX: (cols - 1) * spacing + pad,
      maxY: (rows - 1) * spacing + pad,
    },
    corridor: {
      east: eastEdges,
      west: westEdges,
      eastStart: es.out,
      westStart: ws.out,
      total: es.acc,
      junctions: cjs,
      row,
    },
  };
}
