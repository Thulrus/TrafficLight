/**
 * A running simulation: one scene under one signal plan.
 *
 * How a car gets through a junction
 * ---------------------------------
 * Approaching the stop line, a car asks whether it may go. If yes, and it is
 * close enough that it would rather not stop, it *commits*: it holds its
 * movement through the junction until its tail has cleared the far side,
 * and no conflicting movement can be committed to meanwhile. One rule does
 * the work that three overlapping rules did before (following, merging,
 * yielding), and it covers all-red clearance for free: a car still crossing
 * when the light changes holds its movement, so cross traffic waits.
 *
 * May it go? Its light must be green, or yellow with too little room left
 * to stop comfortably (the real dilemma zone, which needs bounded braking to
 * exist at all). Nobody may hold a conflicting movement. A turn across
 * traffic must also find a gap in it: no oncoming car due within the
 * driver's critical gap. And unless drivers are set to block the box, there
 * must be room on the far side.
 *
 * Each tick, decisions and accelerations are all computed from the same
 * snapshot before anything moves, so no car sees a neighbour half-updated.
 *
 * Lanes
 * -----
 * Each lane is single-file, and a car is in exactly one. A car changes lane
 * when its next turn cannot be made from the lane it is in (mandatory), or
 * when the next lane offers a clearly better place in the queue
 * (discretionary). Either way the move happens in one step, and only into a
 * gap where neither it nor the car it pulls in front of has to brake harder
 * than a set limit, well short of B_MAX. A car that cannot reach its lane by
 * the time it is close to the stop line gives up and goes where its lane
 * goes, as drivers do; that is counted (`missedTurns`), never hidden.
 */

import type { Scene, Signals } from './config';
import { buildNetwork, Edge, Junction, Link, Movement, Network, Road, Turn } from './network';
import { expSample, stream, Rng } from './rng';
import { B_MAX, STOPPED, Vehicle } from './vehicle';
import { CLEARANCE, computeOffsets, desiredPhase, Light, lightFor, stepSignal, syncFixed } from './signals';
import { Headline, Metrics, SAMPLE_EVERY, TRACE_EVERY } from './metrics';

/** Simulation step, seconds. */
export const DT = 0.1;
/** Cars further than this from the stop line make no decision yet, m. */
const HORIZON = 70;
/** How far ahead a car looks for a leader, m. */
const LOOKAHEAD = 200;
/** Arrivals held outside one entry before further ones are counted lost. */
const MAX_QUEUE = 300;
/** Seconds after a lane change before a car considers another. */
const LANE_COOLDOWN = 3;
/** Braking a lane change may ask of either car, discretionary / mandatory, m/s². */
const B_SAFE = 2;
const B_SAFE_MANDATORY = 4;
/** A discretionary change must improve the car's prospects by this much, m/s². */
const LANE_GAIN = 0.4;
/** No discretionary changes this close to the stop line, m. */
const SETTLE = 15;
/** No lane changes at all this close to the stop line, m. */
const NO_CHANGE = 4;
/** A car still in the wrong lane this close to the line takes what its lane offers, m. */
const GIVE_UP = 10;
/** How fast a lane change is drawn, m/s sideways. Drawing only. */
const LAT_RATE = 2.5;

export interface CommitEvent {
  t: number;
  vehicle: Vehicle;
  move: Movement;
  light: Light;
  /** Distance to the stop line when committing. */
  d: number;
  /** Whether the car could have stopped comfortably. */
  canStop: boolean;
  sneaker: boolean;
}

export class World {
  readonly scene: Scene;
  signals: Signals;
  readonly net: Network;
  readonly metrics = new Metrics();
  t = 0;
  vehicles: Vehicle[] = [];
  /** Ticks where a car had to be held back beyond its braking ability. */
  hardBrakes = 0;
  /** Seconds for which nothing in the network has moved. */
  frozenFor = 0;
  gridlocked = false;
  onCommit: ((e: CommitEvent) => void) | null = null;

  private nextId = 1;
  private readonly limit: number;
  /** Roads with more than one lane: the only places a car can change lane. */
  private readonly multiLane: Road[];

