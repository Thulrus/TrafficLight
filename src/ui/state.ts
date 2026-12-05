/**
 * The app's settings, and how they round-trip through the URL.
 *
 * Everything that determines a run lives in the link, so "look at this" is
 * a URL: a teacher can prepare a setup and hand it to a class, and anyone
 * who opens it sees exactly the same traffic.
 */

import { DEFAULT_SCENE, DEFAULT_SIGNALS, Scene, Signals } from '../sim/config';
import { scenarioByKey } from '../scenarios';

export interface AppState {
  scenario: string;
  scene: Scene;
  a: Signals;
  b: Signals;
  compare: boolean;
}

export function fromScenario(key: string): AppState {
  const sc = scenarioByKey(key);
  return {
    scenario: sc.key,
    scene: { ...DEFAULT_SCENE, ...sc.scene },
    a: { ...DEFAULT_SIGNALS, ...sc.a },
    b: { ...DEFAULT_SIGNALS, ...(sc.b ?? { strategy: 'actuated' }) },
    compare: !!sc.b,
  };
}

function b64encode(s: string): string {
  return btoa(unescape(encodeURIComponent(s))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64decode(s: string): string {
  const pad = s.replace(/-/g, '+').replace(/_/g, '/');
  return decodeURIComponent(escape(atob(pad + '==='.slice((pad.length + 3) % 4))));
}

export function encodeState(st: AppState): string {
  const base = fromScenario(st.scenario);
  // Only what differs from the scenario, so links stay short.
  const diff = (a: object, b: object) =>
    Object.fromEntries(Object.entries(a).filter(([k, v]) => (b as Record<string, unknown>)[k] !== v));
  const payload = {
    k: st.scenario,
    s: diff(st.scene, base.scene),
    a: diff(st.a, base.a),
    b: diff(st.b, base.b),
    c: st.compare === base.compare ? undefined : st.compare,
  };
  return b64encode(JSON.stringify(payload));
}

export function decodeState(hash: string): AppState | null {
  try {
    const raw = hash.replace(/^#/, '');
    if (!raw) return null;
    const p = JSON.parse(b64decode(raw));
    const base = fromScenario(String(p.k ?? ''));
    const pick = <T extends object>(def: T, over: unknown): T => {
      const out = { ...def } as Record<string, unknown>;
      if (over && typeof over === 'object') {
        for (const [k, v] of Object.entries(over)) {
          if (k in out && typeof v === typeof out[k]) out[k] = v;
        }
      }
      return out as T;
    };
    return {
      scenario: base.scenario,
      scene: pick(base.scene, p.s),
      a: pick(base.a, p.a),
      b: pick(base.b, p.b),
      compare: typeof p.c === 'boolean' ? p.c : base.compare,
    };
  } catch {
    return null;
  }
}
