/** Plain-language descriptions of settings and states. */

import type { Signals, Strategy } from '../sim/config';
import type { Junction } from '../sim/network';
import { fixedGreens } from '../sim/signals';

export const STRATEGY_LABEL: Record<Strategy, string> = {
  fixed: 'Fixed time',
  actuated: 'Actuated',
  pressure: 'Max pressure',
  manual: 'Manual',
};

/** Short forms for tight spaces. */
export const STRATEGY_SHORT: Record<Strategy, string> = {
  fixed: 'Fixed',
  actuated: 'Actuated',
  pressure: 'Pressure',
  manual: 'You',
};

export const STRATEGY_HELP: Record<Strategy, string> = {
  fixed: 'Runs the same timetable over and over, whatever the traffic is doing. Most traffic lights in the world work like this.',
  actuated: 'Detectors before the stop line keep the green going while cars keep arriving. Once there is a gap, and someone is waiting on the other street, it switches.',
  pressure: 'Compares the queue each street would serve against how full the road beyond it is, and serves the higher “pressure”. A research favourite.',
  manual: 'You are the controller. Click a junction on the map to switch its lights.',
};

export const COORDINATION_LABEL = {
  together: 'All change together',
  random: 'Uncoordinated (random)',
  east: 'Green wave eastbound →',
  west: 'Green wave westbound ←',
  twoway: 'Alternating (two-way)',
} as const;

export function describeSignals(s: Signals): string {
  switch (s.strategy) {
    case 'fixed': {
      const [g0, g1] = fixedGreens(s);
      const coord = s.coordination === 'east' || s.coordination === 'west' ? `${COORDINATION_LABEL[s.coordination]} at ${s.waveSpeed} km/h` : COORDINATION_LABEL[s.coordination].toLowerCase();
      return `Fixed ${s.cycle} s cycle · ${Math.round(g0)}/${Math.round(g1)} s green · ${coord}`;
    }
    case 'actuated':
      return `Actuated · green ${s.minGreen}–${s.maxGreen} s · gives up after a ${s.gap} s gap`;
    case 'pressure':
      return `Max pressure · green ${s.minGreen}–${s.maxGreen} s`;
    case 'manual':
      return 'You run the lights: click a junction to switch';
  }
}

export function describeJunction(j: Junction): string {
  const s = j.signal;
  const street = s.phase === 0 ? 'Main street (east–west)' : 'Side street (north–south)';
  const stage = s.stage === 'green' ? 'green' : s.stage === 'yellow' ? 'yellow' : 'all red';
  return `${street}: ${stage}, ${Math.floor(s.elapsed)} s`;
}

export function fmtDuration(hours: number): string {
  if (hours < 1 / 60) return `${Math.round(hours * 3600)} s`;
  if (hours < 2) return `${Math.round(hours * 60)} min`;
  return `${hours.toFixed(1)} h`;
}