  constructor(scene: Scene, signals: Signals) {
    this.scene = { ...scene };
    this.signals = { ...signals };
    this.limit = scene.speedLimit / 3.6;
    this.net = buildNetwork(this.scene, (k) => stream(scene.seed, k));
    this.multiLane = this.net.roads.filter((r) => r.all.length > 1 && r.role !== 'exit');
    for (const e of this.net.entries) {
      e.nextArrival = e.rate > 0 ? expSample(e.arrivalsRng, e.rate) : Infinity;
    }
    this.metrics.lights = this.net.corridor.junctions.map(() => []);
    this.applySignals(signals, true);
  }

  /** Change how the lights are run, live. Traffic carries on as it is. */
  applySignals(sig: Signals, initial = false): void {
    const prev = this.signals.strategy;
    this.signals = { ...sig };
    computeOffsets(this.net, this.signals, this.scene.spacing, this.scene.seed);
    for (const j of this.net.junctions) {
      if (initial && sig.strategy === 'fixed') syncFixed(j, this.signals, this.t);
      if (sig.strategy === 'manual' && (initial || prev !== 'manual')) {
        j.manualTarget = j.signal.phase;
      }
      j.lastDetect = this.t;
    }
  }

  /** Manual control: ask a junction to give the other street green. */
  toggle(j: Junction): void {
    if (j.signal.stage !== 'green') return;
    j.manualTarget = 1 - j.signal.phase;
  }

  advance(seconds: number): void {
    const n = Math.round(seconds / DT);
    for (let i = 0; i < n; i++) this.step();
  }

  step(): void {
    this.t += DT;
    const t = this.t;

    for (const j of this.net.junctions) {
      stepSignal(j, desiredPhase(j, this.signals, t), DT);
    }
    for (const e of this.net.entries) this.spawn(e);
    this.laneChanges();

    for (const v of this.vehicles) v.permitted = false;
    for (const j of this.net.junctions) this.decide(j);

    // Accelerations, all from the same snapshot.
    for (const edge of this.net.edges) {
      const vs = edge.vehicles;
      for (let k = 0; k < vs.length; k++) vs[k].acc = this.accel(vs[k], k);
    }

    // Move. Front-first on each edge, so a follower is clamped against
    // where its leader is now, never where it was.
    let moving = false;
    for (const edge of this.net.edges) {
      const vs = edge.vehicles;
      for (let k = 0; k < vs.length; k++) {
        const veh = vs[k];
        const v1 = Math.max(0, veh.v + veh.acc * DT);
        let ds: number;
        if (v1 === 0 && veh.acc < 0) {
          ds = Math.min(veh.v * DT, (veh.v * veh.v) / (2 * -veh.acc));
        } else {
          ds = ((veh.v + v1) / 2) * DT;
        }
        let vNew = v1;
        const room = this.room(veh, k);
        if (ds > room) {
          if (ds - room > 0.05) this.hardBrakes++;
          ds = Math.max(0, room);
          vNew = Math.min(vNew, ds / DT);
        }
        veh.s += ds;
        veh.v = vNew;
        veh.noteSpeed();
        if (vNew > STOPPED) moving = true;
      }
    }

    this.transitions();

    if (moving || this.vehicles.length === 0) {
      this.frozenFor = 0;
      this.gridlocked = false;
    } else {
      this.frozenFor += DT;
      // Frozen for longer than any light can stay red means a light change
      // came and released nobody. Shorter freezes are ordinary congestion:
      // in a saturated grid every queue can be waiting on a red at once.
      if (this.frozenFor > this.longestRed()) this.gridlocked = this.stuckAtGreen();
    }

    this.observe();
  }

  // ── Demand ────────────────────────────────────────────────────────────

