/** Draws one world onto a canvas, with pan, zoom and junction picking. */

import type { World } from '../sim/world';
import { ARM_DIR, Junction, LANE_W, Link, Road, Turn } from '../sim/network';
import { add, rightOf, scale, sub, Vec, vec } from '../sim/geometry';
import { lightFor } from '../sim/signals';
import { CAR_WIDTH, Vehicle } from '../sim/vehicle';
import { C, LIGHT_COLOR, speedColor } from './colors';

/** Shared between the two maps in compare mode, so they pan together. */
export class Camera {
  cx = 0;
  cy = 0;
  /** Pixels per metre. */
  zoom = 1;
  fitted = false;
  /** Set once the user pans or zooms, so resizing stops re-fitting. */
  userMoved = false;
  private listeners: (() => void)[] = [];

  onChange(f: () => void): void {
    this.listeners.push(f);
  }

  changed(): void {
    for (const f of this.listeners) f();
  }

  fit(b: { minX: number; minY: number; maxX: number; maxY: number }, w: number, h: number): void {
    this.cx = (b.minX + b.maxX) / 2;
    this.cy = (b.minY + b.maxY) / 2;
    this.zoom = Math.min(w / (b.maxX - b.minX), h / (b.maxY - b.minY)) * 0.96;
    this.fitted = true;
    this.userMoved = false;
    this.changed();
  }
}

export class MapView {
  readonly el: HTMLDivElement;
  readonly canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  world: World | null = null;
  hover: Junction | null = null;
  selected: Junction | null = null;
  onJunctionClick: ((j: Junction) => void) | null = null;
  /** Hint drawn on hover when clicking a junction does something. */
  clickHint = '';
  private w = 0;
  private h = 0;
  private dpr = 1;

  constructor(
    readonly cam: Camera,
    label: HTMLElement,
  ) {
    this.canvas = document.createElement('canvas');
    this.el = document.createElement('div');
    this.el.className = 'map';
    this.el.append(this.canvas, label);
    this.ctx = this.canvas.getContext('2d')!;
    this.bindInput();
    new ResizeObserver(() => this.resize()).observe(this.el);
  }

  resize(): void {
    const r = this.el.getBoundingClientRect();
    this.dpr = window.devicePixelRatio || 1;
    this.w = Math.max(1, r.width);
    this.h = Math.max(1, r.height);
    this.canvas.width = Math.round(this.w * this.dpr);
    this.canvas.height = Math.round(this.h * this.dpr);
    this.canvas.style.width = `${this.w}px`;
    this.canvas.style.height = `${this.h}px`;
    if (this.world && (!this.cam.fitted || !this.cam.userMoved)) this.fit();
  }

  /** Frame the whole network, measuring the element as it is now laid out. */
  fit(): void {
    const r = this.el.getBoundingClientRect();
    if (this.world && r.width > 1) this.cam.fit(this.world.net.bounds, r.width, r.height);
  }

  private toWorld(px: number, py: number): Vec {
    return vec((px - this.w / 2) / this.cam.zoom + this.cam.cx, (py - this.h / 2) / this.cam.zoom + this.cam.cy);
  }

  private junctionAt(px: number, py: number): Junction | null {
    if (!this.world) return null;
    const p = this.toWorld(px, py);
    const pad = Math.max(4, 10 / this.cam.zoom);
    for (const j of this.world.net.junctions) {
      if (Math.abs(p.x - j.center.x) < j.stop[0] + pad && Math.abs(p.y - j.center.y) < j.stop[1] + pad) return j;
    }
    return null;
  }

