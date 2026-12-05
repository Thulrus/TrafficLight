/**
 * What a run cost, measured.
 *
 * Delay is travel time minus the time the same route takes on an empty road
 * at the driver's own speed. It starts the moment a car arrives at the edge
 * of the network wanting in, not when it finds room to enter. Once demand
 * exceeds what the lights can serve, much of the cost is the queue
 * *outside*, and leaving it out would make an overloaded network look fine.
 */

export interface Trip {
  /** Time of completion. */
  t: number;
  travel: number;
  delay: number;
  stops: number;
  /** Entry the trip started from, e.g. "A1-west". */
  from: string;
  /** Id of the exit road it left by. */
  to: number;
}

export interface Sample {
  t: number;
  /** Mean delay of trips completed in the trailing window, s. */
  delay: number;
  /** Completed trips per hour over the trailing window. */
  throughput: number;
  inNetwork: number;
  waiting: number;
}

export interface TracePoint {
  t: number;
  /** Metres from the west end of the corridor. */
  pos: number;
  v: number;
  east: boolean;
}

export interface Headline {
  delay: number;
  stops: number;
  throughput: number;
  trips: number;
  /** Person-hours lost so far, completed and in-progress trips alike. */
  hoursLost: number;
}

export const WINDOW = 300;
export const SAMPLE_EVERY = 5;
export const TRACE_EVERY = 0.5;
export const TRACE_KEEP = 240;

export class Metrics {
  trips: Trip[] = [];
  series: Sample[] = [];
  trace: TracePoint[] = [];
  /** Per corridor junction: [t, light] whenever the light changes. */
  lights: { t: number; light: string }[][] = [];
  completedDelay = 0;
  overflow = 0;
  /** Cars that could not reach the lane for their turn and went another way. */
  missedTurns = 0;
  laneChanges = 0;
  lastSample = -Infinity;
  lastTrace = -Infinity;

  record(trip: Trip): void {
    this.trips.push(trip);
    this.completedDelay += trip.delay;
  }

  /** Stats over trips that finished in the trailing window ending at t. */
  windowStats(t: number, window = WINDOW): { delay: number; stops: number; throughput: number; trips: number } {
    let n = 0;
    let d = 0;
    let st = 0;
    for (let i = this.trips.length - 1; i >= 0; i--) {
      const trip = this.trips[i];
      if (trip.t < t - window) break;
      n++;
      d += trip.delay;
      st += trip.stops;
    }
    const span = Math.max(1, Math.min(window, t));
    return {
      delay: n ? d / n : 0,
      stops: n ? st / n : 0,
      throughput: (n / span) * 3600,
      trips: n,
    };
  }

  pruneTrace(t: number): void {
    const cut = t - TRACE_KEEP;
    let i = 0;
    while (i < this.trace.length && this.trace[i].t < cut) i++;
    if (i > 0) this.trace.splice(0, i);
    for (const l of this.lights) {
      let k = 0;
      while (k < l.length - 1 && l[k + 1].t < cut) k++;
      if (k > 0) l.splice(0, k);
    }
  }
}