  private spawn(e: Network['entries'][number]): void {
    while (e.nextArrival <= this.t) {
      const k = e.count++;
      // A stream per vehicle: its traits and route depend only on which
      // car it is, never on what the signals did before it arrived.
      const rng = stream(this.scene.seed, 'vehicle', e.id, k);
      const plan = this.planTurns(e.road, rng);
      const route = this.routeFrom(this.lanesFor(e.road, plan[0])[0], 0, plan);
      if (e.queue.length < MAX_QUEUE) {
        e.queue.push(new Vehicle(this.nextId++, plan, route, rng, this.limit, e.nextArrival, e.id));
      } else {
        this.metrics.overflow++;
      }
      e.nextArrival += expSample(e.arrivalsRng, e.rate);
    }
    if (!e.queue.length) return;
    const veh = e.queue[0];
    // Into whichever lane suits the first turn and has most room.
    let link: Link | null = null;
    let room = -Infinity;
    for (const l of this.lanesFor(e.road, veh.wantTurn)) {
      const tail = l.vehicles[l.vehicles.length - 1];
      const r = tail ? tail.s - tail.length : Infinity;
      if (r > room) {
        room = r;
        link = l;
      }
    }
    if (!link || room < veh.s0 + 0.5) return;
    const last = link.vehicles[link.vehicles.length - 1];
    e.queue.shift();
    if (veh.route[0] !== link) veh.setRoute(this.routeFrom(link, 0, veh.plan));
    veh.s = 0;
    // Traffic arrives moving: the edge of the map is not a stop sign.
    veh.v = last ? Math.min(veh.desired(), last.v, Math.max(0, (room - veh.s0) / veh.T)) : veh.desired();
    veh.armIfMoving();
    link.vehicles.push(veh);
    this.vehicles.push(veh);
  }

  /**
   * The turn wanted at each junction, walking the grid street by street.
   * Lanes play no part, so the plan, and the random numbers drawn for it,
   * are the same whatever the lanes or the signals.
   */
  private planTurns(entry: Road, rng: Rng): Turn[] {
    const plan: Turn[] = [];
    let j = entry.to!;
    let arm = entry.toArm;
    const pL = this.scene.leftTurn;
    const pR = this.scene.rightTurn;
    for (let hop = 0; hop < 40; hop++) {
      const r = rng();
      // Turning probabilities apply per junction, so a long random walk is
      // possible; past a dozen junctions everyone heads straight out.
      let turn: Turn = r < pL ? 'left' : r < pL + pR ? 'right' : 'through';
      if (hop >= 12) turn = 'through';
      plan.push(turn);
      const out = j.outRoads[j.movements.find((x) => x.inArm === arm && x.turn === turn)!.outArm]!;
      if (out.role === 'exit') break;
      j = out.to!;
      arm = out.toArm;
    }
    return plan;
  }

  /**
   * Concrete edges from a lane onwards, following the plan where the lanes
   * allow it. Where a lane cannot make the planned turn, the route goes the
   * way the lane does; the car will try to change lanes before it gets
   * there, and the route is rebuilt when it does.
   */
  private routeFrom(lane: Link, hop: number, plan: Turn[]): Edge[] {
    const route: Edge[] = [lane];
    let cur = lane;
    for (let h = hop; cur.role !== 'exit' && h < hop + 60; h++) {
      const want = plan[h] ?? 'through';
      const m = cur.moves.find((x) => x.turn === want) ?? cur.moves.find((x) => x.turn === 'through') ?? cur.moves[0];
      route.push(m, m.outLink);
      cur = m.outLink;
    }
    return route;
  }

  /** Through lanes a car can make `turn` from, or head for the bay from. */
  private lanesFor(road: Road, turn: Turn): Link[] {
    const ok = road.lanes.filter((l) => l.turns.includes(turn));
    return ok.length ? ok : [road.lanes[0]];
  }

  // ── Lane changes ──────────────────────────────────────────────────────

  private laneChanges(): void {
    for (const v of this.vehicles) {
      v.wantsLane = null;
      v.yieldTo = null;
    }
    for (const road of this.multiLane) {
      for (const lane of road.all) {
        // A copy: changes move cars between these arrays.
        for (const veh of [...lane.vehicles]) this.considerLaneChange(veh, lane);
      }
    }
    // Courtesy. In a stopped queue the gaps are a couple of metres and
    // nobody could ever merge, so a car that must change lanes and cannot
    // is let in: the first car behind it in the lane it needs holds back
    // (in `accel`) and opens a gap, braking no harder than B_SAFE_MANDATORY. Without
    // this, measured during development, nearly a third of cars on a busy
    // grid with heavy turning missed a turn.
    for (const road of this.multiLane) {
      for (const lane of road.all) {
        for (const m of lane.vehicles) {
          const to = m.wantsLane;
          if (!to) continue;
          for (const o of to.vehicles) {
            if (o.s > m.s) continue;
            if (!o.committed && (!o.yieldTo || o.yieldTo.s < m.s)) o.yieldTo = m;
            break;
          }
        }
      }
    }
  }

