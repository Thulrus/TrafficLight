/**
 * The road network: roads between junctions, lanes on roads, movements
 * through junctions.
 *
 * Every junction is generated from one description of an arm, rotated four
 * ways. Nothing is written out per direction. The old version hand-wired
 * each arm and got left and right swapped on two of them for a long time;
 * here an arm cannot disagree with another, because there is only one.
 *
 * A `Road` is one direction of a street between two junctions (or between a
 * junction and the edge of the map). It carries one or more through lanes
 * and, optionally, a left-turn bay. Each lane is its own single-file `Link`,
 * and each lane says which turns may be made from it: left from the bay, or
 * from the innermost lane when there is no bay; right from the outermost
 * lane; through from every through lane. With one lane and no bay that lane
 * allows everything, and the network is exactly the one-lane network the
 * measurements in the README were taken on.
 *
 * Which movements conflict is derived from geometry, not listed. Two
 * movements from different approaches conflict when their paths pass closer
 * than two cars can side by side, or when they end in the same lane. With
 * one lane per direction this gives exactly the sets the earlier rule gave
 * (two chords cross when their ends interleave around the junction), which
 * stopped being enough once an approach had several lanes ending at
 * different points.
 */

import { Path, Vec, add, cross, dot, intersectLines, len, rightOf, scale, sub, vec } from './geometry';
import type { Scene } from './config';
import type { Vehicle } from './vehicle';

export const LANE_W = 3.5;
/** From the crossing street's outer edge to the stop line, metres. */
const STOP_SETBACK = 5.5;
/** Length of a left-turn bay where the road is long enough, metres. */
export const BAY_LEN = 45;
/** Length of the road outside the grid where traffic arrives and leaves. */
export const EDGE_LEN = 160;
/** Lateral acceleration drivers accept on a turn, m/s². */
const TURN_LAT_ACC = 3.0;
/**
 * Paths closer than this conflict, metres: a car's width (1.9 m) and half a
 * metre to spare. Opposing left turns pass 2.65 m apart and do not conflict,
 * as at a real junction where they turn in front of each other.
 */
const CONFLICT_CLEAR = 2.4;

/** Arm 0 = east, 1 = north, 2 = west, 3 = south. Unit vector outwards. */
export const ARM_DIR: Vec[] = [vec(1, 0), vec(0, -1), vec(-1, 0), vec(0, 1)];
export const ARM_NAME = ['east', 'north', 'west', 'south'];
export const opposite = (arm: number) => (arm + 2) % 4;
/** Arms 0 and 2 belong to the main (east–west) street. */
export const isMainArm = (arm: number) => arm === 0 || arm === 2;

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

/** One direction of one street segment: its lanes, side by side. */
export interface Road {
  id: number;
  role: 'entry' | 'internal' | 'exit';
  from: Junction | null;
  fromArm: number;
  to: Junction | null;
  toArm: number;
  main: boolean;
  /** Through lanes, innermost (next to the centre line) first. */
  lanes: Link[];
  /** The left-turn bay, if the road has one. */
  bay: Link | null;
  /** Every lane: through lanes, then the bay. */
  all: Link[];
  length: number;
}

/** One lane of a road. */
export interface Link extends EdgeBase {
  kind: 'link';
  road: Road;
  role: Road['role'];
  from: Junction | null;
  fromArm: number;
  to: Junction | null;
  toArm: number;
  /** Through-lane index, 0 innermost; -1 for a bay. */
  lane: number;
  bay: boolean;
  /**
   * Distance along the road where this lane begins. A bay opens only in the
   * last stretch before the stop line; before that its space is painted
   * median, and nobody may be in it.
   */
  opensAt: number;
  /** Lateral offset of the lane centre from the street's centre line, m. */
  offset: number;
  /** Turns that may be made from this lane at the junction ahead. */
  turns: Turn[];
  /** Movements leaving this lane. */
  moves: Movement[];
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
  /**
   * Distance from the centre to the stop line on each arm. A wider crossing
   * street pushes the stop lines back, so the box grows with the lanes.
   */
  stop: number[];
  inRoads: (Road | null)[];
  outRoads: (Road | null)[];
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
  road: Road;
  main: boolean;
  /** Arrivals per second. */
  rate: number;
  nextArrival: number;
  count: number;
  /** Vehicles that have arrived but found no room to enter yet. */
  queue: Vehicle[];
  arrivalsRng: () => number;
}

