/**
 * Colour, decided once.
 *
 * Vehicles are coloured by speed relative to the limit, on a ramp that runs
 * from red (stopped) through amber to pale blue (flowing). Green is kept for
 * traffic lights only, so "green" on screen always means a signal.
 * Comparison runs use two fixed slots, A and B, never cycled, so a colour
 * means the same run on every chart.
 */

export const C = {
  bg: '#0e141b',
  ground: '#121a22',
  asphalt: '#2a323d',
  asphaltEdge: '#3a4452',
  centreLine: '#c9a227',
  laneEdge: 'rgba(255,255,255,0.35)',
  text: '#e6edf3',
  muted: '#8b98a5',
  grid: 'rgba(255,255,255,0.07)',
  axis: 'rgba(255,255,255,0.25)',
  green: '#22c55e',
  yellow: '#f5b301',
  red: '#ef4444',
  a: '#7cb4ff',
  b: '#f29ad8',
};

export const LIGHT_COLOR: Record<string, string> = {
  green: C.green,
  yellow: C.yellow,
  clearance: C.red,
  red: C.red,
};

const RAMP: [number, [number, number, number]][] = [
  [0, [239, 68, 68]],
  [0.3, [245, 158, 11]],
  [0.75, [125, 211, 252]],
  [1, [186, 230, 253]],
];

/** Colour for a speed, as a fraction of the speed limit. */
export function speedColor(frac: number): string {
  const f = Math.max(0, Math.min(1, frac));
  for (let i = 1; i < RAMP.length; i++) {
    const [x1, c1] = RAMP[i];
    const [x0, c0] = RAMP[i - 1];
    if (f <= x1) {
      const t = (f - x0) / (x1 - x0);
      const c = c0.map((v, k) => Math.round(v + (c1[k] - v) * t));
      return `rgb(${c[0]},${c[1]},${c[2]})`;
    }
  }
  return 'rgb(186,230,253)';
}
