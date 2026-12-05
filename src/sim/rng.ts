/**
 * Seeded randomness, split into independent streams.
 *
 * Every source of chance gets its own stream, keyed by what it is for: an
 * entry's arrival times, one vehicle's traits and route, a junction's random
 * offset. That is what makes a comparison fair. Two worlds that differ only
 * in their signals see exactly the same cars arrive at exactly the same
 * moments wanting exactly the same routes, because nothing the signals do
 * can consume a random number from a stream the traffic depends on.
 */

export type Rng = () => number;

/** FNV-1a over the parts, so any tuple of labels maps to a stable seed. */
export function hashSeed(...parts: (string | number)[]): number {
  let h = 2166136261 >>> 0;
  for (const part of parts) {
    const s = String(part);
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    // Separator, so ('ab', 'c') and ('a', 'bc') hash differently.
    h ^= 0x1f;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

/** Mulberry32: small, fast, and good enough for traffic. */
export function mulberry32(seed: number): Rng {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function stream(...parts: (string | number)[]): Rng {
  return mulberry32(hashSeed(...parts));
}

/** Exponential inter-arrival time for a Poisson process of `rate` per s. */
export function expSample(rng: Rng, rate: number): number {
  return -Math.log(1 - rng()) / rate;
}

export function between(rng: Rng, lo: number, hi: number): number {
  return lo + (hi - lo) * rng();
}