/** A piece of carriageway to draw, along its centre line. */
export interface Pavement {
  a: Vec;
  b: Vec;
  /** Half the paved width, metres. */
  half: number;
}

export interface Corridor {
  /**
   * Eastbound edges along the middle row, in order. Each slot holds the
   * parallel edges at that point: every lane of a road, or every through
   * movement across a junction.
   */
  east: Edge[][];
  /** Westbound edges along the middle row, in order. */
  west: Edge[][];
  /** Cumulative start of each eastbound slot, metres from the west end. */
  eastStart: number[];
  westStart: number[];
  total: number;
  /** Stop-line positions of each junction, metres from the west end. */
  junctions: { junction: Junction; pos: number; eastMove: Movement }[];
  /** Where trips driving the whole corridor leave the network. */
  eastExit: Road;
  westExit: Road;
  row: number;
}

export interface Network {
  junctions: Junction[];
  grid: Junction[][];
  roads: Road[];
  links: Link[];
  movements: Movement[];
  edges: Edge[];
  entries: Entry[];
  pavement: Pavement[];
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

/** Shortest distance between two segments. */
function segDist(a: Vec, b: Vec, c: Vec, d: Vec): number {
  const r = sub(b, a);
  const s = sub(d, c);
  const den = cross(r, s);
  if (Math.abs(den) > 1e-12) {
    const t = cross(sub(c, a), s) / den;
    const u = cross(sub(c, a), r) / den;
    if (t >= 0 && t <= 1 && u >= 0 && u <= 1) return 0;
  }
  const ptSeg = (p: Vec, q0: Vec, q1: Vec) => {
    const e = sub(q1, q0);
    const l2 = dot(e, e);
    const k = l2 > 0 ? Math.max(0, Math.min(1, dot(sub(p, q0), e) / l2)) : 0;
    return len(sub(p, add(q0, scale(e, k))));
  };
  return Math.min(ptSeg(a, c, d), ptSeg(b, c, d), ptSeg(c, a, b), ptSeg(d, a, b));
}

/** Closest approach of two paths, as the cars actually drive them. */
export function pathGap(p: Path, q: Path): number {
  let best = Infinity;
  for (let i = 0; i + 1 < p.pts.length; i++) {
    for (let k = 0; k + 1 < q.pts.length; k++) {
      best = Math.min(best, segDist(p.pts[i], p.pts[i + 1], q.pts[k], q.pts[k + 1]));
      if (best === 0) return 0;
    }
  }
  return best;
}

/** The turns allowed from a lane, given how many through lanes it has beside it. */
function laneTurns(lane: number, lanes: number, bays: boolean): Turn[] {
  if (lane < 0) return ['left'];
  const t: Turn[] = ['through'];
  if (lane === 0 && !bays) t.push('left');
  if (lane === lanes - 1) t.push('right');
  return t;
}

export function buildNetwork(scene: Scene, rngForSeed: (k: string) => () => number): Network {
  const { cols, rows, spacing } = scene;
  const limit = scene.speedLimit / 3.6;
  const bays = scene.turnBays;
  const nLanes = (main: boolean) => (main ? scene.mainLanes : scene.sideLanes);
  // Half a street's width: its lanes one way, plus the bay (or the painted
  // median where the bay has not opened yet).
  const streetHalf = (main: boolean) => LANE_W * (nLanes(main) + (bays ? 1 : 0));
  const laneOffset = (lane: number) => (lane < 0 ? LANE_W / 2 : LANE_W * (lane + (bays ? 1 : 0)) + LANE_W / 2);
  let nextId = 0;

  const junctions: Junction[] = [];
  const grid: Junction[][] = [];
  for (let c = 0; c < cols; c++) {
    grid.push([]);
    for (let r = 0; r < rows; r++) {
      // East and west arms cross the side street; north and south the main.
      const ew = streetHalf(false) + STOP_SETBACK;
      const ns = streetHalf(true) + STOP_SETBACK;
      const j: Junction = {
        id: nextId++,
        name: `${COL_LETTERS[c]}${r + 1}`,
        col: c,
        row: r,
        center: vec(c * spacing, r * spacing),
        stop: [ew, ns, ew, ns],
        inRoads: [null, null, null, null],
        outRoads: [null, null, null, null],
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
  const inPoint = (j: Junction, arm: number, off: number) => {
    const u = ARM_DIR[arm];
    return add(add(j.center, scale(u, j.stop[arm])), scale(rightOf(scale(u, -1)), off));
  };
  const outPoint = (j: Junction, arm: number, off: number) => {
    const u = ARM_DIR[arm];
    return add(add(j.center, scale(u, j.stop[arm])), scale(rightOf(u), off));
  };
  const neighbour = (j: Junction, arm: number): Junction | null => {
    const d = ARM_DIR[arm];
    const c = j.col + Math.round(d.x);
    const r = j.row + Math.round(d.y);
    if (c < 0 || r < 0 || c >= cols || r >= rows) return null;
    return grid[c][r];
  };

  const roads: Road[] = [];
  const links: Link[] = [];
  const mkRoad = (
    pathFor: (off: number) => Path,
    role: Road['role'],
    from: Junction | null,
    fromArm: number,
    to: Junction | null,
    toArm: number,
    main: boolean,
  ): Road => {
    const road: Road = { id: -1, role, from, fromArm, to, toArm, main, lanes: [], bay: null, all: [], length: 0 };
    const n = nLanes(main);
    const mk = (lane: number): Link => {
      const path = pathFor(laneOffset(lane));
      const l: Link = {
        kind: 'link',
        id: nextId++,
        path,
        length: path.length,
        vMax: limit,
        vehicles: [],
        road,
        role,
        from,
        fromArm,
        to,
        toArm,
        lane,
        bay: lane < 0,
        opensAt: 0,
        offset: laneOffset(lane),
        turns: laneTurns(lane, n, bays),
        moves: [],
      };
      links.push(l);
      return l;
    };
    for (let i = 0; i < n; i++) road.lanes.push(mk(i));
    road.length = road.lanes[0].length;
    if (bays && role !== 'exit') {
      road.bay = mk(-1);
      // On a short block the bay takes most of it, but leaves room to get
      // into it from the junction behind.
      road.bay.opensAt = road.length - Math.min(BAY_LEN, road.length * 0.6);
    }
    road.all = road.bay ? [...road.lanes, road.bay] : [...road.lanes];
    road.id = nextId++;
    roads.push(road);
    return road;
  };

  const entries: Entry[] = [];
  const pavement: Pavement[] = [];

  for (const j of junctions) {
    for (let arm = 0; arm < 4; arm++) {
      const u = ARM_DIR[arm];
      const main = isMainArm(arm);
      const n = neighbour(j, arm);
      if (n) {
        const r = mkRoad((off) => Path.line(outPoint(j, arm, off), inPoint(n, opposite(arm), off)), 'internal', j, arm, n, opposite(arm), main);
        j.outRoads[arm] = r;
        n.inRoads[opposite(arm)] = r;
        if (j.id < n.id) {
          pavement.push({ a: add(j.center, scale(u, j.stop[arm])), b: add(n.center, scale(u, -n.stop[opposite(arm)])), half: streetHalf(main) });
        }
      } else {
        j.outRoads[arm] = mkRoad(
          (off) => {
            const s = outPoint(j, arm, off);
            return Path.line(s, add(s, scale(u, EDGE_LEN)));
          },
          'exit',
          j,
          arm,
          null,
          -1,
          main,
        );
        const entry = mkRoad(
          (off) => {
            const e = inPoint(j, arm, off);
            return Path.line(add(e, scale(u, EDGE_LEN)), e);
          },
          'entry',
          null,
          -1,
          j,
          arm,
          main,
        );
        j.inRoads[arm] = entry;
        pavement.push({ a: add(j.center, scale(u, j.stop[arm])), b: add(j.center, scale(u, j.stop[arm] + EDGE_LEN)), half: streetHalf(main) });
        const id = `${j.name}-${ARM_NAME[arm]}`;
        entries.push({
          id,
          road: entry,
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
      const inRoad = j.inRoads[a];
      if (!inRoad) continue;
      for (const inLink of inRoad.all) {
        for (let b = 0; b < 4; b++) {
          if (b === a) continue;
          const dIn = scale(ARM_DIR[a], -1);
          const dOut = ARM_DIR[b];
          const turn = turnOf(dIn, dOut);
          if (!turn || !inLink.turns.includes(turn)) continue;
          // Through traffic keeps its lane; a left turn ends in the
          // innermost lane and a right turn in the outermost, as the road
          // rules ask. Drivers change lanes afterwards if they need to.
          const out = j.outRoads[b]!;
          const outLink =
            turn === 'through' ? out.lanes[Math.min(inLink.lane, out.lanes.length - 1)] : turn === 'left' ? out.lanes[0] : out.lanes[out.lanes.length - 1];
          const p0 = inPoint(j, a, inLink.offset);
          const p1 = outPoint(j, b, outLink.offset);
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
            phase: isMainArm(a) ? 0 : 1,
            reserved: [],
          };
          inLink.moves.push(m);
          j.movements.push(m);
          j.phases[m.phase].push(m);
          movements.push(m);
        }
      }
    }

    for (const m1 of j.movements) {
      for (const m2 of j.movements) {
        // Movements from one approach leave side by side, or one behind
        // the other in the same lane, and never cross.
        if (m1 === m2 || m1.inArm === m2.inArm) continue;
        if (m1.outLink === m2.outLink || pathGap(m1.path, m2.path) < CONFLICT_CLEAR) m1.conflicts.push(m2);
      }
    }
  }

  // Middle-row corridor, for the space-time diagram.
  const row = Math.floor(rows / 2);
  const through = (j: Junction, a: number) => j.movements.filter((m) => m.inArm === a && m.turn === 'through');
  const eastEdges: Edge[][] = [grid[0][row].inRoads[2]!.all];
  for (let c = 0; c < cols; c++) {
    const j = grid[c][row];
    eastEdges.push(through(j, 2), j.outRoads[0]!.all);
  }
  const westEdges: Edge[][] = [grid[cols - 1][row].inRoads[0]!.all];
  for (let c = cols - 1; c >= 0; c--) {
    const j = grid[c][row];
    westEdges.push(through(j, 0), j.outRoads[2]!.all);
  }
  const starts = (es: Edge[][]) => {
    const out: number[] = [];
    let acc = 0;
    for (const e of es) {
      out.push(acc);
      acc += e[0].length;
    }
    return { out, acc };
  };
  const es = starts(eastEdges);
  const ws = starts(westEdges);
  const cjs: Corridor['junctions'] = [];
  for (let c = 0; c < cols; c++) {
    cjs.push({ junction: grid[c][row], pos: es.out[1 + 2 * c], eastMove: eastEdges[1 + 2 * c][0] as Movement });
  }

  // The view frames the junctions with some approach road showing. The
  // full entry roads run on out of frame.
  const pad = Math.min(EDGE_LEN, 110);
  return {
    junctions,
    grid,
    roads,
    links,
    movements,
    edges: [...links, ...movements],
    entries,
    pavement,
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
      eastExit: grid[cols - 1][row].outRoads[0]!,
      westExit: grid[0][row].outRoads[2]!,
      row,
    },
  };
}