  private considerLaneChange(veh: Vehicle, lane: Link): void {
    if (veh.committed) return;
    const d = lane.length - veh.s;
    const want = veh.wantTurn;
    const ready =
      !veh.holding.length && veh.s - veh.length > 1 && d > NO_CHANGE && this.t - veh.lastLaneChange >= LANE_COOLDOWN;
    if (ready) {
      let target: Link | null = null;
      let bSafe = B_SAFE;
      if (!lane.turns.includes(want)) {
        target = this.towards(lane, want, veh);
        bSafe = B_SAFE_MANDATORY;
        // Waiting for the bay to open counts as wanting into it.
        veh.wantsLane = target ?? (lane.road.bay && want === 'left' ? lane.road.bay : null);
      } else if (!lane.bay && d > SETTLE) {
        target = this.betterLane(veh, lane, want);
      }
      if (target && this.safeToEnter(veh, target, bSafe)) {
        this.changeLane(veh, lane, target);
        veh.wantsLane = null;
      }
    }
    const now = veh.edge as Link;
    if (!now.turns.includes(veh.wantTurn) && now.length - veh.s < GIVE_UP) {
      veh.plan[veh.hop] = (veh.next as Movement).turn;
      this.metrics.missedTurns++;
    }
  }

  /** The next lane over towards one the turn can be made from. */
  private towards(lane: Link, want: Turn, veh: Vehicle): Link | null {
    const road = lane.road;
    if (lane.bay) return null;
    if (want === 'left' && road.bay) {
      if (lane.lane > 0) return road.lanes[lane.lane - 1];
      return veh.s - veh.length >= road.bay.opensAt ? road.bay : null;
    }
    let best = -1;
    for (const l of road.lanes) {
      if (l.turns.includes(want) && (best < 0 || Math.abs(l.lane - lane.lane) < Math.abs(best - lane.lane))) best = l.lane;
    }
    if (best < 0) return null;
    return road.lanes[lane.lane + Math.sign(best - lane.lane)];
  }

  /** An adjacent lane that serves the same turn and promises clearly more. */
  private betterLane(veh: Vehicle, lane: Link, want: Turn): Link | null {
    const here = this.prospect(veh, lane, want);
    let best: Link | null = null;
    let bestAcc = here + LANE_GAIN;
    for (const i of [lane.lane - 1, lane.lane + 1]) {
      const l = lane.road.lanes[i];
      if (!l || !l.turns.includes(want)) continue;
      const a = this.prospect(veh, l, want);
      if (a > bestAcc) {
        bestAcc = a;
        best = l;
      }
    }
    return best;
  }

  /**
   * The acceleration a car would have in a lane: following whoever is ahead
   * there, or stopping at the line if its light is not green. Both lanes
   * are judged the same way, so the comparison is fair.
   */
  private prospect(veh: Vehicle, lane: Link, want: Turn): number {
    const v0 = veh.desired();
    let lead: Vehicle | null = null;
    for (const o of lane.vehicles) {
      if (o === veh || o.s <= veh.s) break;
      lead = o;
    }
    if (lead) return veh.idm(v0, lead.s - lead.length - veh.s, veh.v - lead.v);
    const m = lane.moves.find((x) => x.turn === want);
    if (m && lightFor(m) !== 'green') return veh.idm(v0, lane.length - veh.s + veh.s0 - 1, veh.v);
    return veh.freeAcc(v0);
  }

