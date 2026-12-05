/**
 * Charts.
 *
 * Rules kept throughout: one y-axis per chart (never two), runs always in
 * their fixed A/B colours, a legend whenever there is more than one series,
 * and every axis labelled with its unit.
 */

import type { World } from '../sim/world';
import { TRACE_KEEP } from '../sim/metrics';
import { C, LIGHT_COLOR, speedColor } from './colors';

function setup(canvas: HTMLCanvasElement): { ctx: CanvasRenderingContext2D; w: number; h: number } {
  const dpr = window.devicePixelRatio || 1;
  const r = canvas.getBoundingClientRect();
  const w = Math.max(1, r.width);
  const h = Math.max(1, r.height);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d')!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

export interface Series {
  label: string;
  color: string;
  points: { t: number; y: number }[];
}

/** A time series chart over the whole run, minutes on x. */
export function drawLines(canvas: HTMLCanvasElement, series: Series[], unit: string): void {
  const { ctx, w, h } = setup(canvas);
  const R = 22;
  const T = 10;
  const B = 22;
  const all = series.flatMap((s) => s.points);
  const tMax = Math.max(60, ...all.map((p) => p.t));
  const yMax = niceMax(Math.max(1, ...all.filter((p) => Number.isFinite(p.y)).map((p) => p.y)) * 1.05);
  ctx.font = '11px system-ui, sans-serif';
  const L = 26 + ctx.measureText(yMax < 8 ? yMax.toFixed(1) : String(Math.round(yMax))).width;
  const X = (t: number) => L + (t / tMax) * (w - L - R);
  const Y = (y: number) => h - B - (y / yMax) * (h - T - B);

  ctx.font = '11px system-ui, sans-serif';
  ctx.fillStyle = C.muted;
  ctx.strokeStyle = C.grid;
  ctx.lineWidth = 1;
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (let i = 0; i <= 4; i++) {
    const y = (yMax * i) / 4;
    ctx.beginPath();
    ctx.moveTo(L, Y(y));
    ctx.lineTo(w - R, Y(y));
    ctx.stroke();
    ctx.fillText(yMax < 8 ? y.toFixed(1) : `${Math.round(y)}`, L - 6, Y(y));
  }
  ctx.save();
  ctx.translate(8, (T + h - B) / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.textAlign = 'center';
  ctx.fillText(unit, 0, 0);
  ctx.restore();
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  // Whole minutes, stepping by a round number: integers never accumulate
  // the floating-point error that fractional steps do.
  const step = Math.max(1, niceMax(tMax / 60 / 5));
  for (let i = 0; i * step * 60 <= tMax; i++) {
    const m = i * step;
    ctx.fillText(`${m} min`, X(m * 60), h - B + 6);
  }

  for (const s of series) {
    if (s.points.length < 2) continue;
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    ctx.beginPath();
    // Gaps (no finished trips) break the line rather than diving to zero.
    let pen = false;
    for (const p of s.points) {
      if (!Number.isFinite(p.y)) {
        pen = false;
        continue;
      }
      if (pen) ctx.lineTo(X(p.t), Y(p.y));
      else ctx.moveTo(X(p.t), Y(p.y));
      pen = true;
    }
    ctx.stroke();
  }
}

/**
 * Space-time diagram of the main street.
 *
 * Time runs left to right; position runs west (bottom) to east (top). Each
 * dot is a car, coloured by speed, so eastbound traffic climbs and
 * westbound traffic falls. The horizontal bars at each junction show its
 * main-street light over time. A green wave is a diagonal band of cars
 * crossing every bar on green; a stop is a horizontal red smear.
 */
export function drawSpaceTime(canvas: HTMLCanvasElement, world: World, show: 'both' | 'east' | 'west'): void {
  const { ctx, w, h } = setup(canvas);
  const L = 34;
  const R = 8;
  const T = 8;
  const B = 20;
  const c = world.net.corridor;
  const t1 = Math.max(TRACE_KEEP, world.t);
  const t0 = t1 - TRACE_KEEP;
  const X = (t: number) => L + ((t - t0) / TRACE_KEEP) * (w - L - R);
  const Y = (p: number) => h - B - (p / c.total) * (h - T - B);
  const limit = world.scene.speedLimit / 3.6;

  ctx.fillStyle = 'rgba(255,255,255,0.02)';
  ctx.fillRect(L, T, w - L - R, h - T - B);

  // Lights.
  ctx.lineWidth = 3;
  c.junctions.forEach((cj, i) => {
    const hist = world.metrics.lights[i];
    const y = Y(cj.pos);
    for (let k = 0; k < hist.length; k++) {
      const a = Math.max(t0, hist[k].t);
      const b = k + 1 < hist.length ? hist[k + 1].t : world.t;
      if (b <= t0) continue;
      ctx.strokeStyle = LIGHT_COLOR[hist[k].light];
      ctx.globalAlpha = 0.85;
      ctx.beginPath();
      ctx.moveTo(X(a), y);
      ctx.lineTo(X(b), y);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    ctx.fillStyle = C.muted;
    ctx.font = '10px system-ui, sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.fillText(cj.junction.name, L - 5, y);
  });

  // Cars.
  for (const p of world.metrics.trace) {
    if (p.t < t0) continue;
    if (show === 'east' && !p.east) continue;
    if (show === 'west' && p.east) continue;
    ctx.fillStyle = speedColor(p.v / limit);
    ctx.fillRect(X(p.t) - 0.75, Y(p.pos) - 0.75, 1.5, 1.5);
  }

  ctx.fillStyle = C.muted;
  ctx.font = '10px system-ui, sans-serif';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText('east ↑', 2, T);
  ctx.textBaseline = 'bottom';
  ctx.fillText('west', 2, h - B);
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  ctx.fillText(`last ${TRACE_KEEP / 60} minutes of the main street (row ${c.row + 1}) →`, (L + w - R) / 2, h - B + 5);
}
