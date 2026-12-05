/**
 * Vehicles and the Intelligent Driver Model.
 *
 * Parameters are the published IDM urban values (Treiber & Kesting), in
 * metres and seconds, varied per driver. The previous version worked in
 * pixels with no limit on braking, and measured peak decelerations of
 * ~160 g: cars avoided collisions by stopping dead from full speed, which
 * made every stop look and measure wrong. Here braking is capped at
 * B_MAX, about the limit of real tyres on dry tarmac.
 */

import type { Edge, Link, Movement, Turn } from './network';
import type { Rng } from './rng';
import { between } from './rng';

/** Hardest braking any driver will apply, m/s² (~0.9 g). */
export const B_MAX = 9;
export const CAR_LENGTH = 4.5;
export const CAR_WIDTH = 1.9;
/** Below this a vehicle counts as stopped, m/s. */
export const STOPPED = 0.5;

export class Vehicle {
  readonly id: number;
  /**
   * The turn wanted at each junction in turn, drawn once on arrival from the
   * car's own random stream. Lanes are not part of it: which lane a car is
   * in depends on the traffic around it, and so on the signals, so the
   * concrete route below is rebuilt from the plan whenever the car changes
   * lane. The plan is what two compared worlds share.
   */
  readonly intent: readonly Turn[];
  /** The plan as it stands: a missed turn overwrites its entry. */
  plan: Turn[];
  /** Index into `plan` of the next junction's turn. */
  hop = 0;
  route: Edge[];
  idx = 0;
  /** Position of the front bumper along the current edge, metres. */
  s = 0;
  /** m/s */
  v = 0;
  /** m/s², as decided this tick. */
  acc = 0;
  readonly length = CAR_LENGTH;

  // Driver traits.
  readonly v0: number;
  readonly aMax: number;
  readonly bComf: number;
  readonly T: number;
  readonly s0 = 2;
  /** Seconds of clear oncoming road needed to accept a turn across it. */
  readonly critGap: number;

  /** When the car arrived at the edge of the network, wanting in. */
  readonly arrival: number;
  readonly entryId: string;
  /** Free-flow time of the route as now planned; updated if it changes. */
  freeFlowTime: number;

  /** Simulation time of the last lane change. */
  lastLaneChange = -Infinity;
  /** The lane this car must get into and could not this tick. */
  wantsLane: Link | null = null;
  /** A car this one is letting in ahead of it from the next lane. */
  yieldTo: Vehicle | null = null;
  /**
   * Drawing only: metres the car is still drawn to the right of its lane
   * centre (negative: left), easing to zero after a lane change. The
   * simulation moves a car between lanes in one step.
   */
  lat = 0;

  /** Committed to the movement ahead: will not stop for the stop line. */
  committed = false;
  /** Allowed to approach the stop line without slowing for it this tick. */
  permitted = false;
  /**
   * Movements this vehicle holds, each until its tail has cleared it, with
   * the route index of the link beyond. A list, not one slot: where
   * junctions are close together a car commits to the next junction before
   * its tail has left the last one. A single slot overwrote the earlier
   * hold, which then never released and blocked that junction for good.
   */
  holding: { move: Movement; outIdx: number }[] = [];

  stops = 0;
  finished = false;
  private armed: boolean;

  constructor(id: number, plan: Turn[], route: Edge[], rng: Rng, speedLimit: number, arrival: number, entryId: string) {
    this.id = id;
    this.intent = [...plan];
    this.plan = plan;
    this.route = route;
    this.arrival = arrival;
    this.entryId = entryId;
    this.v0 = speedLimit * between(rng, 0.9, 1.1);
    this.aMax = between(rng, 1.2, 1.8);
    this.bComf = between(rng, 1.7, 2.3);
    this.T = between(rng, 1.0, 1.6);
    this.critGap = between(rng, 3.5, 5.5);
    this.freeFlowTime = 0;
    this.setRoute(route);
    this.armed = false;
  }

  /** Replace the route (from the current edge on) and its free-flow time. */
  setRoute(route: Edge[]): void {
    this.route = route;
    let ff = 0;
    for (const e of route) ff += e.length / Math.min(this.v0, e.vMax);
    this.freeFlowTime = ff;
  }

  /** The turn wanted at the next junction. */
  get wantTurn(): Turn {
    return this.plan[this.hop] ?? 'through';
  }

  get edge(): Edge {
    return this.route[this.idx];
  }

  get next(): Edge | undefined {
    return this.route[this.idx + 1];
  }

  /** Desired speed on the current edge. */
  desired(): number {
    return Math.min(this.v0, this.edge.vMax);
  }

  /** IDM acceleration towards a leader `gap` metres ahead, closing at dv. */
  idm(v0: number, gap: number, dv: number): number {
    const v = this.v;
    const sStar = this.s0 + Math.max(0, v * this.T + (v * dv) / (2 * Math.sqrt(this.aMax * this.bComf)));
    const g = Math.max(gap, 0.1);
    return this.aMax * (1 - Math.pow(v / v0, 4) - (sStar / g) * (sStar / g));
  }

  freeAcc(v0: number): number {
    return this.aMax * (1 - Math.pow(this.v / v0, 4));
  }

  /** Track stops: a stop counts once per halt, not once per tick. */
  noteSpeed(): void {
    if (this.armed && this.v < STOPPED) {
      this.stops++;
      this.armed = false;
    } else if (this.v > 3) {
      this.armed = true;
    }
  }

  armIfMoving(): void {
    this.armed = this.v > 3;
  }

  /** Free-flow seconds for the part of the route already driven. */
  freeFlowSoFar(): number {
    let t = 0;
    for (let i = 0; i < this.idx; i++) {
      const e = this.route[i];
      t += e.length / Math.min(this.v0, e.vMax);
    }
    return t + this.s / this.desired();
  }
}