  /**
   * Is there a gap in `to` at the car's position that neither it nor the car
   * behind would need to brake harder than `bSafe` for?
   */
  private safeToEnter(veh: Vehicle, to: Link, bSafe: number): boolean {
    const s = veh.s;
    const back = s - veh.length;
    if (back < to.opensAt) return false;
    const vs = to.vehicles;
    let k = 0;
    while (k < vs.length && vs[k].s > s) k++;
    const ok = (follower: Vehicle, leader: Vehicle, gap: number) =>
      gap >= 1 && follower.idm(follower.desired(), gap, follower.v - leader.v) >= -bSafe;

    const lead = k > 0 ? vs[k - 1] : null;
    if (lead) {
      if (!ok(veh, lead, lead.s - lead.length - s)) return false;
    } else {
      // A car that has just turned out of the lane still has its tail in it.
      for (const m of to.moves) {
        const l = m.vehicles[m.vehicles.length - 1];
        if (l && l.s < l.length && !ok(veh, l, to.length - s + l.s - l.length)) return false;
      }
    }

    const fol = k < vs.length ? vs[k] : null;
    if (fol) {
      // Pulling in ahead of a car committed to the junction would leave an
      // uncommitted car in front of a committed one, holding its movement
      // through a red while it waits.
      if (fol.committed || !ok(fol, veh, back - fol.s)) return false;
    } else if (to.from) {
      // Nobody behind on the lane: check cars turning into it, or committed
      // to turning into it, from the junction behind.
      for (const m of to.from.movements) {
        if (m.outLink !== to) continue;
        for (const o of m.vehicles) if (!ok(o, veh, back + m.length - o.s)) return false;
        for (const o of m.reserved) {
          if (o.edge === m.inLink && !ok(o, veh, back + m.length + m.inLink.length - o.s)) return false;
        }
      }
    }
    // Never take room on a block that cars already in the junction behind
    // are counting on, or they stop with their tails in the box.
    if (!this.scene.blockBox && to.role === 'internal' && !this.exitHasRoom(to, veh)) return false;
    return true;
  }

  private changeLane(veh: Vehicle, from: Link, to: Link): void {
    from.vehicles.splice(from.vehicles.indexOf(veh), 1);
    let k = 0;
    while (k < to.vehicles.length && to.vehicles[k].s > veh.s) k++;
    to.vehicles.splice(k, 0, veh);
    veh.setRoute([...veh.route.slice(0, veh.idx), ...this.routeFrom(to, veh.hop, veh.plan)]);
    veh.lastLaneChange = this.t;
    veh.lat += from.offset - to.offset;
    this.metrics.laneChanges++;
  }

  // ── Junction decisions ────────────────────────────────────────────────

  private decide(j: Junction): void {
    // Per approach, the first car that has not yet committed. Cars commit
    // in order down a lane, and nobody commits past an uncommitted car.
    const heads: { link: Link; i: number }[] = [];
    for (const road of j.inRoads) {
      if (!road) continue;
      for (const link of road.all) {
        let i = 0;
        while (i < link.vehicles.length && link.vehicles[i].committed) i++;
        if (i < link.vehicles.length) heads.push({ link, i });
      }
    }
    // Lowest vehicle id first: arrival order, stable and deterministic.
    while (heads.length) {
      let best = 0;
      for (let h = 1; h < heads.length; h++) {
        if (heads[h].link.vehicles[heads[h].i].id < heads[best].link.vehicles[heads[best].i].id) best = h;
      }
      const head = heads[best];
      const veh = head.link.vehicles[head.i];
      const m = veh.next as Movement;
      const d = head.link.length - veh.s;
      if (d > HORIZON) {
        heads.splice(best, 1);
        continue;
      }
      // A car in the wrong lane for its turn does not go; it is still
      // trying to change lanes (or about to give up and go this way).
      const go = m.turn === veh.wantTurn && this.canGo(veh, m, d, head.i === 0);
      const commitAt = (veh.v * veh.v) / (2 * veh.bComf) + 3;
      if (go && d <= commitAt) {
        this.commit(veh, m, d);
        head.i++;
        if (head.i >= head.link.vehicles.length) heads.splice(best, 1);
      } else {
        veh.permitted = go;
        heads.splice(best, 1);
      }
    }
  }