  private bindInput(): void {
    const c = this.canvas;
    let drag: { x: number; y: number; moved: boolean } | null = null;
    const pointers = new Map<number, { x: number; y: number }>();
    let pinch: { d: number; zoom: number } | null = null;

    c.addEventListener('pointerdown', (e) => {
      c.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), zoom: this.cam.zoom };
      } else {
        drag = { x: e.offsetX, y: e.offsetY, moved: false };
      }
    });
    c.addEventListener('pointermove', (e) => {
      if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
      if (pinch && pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        this.cam.zoom = Math.max(0.2, Math.min(40, (pinch.zoom * d) / pinch.d));
        this.cam.userMoved = true;
        this.cam.changed();
        return;
      }
      if (drag) {
        const dx = e.offsetX - drag.x;
        const dy = e.offsetY - drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        if (drag.moved) {
          this.cam.cx -= dx / this.cam.zoom;
          this.cam.cy -= dy / this.cam.zoom;
          drag.x = e.offsetX;
          drag.y = e.offsetY;
          this.cam.userMoved = true;
          this.cam.changed();
        }
      } else {
        this.hover = this.junctionAt(e.offsetX, e.offsetY);
        c.style.cursor = this.hover ? 'pointer' : 'grab';
      }
    });
    const end = (e: PointerEvent) => {
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      if (drag && !drag.moved && e.type === 'pointerup') {
        const j = this.junctionAt(e.offsetX, e.offsetY);
        if (j && this.onJunctionClick) this.onJunctionClick(j);
      }
      drag = null;
    };
    c.addEventListener('pointerup', end);
    c.addEventListener('pointercancel', end);
    c.addEventListener('pointerleave', () => {
      this.hover = null;
    });
    c.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const before = this.toWorld(e.offsetX, e.offsetY);
        const k = Math.exp(-e.deltaY * 0.0015);
        this.cam.zoom = Math.max(0.2, Math.min(40, this.cam.zoom * k));
        const after = this.toWorld(e.offsetX, e.offsetY);
        this.cam.cx += before.x - after.x;
        this.cam.cy += before.y - after.y;
        this.cam.userMoved = true;
        this.cam.changed();
      },
      { passive: false },
    );
    c.addEventListener('dblclick', () => this.fit());
  }

  draw(): void {
    const ctx = this.ctx;
    const world = this.world;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!world) return;
    const z = this.cam.zoom;
    ctx.setTransform(this.dpr * z, 0, 0, this.dpr * z, this.dpr * (this.w / 2 - this.cam.cx * z), this.dpr * (this.h / 2 - this.cam.cy * z));
    const px = 1 / z; // one screen pixel, in metres

    const net = world.net;

    // Carriageway.
    ctx.lineCap = 'butt';
    ctx.strokeStyle = C.asphaltEdge;
    for (const r of net.pavement) {
      ctx.lineWidth = 2 * r.half + 1 + 2 * px;
      line(ctx, r.a, r.b);
    }
    ctx.strokeStyle = C.asphalt;
    for (const r of net.pavement) {
      ctx.lineWidth = 2 * r.half + 1;
      line(ctx, r.a, r.b);
    }
    ctx.fillStyle = C.asphalt;
    for (const j of net.junctions) {
      roundRect(ctx, j.center.x - j.stop[0], j.center.y - j.stop[1], 2 * j.stop[0], 2 * j.stop[1], 5);
      ctx.fill();
    }

    // Markings, only when large enough to read.
    if (z > 1.2) {
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = C.centreLine;
      ctx.lineWidth = 0.18;
      for (const r of net.pavement) line(ctx, r.a, r.b);
      ctx.setLineDash([]);
      for (const road of net.roads) drawRoadMarkings(ctx, road, z);
    }

    // Stop lines across each approach, coloured by the light they obey,
    // and signal heads.
    for (const j of net.junctions) {
      for (let arm = 0; arm < 4; arm++) {
        const road = j.inRoads[arm];
        if (!road) continue;
        const color = LIGHT_COLOR[lightFor(road.lanes[0].moves[0])];
        const u = ARM_DIR[arm];
        const side = rightOf(scale(u, -1));
        const base = add(j.center, scale(u, j.stop[arm]));
        const outer = Math.max(...road.all.map((l) => l.offset)) + LANE_W / 2;
        ctx.strokeStyle = color;
        ctx.lineWidth = Math.max(0.6, 2.5 * px);
        line(ctx, add(base, scale(side, 0.2)), add(base, scale(side, outer)));
        const head = add(add(j.center, scale(u, j.stop[arm] + 1.6)), scale(side, outer + 1.6));
        ctx.fillStyle = '#0b0f14';
        circle(ctx, head, Math.max(1.4, 4 * px));
        ctx.fill();
        ctx.fillStyle = color;
        circle(ctx, head, Math.max(1, 3 * px));
        ctx.fill();
        // Which turns each lane allows, once there is room to read them.
        if (z > 2.5 && road.all.length > 1) {
          ctx.strokeStyle = C.laneEdge;
          ctx.lineWidth = 0.25;
          for (const l of road.all) laneArrows(ctx, l);
        }
      }
    }

    // Vehicles.
    const limit = world.scene.speedLimit / 3.6;
    for (const v of world.vehicles) {
      const p = pose(v);
      ctx.save();
      ctx.translate(p.c.x, p.c.y);
      ctx.rotate(p.angle);
      ctx.fillStyle = speedColor(v.v / limit);
      const L = v.length;
      const W = CAR_WIDTH;
      const minPx = 3 * px;
      roundRect(ctx, -Math.max(L, minPx * 1.6) / 2, p.lat - Math.max(W, minPx) / 2, Math.max(L, minPx * 1.6), Math.max(W, minPx), 0.6);
      ctx.fill();
      ctx.restore();
    }

    // Junction highlight and labels.
    for (const j of net.junctions) {
      if (j === this.hover || j === this.selected) {
        ctx.strokeStyle = j === this.selected ? C.text : 'rgba(255,255,255,0.6)';
        ctx.lineWidth = 2 * px;
        roundRect(ctx, j.center.x - j.stop[0] - 3, j.center.y - j.stop[1] - 3, 2 * j.stop[0] + 6, 2 * j.stop[1] + 6, 6);
        ctx.stroke();
      }
    }

    // Screen-space overlays: labels and entry queues.
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    const toScreen = (p: Vec) => vec((p.x - this.cam.cx) * z + this.w / 2, (p.y - this.cam.cy) * z + this.h / 2);
    ctx.font = '600 11px system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    if (z * 9 > 6) {
      ctx.fillStyle = C.muted;
      for (const j of net.junctions) {
        const s = toScreen(vec(j.center.x - j.stop[0] - 2, j.center.y - j.stop[1] - 2));
        ctx.textAlign = 'right';
        ctx.fillText(j.name, s.x, s.y);
      }
    }
    ctx.textAlign = 'center';
    for (const e of net.entries) {
      if (!e.queue.length) continue;
      // Near the visible end of the entry road, not its far end off-screen.
      const s = toScreen(e.road.lanes[0].path.pointAt(Math.max(0, e.road.length - 95)));
      const text = `+${e.queue.length}`;
      const tw = ctx.measureText(text).width + 10;
      ctx.fillStyle = 'rgba(239,68,68,0.9)';
      roundRect(ctx, s.x - tw / 2, s.y - 9, tw, 18, 9);
      ctx.fill();
      ctx.fillStyle = '#fff';
      ctx.fillText(text, s.x, s.y + 0.5);
    }
    if (this.hover && this.clickHint) {
      const s = toScreen(vec(this.hover.center.x, this.hover.center.y + this.hover.stop[1] + 4));
      ctx.font = '500 12px system-ui, sans-serif';
      const tw = ctx.measureText(this.clickHint).width + 14;
      ctx.fillStyle = 'rgba(15,23,32,0.92)';
      roundRect(ctx, s.x - tw / 2, s.y + 4, tw, 22, 6);
      ctx.fill();
      ctx.fillStyle = C.text;
      ctx.fillText(this.clickHint, s.x, s.y + 15.5);
    }
  }
}

