/**
 * Every scenario, run long enough to mean something.
 *
 * The old version's smoke check stepped each scenario for two simulated
 * seconds, which is less than any trip takes, so it passed while the app
 * crashed the first time a car finished. These run each signal plan for six
 * minutes: long enough for many complete trips and several signal cycles.
 */

import { describe, expect, it } from 'vitest';
import { DEFAULT_SCENE, DEFAULT_SIGNALS } from '../src/sim/config';
import { World } from '../src/sim/world';
import { SCENARIOS } from '../src/scenarios';
import { decodeState, encodeState, fromScenario } from '../src/ui/state';

describe('scenarios', () => {
  for (const sc of SCENARIOS) {
    const plans = sc.b ? [sc.a, sc.b] : [sc.a];
    for (const [i, plan] of plans.entries()) {
      it(`${sc.key} (${i ? 'B' : 'A'}: ${plan.strategy}) runs and completes trips`, () => {
        const w = new World({ ...DEFAULT_SCENE, ...sc.scene }, { ...DEFAULT_SIGNALS, ...plan });
        for (let s = 0; s < 360; s += 20) {
          // A player who switches every 20 s, so manual mode gets exercised.
          if (plan.strategy === 'manual') for (const j of w.net.junctions) w.toggle(j);
          w.advance(20);
        }
        expect(w.metrics.trips.length).toBeGreaterThan(20);
        expect(w.hardBrakes).toBe(0);
        expect(w.headline().delay).toBeGreaterThanOrEqual(0);
      });
    }
  }

  it('every scenario explanation has been filled in from measurements', () => {
    for (const sc of SCENARIOS) expect(sc.explain).not.toMatch(/MEASURED/);
  });
});

describe('shareable links', () => {
  it('a link reproduces the state it was made from', () => {
    const st = fromScenario('green-wave');
    st.scene = { ...st.scene, spacing: 260, seed: 7 };
    st.b = { ...st.b, waveSpeed: 44 };
    const back = decodeState(`#${encodeState(st)}`);
    expect(back).toEqual(st);
  });

  it('a damaged link is ignored rather than trusted', () => {
    expect(decodeState('#not-a-real-state')).toBeNull();
    const st = fromScenario('sandbox');
    const tampered = decodeState(`#${btoa(JSON.stringify({ k: 'sandbox', s: { cols: 'lots', rows: 2 } }))}`);
    expect(tampered?.scene.cols).toBe(st.scene.cols);
  });
});