  private canGo(veh: Vehicle, m: Movement, d: number, front: boolean): boolean {
    const light = lightFor(m);
    if (light === 'red') return false;
    if (light !== 'green') {
      const canStop = (veh.v * veh.v) / (2 * veh.bComf) <= d;
      // A left-turner already waiting at the line goes when the oncoming
      // stream stops for its own yellow: the "sneaker" that gets most
      // permissive left turns through a busy junction.
      const sneaker = m.turn === 'left' && front && d < 4 && veh.v < 3;
      if (light === 'clearance' && !sneaker) return false;
      if (light === 'yellow' && canStop && !sneaker) return false;
    }
    for (const c of m.conflicts) {
      for (const h of c.reserved) {
        // A car with right of way that has committed but is still on its
        // approach is judged like any oncoming car: by when it arrives, not
        // by the fact of its commitment. Oncoming cars commit up to ~50 m
        // out, and what matters to a turner is whether it can clear first.
        if (c.rank < m.rank && h.edge === c.inLink) {
          const d2 = c.inLink.length - h.s;
          if ((d2 < 3 ? 0 : d2 / Math.max(h.v, 2)) < veh.critGap) return false;
          continue;
        }
        return false;
      }
    }
    if (!this.scene.blockBox && !this.exitHasRoom(m.outLink, veh)) return false;
    if (m.rank > 0 && !this.gapOk(veh, m)) return false;
    return true;
  }

  private commit(veh: Vehicle, m: Movement, d: number): void {
    veh.committed = true;
    veh.holding.push({ move: m, outIdx: veh.idx + 2 });
    m.reserved.push(veh);
    if (this.onCommit) {
      const light = lightFor(m);
      this.onCommit({
        t: this.t,
        vehicle: veh,
        move: m,
        light,
        d,
        canStop: (veh.v * veh.v) / (2 * veh.bComf) <= d,
        sneaker: light !== 'green' && m.turn === 'left' && d < 4 && veh.v < 3,
      });
    }
  }

  /**
   * Room on the far side for one more car, if everything ahead stops.
   *
   * Every car on the link, and every car committed towards it, is counted
   * at its standstill length. An earlier version projected a moving
   * leader forward instead, on the theory that it would have moved on by
   * the time we arrived. When the queue ahead stopped, cars were left with
   * their tails in the junction, holding it against the cross street, and
   * a dense grid locked solid with every driver "keeping the box clear".
   */
  private exitHasRoom(link: Link, veh: Vehicle): boolean {
    if (link.role === 'exit') return true;
    let used = 1; // the front car stops short of the next stop line
    for (const v of link.vehicles) used += v.length + v.s0;
    for (const m of link.from!.movements) {
      if (m.outLink !== link) continue;
      for (const r of m.reserved) if (r.edge !== link) used += r.length + r.s0;
    }
    return link.length - used >= veh.length + veh.s0;
  }

  /** Is there a big enough gap in traffic that has right of way? */
  private gapOk(veh: Vehicle, m: Movement): boolean {
    for (const c of m.conflicts) {
      if (c.rank >= m.rank) continue;
      const lc = lightFor(c);
      if (lc === 'red') continue;
      for (const o of c.inLink.vehicles) {
        const d2 = c.inLink.length - o.s;
        if (d2 > 150) break;
        if (o.next !== c) {
          // A car waiting to go elsewhere holds back everyone behind it.
          if (o.v < STOPPED && !o.committed) break;
          continue;
        }
        if (o.committed) continue; // holds a reservation: checked already
        // On yellow, only cars that cannot stop will come through.
        if (lc !== 'green' && (o.v * o.v) / (2 * o.bComf) <= d2) continue;
        const eta = d2 < 3 ? 0 : d2 / Math.max(o.v, 2);
        if (eta < veh.critGap) return false;
      }
    }
    return true;
  }

  // ── Car following ─────────────────────────────────────────────────────