/**
 * One direction's lane markings: dashed lines between lanes, a solid edge,
 * and, where the street has turn bays, the painted median that becomes the
 * bay for the last stretch before the stop line.
 */
function drawRoadMarkings(ctx: CanvasRenderingContext2D, road: Road, z: number): void {
  const l0 = road.lanes[0];
  const a = l0.path.pointAt(0);
  const b = l0.path.pointAt(l0.length);
  const d = norm(sub(b, a));
  const n = rightOf(d);
  // Back to the centre line, then out by any offset.
  const at = (s: number, off: number) => add(add(a, scale(d, s)), scale(n, off - l0.offset));
  const L = road.length;
  const inner = Math.min(...road.lanes.map((l) => l.offset)) - LANE_W / 2;
  ctx.strokeStyle = C.laneEdge;
  ctx.lineWidth = 0.12;
  line(ctx, at(0, inner + road.lanes.length * LANE_W), at(L, inner + road.lanes.length * LANE_W));
  ctx.setLineDash([3, 4]);
  for (let i = 1; i < road.lanes.length; i++) line(ctx, at(0, inner + i * LANE_W), at(L, inner + i * LANE_W));
  ctx.setLineDash([]);
  if (inner > 0) {
    // Median zone: hatched where there is no bay, a lane where there is.
    const opens = road.bay ? road.bay.opensAt : L;
    line(ctx, at(0, inner), at(L, inner));
    ctx.save();
    ctx.beginPath();
    const q = [at(0, 0), at(opens, 0), at(opens, inner), at(0, inner)];
    ctx.moveTo(q[0].x, q[0].y);
    for (const p of q.slice(1)) ctx.lineTo(p.x, p.y);
    ctx.closePath();
    ctx.clip();
    ctx.strokeStyle = 'rgba(201,162,39,0.35)';
    ctx.lineWidth = 0.15;
    for (let s = -inner; s < opens; s += z > 3 ? 2 : 4) line(ctx, at(s, 0), at(s + inner, inner));
    ctx.restore();
  }
}

