/** Plane geometry in metres. +x is east, +y is south (screen convention). */

export interface Vec {
  x: number;
  y: number;
}

export const vec = (x: number, y: number): Vec => ({ x, y });
export const add = (a: Vec, b: Vec): Vec => vec(a.x + b.x, a.y + b.y);
export const sub = (a: Vec, b: Vec): Vec => vec(a.x - b.x, a.y - b.y);
export const scale = (a: Vec, k: number): Vec => vec(a.x * k, a.y * k);
export const dot = (a: Vec, b: Vec): number => a.x * b.x + a.y * b.y;
export const cross = (a: Vec, b: Vec): number => a.x * b.y - a.y * b.x;
export const len = (a: Vec): number => Math.hypot(a.x, a.y);

/**
 * The direction on a driver's right when heading along `d`.
 *
 * With +y pointing south, facing south (0,1) puts west (-1,0) on your right
 * and facing east (1,0) puts south (0,1) there. Right-hand traffic keeps to
 * this side, and every lane offset in the network derives from this one
 * function, so no arm can disagree with another about which side is which.
 */
export const rightOf = (d: Vec): Vec => vec(-d.y, d.x);

/** Where the line p + t·d meets q + u·e, or null if they are parallel. */
export function intersectLines(p: Vec, d: Vec, q: Vec, e: Vec): Vec | null {
  const den = cross(d, e);
  if (Math.abs(den) < 1e-9) return null;
  const t = cross(sub(q, p), e) / den;
  return add(p, scale(d, t));
}

/** A polyline with arc-length parameterisation. */
export class Path {
  readonly pts: Vec[];
  readonly cum: number[];
  readonly length: number;

  constructor(pts: Vec[]) {
    this.pts = pts;
    this.cum = [0];
    for (let i = 1; i < pts.length; i++) {
      this.cum.push(this.cum[i - 1] + len(sub(pts[i], pts[i - 1])));
    }
    this.length = this.cum[this.cum.length - 1];
  }

  static line(a: Vec, b: Vec): Path {
    return new Path([a, b]);
  }

  /** Quadratic Bézier from a to b with control point c, sampled. */
  static bezier(a: Vec, c: Vec, b: Vec, n = 14): Path {
    const pts: Vec[] = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const u = 1 - t;
      pts.push(
        vec(
          u * u * a.x + 2 * u * t * c.x + t * t * b.x,
          u * u * a.y + 2 * u * t * c.y + t * t * b.y,
        ),
      );
    }
    return new Path(pts);
  }

  private seg(s: number): number {
    // Binary search for the segment containing arc length s.
    let lo = 0;
    let hi = this.cum.length - 2;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (this.cum[mid] <= s) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  }

  pointAt(s: number): Vec {
    const c = Math.max(0, Math.min(this.length, s));
    const i = this.seg(c);
    const a = this.pts[i];
    const b = this.pts[i + 1];
    const l = this.cum[i + 1] - this.cum[i];
    const t = l > 0 ? (c - this.cum[i]) / l : 0;
    return vec(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t);
  }

  headingAt(s: number): Vec {
    const c = Math.max(0, Math.min(this.length, s));
    const i = this.seg(c);
    const d = sub(this.pts[i + 1], this.pts[i]);
    const l = len(d);
    return l > 0 ? scale(d, 1 / l) : vec(1, 0);
  }
}