  /** Nearest obstacle ahead: gap to it and its speed. */
  private leader(veh: Vehicle, k: number): { gap: number; v: number } | null {
    const edge = veh.edge;
    if (k > 0) {
      const l = edge.vehicles[k - 1];
      return { gap: l.s - l.length - veh.s, v: l.v };
    }
    let dist = edge.length - veh.s;
    let best: { gap: number; v: number } | null = null;
    // A car that has just turned off this lane still has its tail across
    // the stop line, whichever way it went.
    if (edge.kind === 'link') {
      for (const m of edge.moves) {
        const l = m.vehicles[m.vehicles.length - 1];
        if (l && l.s < l.length) {
          const gap = dist + l.s - l.length;
          if (!best || gap < best.gap) best = { gap, v: l.v };
        }
      }
    }
    for (let r = veh.idx + 1; r < veh.route.length && dist < LOOKAHEAD; r++) {
      const e = veh.route[r];
      if (e.kind === 'move' && r > veh.idx + 1) break; // next junction decides for itself
      if (r === veh.idx + 1 && e.kind === 'move' && !veh.committed && !veh.permitted) break;
      const vs = e.vehicles;
      if (vs.length) {
        const l = vs[vs.length - 1];
        const gap = dist + l.s - l.length;
        if (!best || gap < best.gap) best = { gap, v: l.v };
        break;
      }
      dist += e.length;
    }
    return best;
  }

  private mustStopAtLine(veh: Vehicle): boolean {
    const nx = veh.next;
    return veh.edge.kind === 'link' && !!nx && nx.kind === 'move' && !veh.committed;
  }

  private accel(veh: Vehicle, k: number): number {
    const v0 = veh.desired();
    let a = veh.freeAcc(v0);
    const l = this.leader(veh, k);
    if (l) a = Math.min(a, veh.idm(v0, l.gap, veh.v - l.v));
    const tl = veh.wantsLane;
    if (tl) {
      // Line up with a gap in the lane you need: follow the car that would
      // be ahead of you there, and ease off to drop behind one that is
      // level with you. Without this, cars drove alongside the lane they
      // needed for 150 m, level with someone the whole way, and missed
      // their turn. It is also how a full turn bay spills back into the
      // through lane: the turner waits behind the end of the bay's queue.
      let lead: Vehicle | null = null;
      for (const o of tl.vehicles) {
        if (o.s <= veh.s) break;
        lead = o;
      }
      if (lead) {
        const gap = lead.s - lead.length - veh.s;
        if (gap >= 1) {
          a = Math.min(a, Math.max(-B_SAFE_MANDATORY, veh.idm(v0, gap, veh.v - lead.v)));
        } else if (veh.v > 1) {
          a = Math.min(a, -1.5);
        }
      }
    }
    const y = veh.yieldTo;
    if (y) {
      // Hold back behind a car waiting to merge in, or drop back if level
      // with it, braking no harder than a mandatory lane change may ask.
      const gap = y.s - y.length - veh.s;
      if (gap >= 1) a = Math.min(a, Math.max(-B_SAFE_MANDATORY, veh.idm(v0, gap, veh.v - y.v)));
      else if (veh.v > 1) a = Math.min(a, -1.5);
    }
    const edge = veh.edge;
    if (this.mustStopAtLine(veh) && !veh.permitted) {
      // The stop line as a stationary leader, so the car halts 1 m short.
      a = Math.min(a, veh.idm(v0, edge.length - veh.s + veh.s0 - 1, veh.v));
    }
    const nx = veh.next;
    if (nx && nx.vMax < veh.v) {
      // Slow for a turn before reaching it, not on it.
      const d = Math.max(0.5, edge.length - veh.s);
      const need = (veh.v * veh.v - nx.vMax * nx.vMax) / (2 * d);
      if (need > 0.5) a = Math.min(a, -need);
    }
    return Math.max(a, -B_MAX);
  }

  /** How far this car may move this tick without touching anything. */
  private room(veh: Vehicle, k: number): number {
    let room = Infinity;
    const l = this.leader(veh, k);
    if (l) room = l.gap - 0.2;
    if (this.mustStopAtLine(veh)) room = Math.min(room, veh.edge.length - veh.s - 0.05);
    return Math.max(0, room);
  }

  // ── Movement between edges ────────────────────────────────────────────