/** Small arrows painted near the stop line, one per permitted turn. */
function laneArrows(ctx: CanvasRenderingContext2D, l: Link): void {
  const tip = l.path.pointAt(l.length - 3);
  const d = l.path.headingAt(l.length - 3);
  const left = scale(rightOf(d), -1);
  const base = add(tip, scale(d, -3.2));
  const mid = add(tip, scale(d, -1.4));
  line(ctx, base, mid);
  const head = (p: Vec, dir: Vec) => {
    const s = rightOf(dir);
    line(ctx, p, add(add(p, scale(dir, -0.6)), scale(s, 0.45)));
    line(ctx, p, add(add(p, scale(dir, -0.6)), scale(s, -0.45)));
  };
  for (const t of l.turns as Turn[]) {
    if (t === 'through') {
      line(ctx, mid, tip);
      head(tip, d);
    } else {
      const side = t === 'left' ? left : scale(left, -1);
      const end = add(mid, scale(side, 1.1));
      line(ctx, mid, end);
      head(end, side);
    }
  }
}

/** Centre and heading of a car, from where its front and back really are. */
function pose(v: Vehicle): { c: Vec; angle: number; lat: number } {
  const e = v.edge;
  const front = e.path.pointAt(v.s);
  let back: Vec;
  const bs = v.s - v.length;
  if (bs >= 0 || v.idx === 0) back = e.path.pointAt(bs);
  else {
    const prev = v.route[v.idx - 1];
    back = prev.path.pointAt(prev.length + bs);
  }
  return { c: vec((front.x + back.x) / 2, (front.y + back.y) / 2), angle: Math.atan2(front.y - back.y, front.x - back.x), lat: v.lat };
}

function norm(d: Vec): Vec {
  const l = Math.hypot(d.x, d.y) || 1;
  return vec(d.x / l, d.y / l);
}

function line(ctx: CanvasRenderingContext2D, a: Vec, b: Vec): void {
  ctx.beginPath();
  ctx.moveTo(a.x, a.y);
  ctx.lineTo(b.x, b.y);
  ctx.stroke();
}

function circle(ctx: CanvasRenderingContext2D, c: Vec, r: number): void {
  ctx.beginPath();
  ctx.arc(c.x, c.y, r, 0, Math.PI * 2);
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}
