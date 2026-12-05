/**
 * Everything needed to reproduce a run, split in two.
 *
 * `Scene` is the world: streets, traffic and drivers. `Signals` is how the
 * lights are run. Compare mode runs one scene under two signal plans, and
 * keeping the two apart in the type is what guarantees a comparison changes
 * only the lights: "same streets, same drivers, different lights".
 */

export interface Scene {
  /** Junctions along the main (east–west) street. */
  cols: number;
  /** Junctions along the side (north–south) streets. */
  rows: number;
  /** Distance between neighbouring junction centres, metres. */
  spacing: number;
  /** km/h */
  speedLimit: number;
  /** Through lanes in each direction on the main (east–west) streets. */
  mainLanes: number;
  /** Through lanes in each direction on the side (north–south) streets. */
  sideLanes: number;
  /** A left-turn bay on every approach, so turners queue out of the way. */
  turnBays: boolean;
  /** Arrivals per hour at each main-street entry (east and west edges). */
  mainVolume: number;
  /** Arrivals per hour at each side-street entry (north and south edges). */
  sideVolume: number;
  /** Probability of turning left at any junction. */
  leftTurn: number;
  /** Probability of turning right at any junction. */
  rightTurn: number;
  /**
   * When true, drivers enter a junction even with no room on the far side,
   * and can end up stuck in it across the other street's green.
   */
  blockBox: boolean;
  seed: number;
}

export type Strategy = 'fixed' | 'actuated' | 'pressure' | 'manual';

/**
 * How fixed-time signals line up with their neighbours. Offsets are measured
 * from a single network clock, so every option is a statement about when
 * each junction's main-street green starts relative to the others.
 */
export type Coordination = 'together' | 'random' | 'east' | 'west' | 'twoway';

export interface Signals {
  strategy: Strategy;
  /** Fixed time: seconds for one full cycle of both phases. */
  cycle: number;
  /** Fixed time: share of the available green given to the main street. */
  mainShare: number;
  coordination: Coordination;
  /** Fixed time: speed of the green wave, km/h. */
  waveSpeed: number;
  /** Actuated / pressure: shortest green before a switch is considered. */
  minGreen: number;
  /** Actuated / pressure: longest green while the other street waits. */
  maxGreen: number;
  /** Actuated: seconds without an arriving car before green gives up. */
  gap: number;
}

export const DEFAULT_SCENE: Scene = {
  cols: 3,
  rows: 2,
  spacing: 200,
  speedLimit: 50,
  mainLanes: 1,
  sideLanes: 1,
  turnBays: false,
  mainVolume: 350,
  sideVolume: 220,
  leftTurn: 0.05,
  rightTurn: 0.08,
  blockBox: false,
  seed: 1,
};

export const DEFAULT_SIGNALS: Signals = {
  strategy: 'fixed',
  cycle: 60,
  mainShare: 0.5,
  coordination: 'together',
  waveSpeed: 50,
  minGreen: 6,
  maxGreen: 45,
  gap: 2.5,
};

export const LIMITS = {
  cols: [1, 6],
  rows: [1, 5],
  spacing: [40, 400],
  speedLimit: [30, 70],
  lanes: [1, 3],
  volume: [0, 1200],
  turn: [0, 0.4],
  cycle: [30, 150],
  mainShare: [0.2, 0.8],
  waveSpeed: [20, 90],
  minGreen: [4, 20],
  maxGreen: [15, 90],
  gap: [1, 6],
} as const;