  private transitions(): void {
    let finished = false;
    for (const edge of this.net.edges) {
      const vs = edge.vehicles;
      while (vs.length && vs[0].s >= edge.length) {
        const veh = vs[0];
        if (edge.kind === 'link' && edge.role === 'exit') {
          vs.shift();
          this.finish(veh);
          finished = true;
          continue;
        }
        const nx = veh.next!;
        if (nx.kind === 'move' && !veh.committed) {
          veh.s = edge.length - 0.01;
          break;
        }
        vs.shift();
        veh.s -= edge.length;
        veh.idx++;
        nx.vehicles.push(veh);
        if (nx.kind === 'move') {
          veh.committed = false; // spent; holding stays
          veh.hop++;
        }
      }
    }
    for (const veh of this.vehicles) {
      if (veh.lat !== 0) veh.lat = Math.sign(veh.lat) * Math.max(0, Math.abs(veh.lat) - LAT_RATE * DT);
      if (!veh.holding.length) continue;
      veh.holding = veh.holding.filter((h) => {
        const clear = veh.idx > h.outIdx || (veh.idx === h.outIdx && veh.s >= veh.length + 0.5);
        if (clear) this.unreserve(h.move, veh);
        return !clear;
      });
    }
    if (finished) this.vehicles = this.vehicles.filter((v) => !v.finished);
  }

  private unreserve(m: Movement, veh: Vehicle): void {
    const i = m.reserved.indexOf(veh);
    if (i >= 0) m.reserved.splice(i, 1);
  }

  private finish(veh: Vehicle): void {
    for (const h of veh.holding) this.unreserve(h.move, veh);
    veh.holding = [];
    veh.finished = true;
    const travel = this.t - veh.arrival;
    this.metrics.record({
      t: this.t,
      travel,
      delay: Math.max(0, travel - veh.freeFlowTime),
      stops: veh.stops,
      from: veh.entryId,
      to: (veh.route[veh.route.length - 1] as Link).road.id,
    });
  }

  private longestRed(): number {
    const s = this.signals;
    if (s.strategy === 'fixed') return s.cycle + 5;
    if (s.strategy === 'manual') return 60;
    return 2 * (s.maxGreen + CLEARANCE) + 5;
  }

  private stuckAtGreen(): boolean {
    for (const j of this.net.junctions) {
      for (const road of j.inRoads) {
        for (const link of road?.all ?? []) {
          const f = link.vehicles[0];
          if (f && link.length - f.s < 5 && lightFor(f.next as Movement) === 'green') return true;
        }
      }
    }
    return false;
  }

  // ── Observation ───────────────────────────────────────────────────────

  private observe(): void {
    const m = this.metrics;
    const t = this.t;
    if (t - m.lastSample >= SAMPLE_EVERY - 1e-9) {
      m.lastSample = t;
      const w = m.windowStats(t, 120);
      m.series.push({
        t,
        // No finished trips means no delay figure, not a delay of zero.
        delay: w.trips ? w.delay : NaN,
        throughput: w.throughput,
        inNetwork: this.vehicles.length,
        waiting: this.waiting,
      });
    }
    if (t - m.lastTrace >= TRACE_EVERY - 1e-9) {
      m.lastTrace = t;
      const c = this.net.corridor;
      c.east.forEach((slot, i) => {
        for (const e of slot) for (const v of e.vehicles) m.trace.push({ t, pos: c.eastStart[i] + v.s, v: v.v, east: true });
      });
      c.west.forEach((slot, i) => {
        for (const e of slot) for (const v of e.vehicles) m.trace.push({ t, pos: c.total - (c.westStart[i] + v.s), v: v.v, east: false });
      });
      c.junctions.forEach((cj, i) => {
        const light = lightFor(cj.eastMove);
        const hist = m.lights[i];
        if (!hist.length || hist[hist.length - 1].light !== light) hist.push({ t, light });
      });
      if (m.trace.length > 40000 || Math.round(t / TRACE_EVERY) % 200 === 0) m.pruneTrace(t);
    }
  }

  get waiting(): number {
    let n = 0;
    for (const e of this.net.entries) n += e.queue.length;
    return n;
  }

  get stopped(): number {
    let n = 0;
    for (const v of this.vehicles) if (v.v < STOPPED) n++;
    return n;
  }

  headline(window?: number): Headline {
    const w = this.metrics.windowStats(this.t, window);
    let lost = this.metrics.completedDelay;
    for (const v of this.vehicles) lost += Math.max(0, this.t - v.arrival - v.freeFlowSoFar());
    for (const e of this.net.entries) for (const v of e.queue) lost += this.t - v.arrival;
    return { ...w, hoursLost: lost / 3600 };
  }
}
