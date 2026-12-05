/**
 * The application: layout, the simulation loop, and wiring settings to
 * worlds.
 *
 * Streets and traffic are the experiment's fixed conditions, so changing
 * them restarts the run. Signals are the thing being tried, so they change
 * live. Watching a queue clear when you retime a light is most of the fun.
 * In compare mode both worlds always share one scene and step in lockstep,
 * which is what makes the comparison mean something.
 */

import { LIMITS, Scene, Signals, Strategy } from '../sim/config';
import { DT, World } from '../sim/world';
import type { Junction } from '../sim/network';
import { fixedLoad, webster } from '../sim/capacity';
import { SCENARIOS, scenarioByKey } from '../scenarios';
import { AppState, decodeState, encodeState, fromScenario } from './state';
import { clear, h } from './dom';
import { Camera, MapView } from './mapview';
import { drawLines, drawSpaceTime } from './charts';
import { meter, segmented, select, slider, toggle } from './controls';
import { C, speedColor } from './colors';
import { COORDINATION_LABEL, STRATEGY_HELP, STRATEGY_LABEL, STRATEGY_SHORT, describeJunction, describeSignals, fmtDuration } from './describe';

const SPEEDS = [1, 2, 5, 10, 20];
const REPO = 'https://github.com/Thulrus/TrafficLight';

type Side = 'a' | 'b';

export class App {
  private state: AppState;
  private worlds: { a: World; b: World | null };
  private readonly cam = new Camera();
  private readonly views: Record<Side, MapView>;
  private readonly labels: Record<Side, { name: HTMLElement; stat: HTMLElement; banner: HTMLElement; info: HTMLElement }>;
  private speed = 1;
  private paused = false;
  private stShow: 'both' | 'east' | 'west' = 'both';
  private lastFrame = 0;
  private lastPanel = 0;
  private effectiveSpeed = 1;
  private rebuildTimer = 0;
  private hashTimer = 0;
  private selected: { side: Side; j: Junction } | null = null;

  // Elements.
  private readonly layout: HTMLElement;
  private readonly scenarioSel: HTMLSelectElement;
  private readonly card: HTMLElement;
  private readonly controls: HTMLElement;
  private readonly results: HTMLElement;
  private readonly pauseBtn: HTMLButtonElement;
  private readonly speedBtns: HTMLButtonElement[];
  private readonly compareBtn: HTMLButtonElement;
  private readonly clock: HTMLElement;
  private readonly toastEl: HTMLElement;
  private readonly charts: {
    delay: HTMLCanvasElement;
    thru: HTMLCanvasElement;
    st: Record<Side, HTMLCanvasElement>;
    stWrap: Record<Side, HTMLElement>;
    stPanel: HTMLElement;
    legend: HTMLElement;
  };
  private meters: Record<Side, { main: ReturnType<typeof meter>; side: ReturnType<typeof meter> } | null> = { a: null, b: null };

  constructor(root: HTMLElement) {
    this.state = decodeState(location.hash) ?? fromScenario(SCENARIOS[0].key);

    // ── Header ────────────────────────────────────────────────────────
    this.scenarioSel = h(
      'select',
      { 'aria-label': 'Scenario', onchange: () => this.loadScenario(this.scenarioSel.value) },
      SCENARIOS.map((s) => h('option', { value: s.key }, s.title)),
    );
    this.pauseBtn = h('button', { class: 'icon-btn', title: 'Pause (Space)', onclick: () => this.togglePause() }, '❚❚');
    this.speedBtns = SPEEDS.map((s) =>
      h('button', { type: 'button', role: 'radio', title: `${s}× speed`, onclick: () => this.setSpeed(s) }, `${s}×`),
    );
    this.compareBtn = h('button', { class: 'btn', 'aria-pressed': 'false', title: 'Run a second signal plan against the same traffic', onclick: () => this.toggleCompare() }, 'Compare');
    this.clock = h('span', { class: 'clock', title: 'Simulated time' });
    const header = h(
      'header',
      { class: 'top' },
      h('div', { class: 'brand' }, h('span', { class: 'lamp' }, h('i'), h('i'), h('i')), h('span', {}, 'Traffic Light Lab')),
      h('label', { class: 'scenario-pick' }, h('span', {}, 'Scenario'), this.scenarioSel),
      h(
        'div',
        { class: 'transport' },
        this.pauseBtn,
        h('div', { class: 'segmented small', role: 'radiogroup', 'aria-label': 'Speed' }, this.speedBtns),
        h('button', { class: 'icon-btn', title: 'Restart this run', onclick: () => this.rebuild() }, '↺'),
        this.clock,
      ),
      h('div', { class: 'spacer' }),
      this.compareBtn,
      h('button', { class: 'btn', title: 'Copy a link to exactly this setup', onclick: () => this.share() }, 'Share'),
      h('button', { class: 'icon-btn', title: 'About', onclick: () => this.showHelp() }, '?'),
    );

    // ── Maps ──────────────────────────────────────────────────────────
    const mkLabel = (side: Side) => {
      const name = h('div', { class: 'map-name' });
      const stat = h('div', { class: 'map-stat' });
      const banner = h('div', { class: 'map-banner', hidden: true });
      const info = h('div', { class: 'map-info', hidden: true });
      const el = h('div', { class: `map-overlay side-${side}` }, h('div', { class: 'map-head' }, h('span', { class: `tag tag-${side}` }, side.toUpperCase()), name, stat), banner, info);
      return { el, name, stat, banner, info };
    };
    const la = mkLabel('a');
    const lb = mkLabel('b');
    this.labels = { a: la, b: lb };
    this.views = { a: new MapView(this.cam, la.el), b: new MapView(this.cam, lb.el) };
    for (const side of ['a', 'b'] as Side[]) this.views[side].onJunctionClick = (j) => this.junctionClicked(side, j);
    const fitBtn = h('button', { class: 'icon-btn map-fit', title: 'Fit to view (F)', onclick: () => this.views.a.fit() }, '⤢');
    const stage = h(
      'section',
      { class: 'stage', 'aria-label': 'Simulation' },
      h('div', { class: 'maps' }, this.views.a.el, this.views.b.el),
      fitBtn,
      h(
        'div',
        { class: 'legend' },
        h('span', { class: 'ramp' }, h('span', {}, 'Cars:'), h('i', { style: `background:linear-gradient(90deg, ${speedColor(0)}, ${speedColor(0.3)}, ${speedColor(0.75)}, ${speedColor(1)})` }), h('span', {}, 'stopped → flowing')),
        h('span', {}, h('b', { class: 'dot', style: `background:${C.red}` }), h('span', {}, 'Stop lines show the light')),
        h('span', { class: 'muted' }, 'Drag to pan · scroll to zoom · double-click to fit'),
      ),
    );

    // ── Side panels ───────────────────────────────────────────────────
    this.card = h('section', { class: 'card scenario-card' });
    this.controls = h('div', { class: 'controls' });
    this.results = h('div', {});
    const delay = h('canvas', { class: 'chart', 'aria-label': 'Average delay over time' });
    const thru = h('canvas', { class: 'chart', 'aria-label': 'Trips completed per hour over time' });
    const stA = h('canvas', { class: 'chart tall', 'aria-label': 'Space-time diagram, run A' });
    const stB = h('canvas', { class: 'chart tall', 'aria-label': 'Space-time diagram, run B' });
    const stWrapA = h('div', { class: 'st-wrap' }, h('div', { class: 'st-tag' }, h('span', { class: 'tag tag-a' }, 'A')), stA);
    const stWrapB = h('div', { class: 'st-wrap' }, h('div', { class: 'st-tag' }, h('span', { class: 'tag tag-b' }, 'B')), stB);
    const legend = h('div', { class: 'chart-legend' });
    const stShow = segmented({
      options: [
        { value: 'both', label: 'Both ways' },
        { value: 'east', label: 'Eastbound' },
        { value: 'west', label: 'Westbound' },
      ],
      value: this.stShow,
      onChange: (v) => {
        this.stShow = v;
        this.drawCharts();
      },
    });
    const stPanel = h(
      'section',
      { class: 'panel' },
      h('h3', {}, 'Main street: space and time'),
      h('p', { class: 'hint' }, 'Each dot is a car. Time runs left to right; eastbound cars climb, westbound cars fall. Coloured bars are each junction’s light. Riding a green wave looks like a clean diagonal band.'),
      stShow.el,
      stWrapA,
      stWrapB,
    );
    this.charts = { delay, thru, st: { a: stA, b: stB }, stWrap: { a: stWrapA, b: stWrapB }, stPanel, legend };

    const left = h('aside', { class: 'side left' }, this.card, this.controls);
    const right = h(
      'aside',
      { class: 'side right' },
      h('section', { class: 'panel' }, h('h3', {}, 'Results'), this.results),
      h(
        'section',
        { class: 'panel' },
        h('h3', {}, 'Average delay per trip'),
        h('p', { class: 'hint' }, 'Extra time compared with an empty road, for trips finished in the last 2 minutes.'),
        legend,
        delay,
      ),
      h('section', { class: 'panel' }, h('h3', {}, 'Trips completed per hour'), h('p', { class: 'hint' }, 'Over the last 2 minutes.'), thru),
      stPanel,
    );
    this.layout = h('main', { class: 'layout' }, left, stage, right);
    this.toastEl = h('div', { class: 'toast', role: 'status', 'aria-live': 'polite' });
    clear(root);
    root.append(header, this.layout, this.toastEl);

    window.addEventListener('keydown', (e) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA')) return;
      if (e.code === 'Space') {
        e.preventDefault();
        this.togglePause();
      } else if (e.key === 'f' || e.key === 'F') this.views.a.fit();
    });
    window.addEventListener('hashchange', () => {
      const st = decodeState(location.hash);
      if (st && encodeState(st) !== encodeState(this.state)) {
        this.state = st;
        this.rebuild();
      }
    });

    this.worlds = { a: new World(this.state.scene, this.state.a), b: null };
    this.setSpeed(1);
    this.rebuild();
    requestAnimationFrame((t) => this.frame(t));
  }

  // ── State changes ───────────────────────────────────────────────────

  private loadScenario(key: string): void {
    this.state = fromScenario(key);
    this.rebuild();
  }

  /** Start fresh worlds from the current state. */
  private rebuild(): void {
    window.clearTimeout(this.rebuildTimer);
    const st = this.state;
    this.worlds = {
      a: new World(st.scene, st.a),
      b: st.compare ? new World(st.scene, st.b) : null,
    };
    this.selected = null;
    this.views.a.world = this.worlds.a;
    this.views.b.world = this.worlds.b;
    this.views.a.selected = this.views.b.selected = null;
    this.layout.classList.toggle('compare', st.compare);
    // A long, thin network compares best one above the other.
    const bb = this.worlds.a.net.bounds;
    this.layout.classList.toggle('stacked', (bb.maxX - bb.minX) / (bb.maxY - bb.minY) > 1.6);
    this.compareBtn.setAttribute('aria-pressed', String(st.compare));
    this.scenarioSel.value = st.scenario;
    this.cam.fitted = false;
    requestAnimationFrame(() => this.views.a.fit());
    this.renderCard();
    this.renderControls();
    this.updateLabels();
    this.updatePanels();
    this.saveHash();
  }

  private setScene(patch: Partial<Scene>, now = false): void {
    this.state = { ...this.state, scene: { ...this.state.scene, ...patch } };
    window.clearTimeout(this.rebuildTimer);
    if (now) this.rebuild();
    else this.rebuildTimer = window.setTimeout(() => this.rebuild(), 250);
  }

  private setSignals(side: Side, patch: Partial<Signals>, rerender = false): void {
    const next = { ...this.state[side], ...patch };
    this.state = { ...this.state, [side]: next };
    this.worlds[side]?.applySignals(next);
    if (rerender) this.renderControls();
    this.updateMeters();
    this.updateLabels();
    this.saveHash();
  }

  private toggleCompare(): void {
    this.state = { ...this.state, compare: !this.state.compare };
    this.rebuild();
    if (this.state.compare) this.toast('Compare: both sides see exactly the same traffic. Only the lights differ.');
  }

  private togglePause(): void {
    this.paused = !this.paused;
    this.pauseBtn.textContent = this.paused ? '▶' : '❚❚';
    this.pauseBtn.title = this.paused ? 'Play (Space)' : 'Pause (Space)';
  }

  private setSpeed(s: number): void {
    this.speed = s;
    SPEEDS.forEach((v, i) => this.speedBtns[i].setAttribute('aria-checked', String(v === s)));
    if (this.paused) this.togglePause();
  }

  private junctionClicked(side: Side, j: Junction): void {
    const world = this.worlds[side];
    if (!world) return;
    if (world.signals.strategy === 'manual') {
      world.toggle(j);
      return;
    }
    const same = this.selected && this.selected.side === side && this.selected.j === j;
    this.selected = same ? null : { side, j };
    this.views.a.selected = this.selected?.side === 'a' ? j : null;
    this.views.b.selected = this.selected?.side === 'b' ? j : null;
    this.updateLabels();
  }

  private saveHash(): void {
    window.clearTimeout(this.hashTimer);
    this.hashTimer = window.setTimeout(() => {
      history.replaceState(null, '', `#${encodeState(this.state)}`);
    }, 300);
  }

  private async share(): Promise<void> {
    const url = `${location.origin}${location.pathname}#${encodeState(this.state)}`;
    history.replaceState(null, '', url);
    try {
      await navigator.clipboard.writeText(url);
      this.toast('Link copied. Anyone who opens it sees exactly this setup and the same traffic.');
    } catch {
      this.toast('Copy the address bar to share exactly this setup.');
    }
  }

  private toast(msg: string): void {
    this.toastEl.textContent = msg;
    this.toastEl.classList.add('show');
    window.setTimeout(() => this.toastEl.classList.remove('show'), 3500);
  }

  // ── Panels ──────────────────────────────────────────────────────────

  private renderCard(): void {
    const sc = scenarioByKey(this.state.scenario);
    clear(this.card);
    this.card.append(
      h('div', { class: 'eyebrow' }, sc.title),
      h('h2', {}, sc.question),
      h('p', {}, sc.setup),
      h('h4', {}, 'Try this'),
      h('ol', {}, sc.tryThis.map((t) => h('li', {}, t))),
      h('details', {}, h('summary', {}, 'What’s going on?'), h('p', {}, sc.explain)),
    );
    // The space-time diagram goes first when it carries the story.
    const right = this.charts.stPanel.parentElement;
    if (right) {
      if (sc.focus === 'spacetime') right.insertBefore(this.charts.stPanel, right.children[1]);
      else right.append(this.charts.stPanel);
    }
  }

  private renderControls(): void {
    const st = this.state;
    const sc = st.scene;
    clear(this.controls);
    const kmh = (v: number) => `${v} km/h`;
    const vph = (v: number) => `${v} cars/h`;
    const pct = (v: number) => `${Math.round(v * 100)}%`;

    const streets = h(
      'section',
      { class: 'panel' },
      h('h3', {}, 'Streets'),
      slider({ label: 'Junctions along Main Street', min: LIMITS.cols[0], max: LIMITS.cols[1], step: 1, value: sc.cols, format: String, onChange: (v) => this.setScene({ cols: v }) }).el,
      slider({ label: 'Rows of side streets', min: LIMITS.rows[0], max: LIMITS.rows[1], step: 1, value: sc.rows, format: String, onChange: (v) => this.setScene({ rows: v }) }).el,
      slider({
        label: 'Distance between junctions',
        min: LIMITS.spacing[0],
        max: LIMITS.spacing[1],
        step: 10,
        value: sc.spacing,
        format: (v) => `${v} m`,
        hint: 'A car is 4.5 m long and queues take about 6.5 m each.',
        onChange: (v) => this.setScene({ spacing: v }),
      }).el,
      slider({ label: 'Speed limit', min: LIMITS.speedLimit[0], max: LIMITS.speedLimit[1], step: 5, value: sc.speedLimit, format: kmh, onChange: (v) => this.setScene({ speedLimit: v }) }).el,
      slider({ label: 'Lanes on Main Street', min: LIMITS.lanes[0], max: LIMITS.lanes[1], step: 1, value: sc.mainLanes, format: (v) => `${v} each way`, onChange: (v) => this.setScene({ mainLanes: v }) }).el,
      slider({ label: 'Lanes on side streets', min: LIMITS.lanes[0], max: LIMITS.lanes[1], step: 1, value: sc.sideLanes, format: (v) => `${v} each way`, onChange: (v) => this.setScene({ sideLanes: v }) }).el,
      toggle({
        label: 'Left-turn lanes',
        value: sc.turnBays,
        hint: 'A short extra lane before each junction where left-turners wait for a gap, out of everyone else’s way.',
        onChange: (v) => this.setScene({ turnBays: v }, true),
      }).el,
    );

    const traffic = h(
      'section',
      { class: 'panel' },
      h('h3', {}, 'Traffic'),
      slider({ label: 'Main street traffic', min: LIMITS.volume[0], max: LIMITS.volume[1], step: 10, value: sc.mainVolume, format: vph, hint: 'Arriving at each end of every east–west street.', onChange: (v) => this.setScene({ mainVolume: v }) }).el,
      slider({ label: 'Side street traffic', min: LIMITS.volume[0], max: LIMITS.volume[1], step: 10, value: sc.sideVolume, format: vph, hint: 'Arriving at each end of every north–south street.', onChange: (v) => this.setScene({ sideVolume: v }) }).el,
      slider({
        label: 'Turning left',
        min: LIMITS.turn[0],
        max: LIMITS.turn[1],
        step: 0.01,
        value: sc.leftTurn,
        format: pct,
        hint: sc.turnBays ? 'At each junction. Left turns wait for a gap in oncoming traffic, in their own lane.' : 'At each junction. Left turns wait for a gap in oncoming traffic, and so does everyone behind them in that lane.',
        onChange: (v) => this.setScene({ leftTurn: v }),
      }).el,
      slider({ label: 'Turning right', min: LIMITS.turn[0], max: LIMITS.turn[1], step: 0.01, value: sc.rightTurn, format: pct, onChange: (v) => this.setScene({ rightTurn: v }) }).el,
      toggle({ label: 'Drivers block the box', value: sc.blockBox, hint: 'Enter a junction even with no room on the far side.', onChange: (v) => this.setScene({ blockBox: v }, true) }).el,
      h(
        'div',
        { class: 'row' },
        h('button', { class: 'btn small', title: 'Same settings, different random cars', onclick: () => this.setScene({ seed: sc.seed + 1 }, true) }, 'New random traffic'),
        h('span', { class: 'hint' }, `Seed ${sc.seed}`),
      ),
      h('p', { class: 'hint note' }, 'Changing streets or traffic restarts the run. Signals change live.'),
    );

    this.controls.append(this.signalPanel('a'));
    if (st.compare) this.controls.append(this.signalPanel('b'));
    this.controls.append(traffic, streets);
    this.updateMeters();
  }

  private signalPanel(side: Side): HTMLElement {
    const sig = this.state[side];
    const set = (p: Partial<Signals>, rerender = false) => this.setSignals(side, p, rerender);
    const title = this.state.compare ? h('h3', {}, h('span', { class: `tag tag-${side}` }, side.toUpperCase()), ' Signals') : h('h3', {}, 'Signals');
    const panel = h('section', { class: `panel signals side-${side}` }, title);
    panel.append(
      segmented<Strategy>({
        options: (['fixed', 'actuated', 'pressure', 'manual'] as Strategy[]).map((s) => ({ value: s, label: STRATEGY_SHORT[s], title: STRATEGY_LABEL[s] })),
        value: sig.strategy,
        onChange: (v) => set({ strategy: v }, true),
      }).el,
      h('p', { class: 'hint' }, STRATEGY_HELP[sig.strategy]),
    );
    this.meters[side] = null;
    if (sig.strategy === 'fixed') {
      const cycle = slider({ label: 'Cycle length', min: LIMITS.cycle[0], max: LIMITS.cycle[1], step: 1, value: sig.cycle, format: (v) => `${v} s`, hint: 'Time for both streets to get one green each, including 5 s of yellow and all-red per change.', onInput: (v) => set({ cycle: v }) });
      const share = slider({ label: 'Main street’s share of green', min: LIMITS.mainShare[0], max: LIMITS.mainShare[1], step: 0.01, value: sig.mainShare, format: (v) => `${Math.round(v * 100)}%`, onInput: (v) => set({ mainShare: v }) });
      const wave = slider({ label: 'Green wave speed', min: LIMITS.waveSpeed[0], max: LIMITS.waveSpeed[1], step: 1, value: sig.waveSpeed, format: (v) => `${v} km/h`, hint: 'The speed a car must drive to meet every light on green.', onInput: (v) => set({ waveSpeed: v }) });
      wave.el.hidden = !(sig.coordination === 'east' || sig.coordination === 'west');
      const coord = select({
        label: 'Timing between junctions',
        options: (Object.keys(COORDINATION_LABEL) as (keyof typeof COORDINATION_LABEL)[]).map((k) => ({ value: k, label: COORDINATION_LABEL[k] })),
        value: sig.coordination,
        onChange: (v) => {
          wave.el.hidden = !(v === 'east' || v === 'west');
          set({ coordination: v });
        },
      });
      const mMain = meter('Main street load');
      const mSide = meter('Side street load');
      this.meters[side] = { main: mMain, side: mSide };
      // Offsets only mean something between junctions.
      if (this.state.scene.cols * this.state.scene.rows === 1) coord.el.hidden = wave.el.hidden = true;
      panel.append(
        cycle.el,
        share.el,
        coord.el,
        wave.el,
        h('div', { class: 'meters' }, mMain.el, mSide.el, h('p', { class: 'hint' }, 'Arriving traffic against what the green can pass, straight through. Over 100% means the queue can never clear. Left turns waiting in a shared lane lower it further.')),
        h(
          'button',
          {
            class: 'btn small',
            title: 'Set cycle and split with Webster’s formula for this traffic',
            onclick: () => {
              const wv = webster(this.state.scene);
              set(wv, true);
              this.toast(`Webster’s method: ${wv.cycle} s cycle, ${Math.round(wv.mainShare * 100)}% to Main Street.`);
            },
          },
          'Time it for this traffic (Webster)',
        ),
      );
    } else if (sig.strategy === 'actuated' || sig.strategy === 'pressure') {
      panel.append(
        slider({ label: 'Minimum green', min: LIMITS.minGreen[0], max: LIMITS.minGreen[1], step: 1, value: sig.minGreen, format: (v) => `${v} s`, onInput: (v) => set({ minGreen: v }) }).el,
        slider({ label: 'Maximum green', min: LIMITS.maxGreen[0], max: LIMITS.maxGreen[1], step: 1, value: sig.maxGreen, format: (v) => `${v} s`, hint: 'The longest the other street waits while anyone is waiting on it.', onInput: (v) => set({ maxGreen: v }) }).el,
      );
      if (sig.strategy === 'actuated') {
        panel.append(slider({ label: 'Gap before giving up green', min: LIMITS.gap[0], max: LIMITS.gap[1], step: 0.5, value: sig.gap, format: (v) => `${v} s`, onInput: (v) => set({ gap: v }) }).el);
      }
    }
    return panel;
  }

  private updateMeters(): void {
    for (const side of ['a', 'b'] as Side[]) {
      const m = this.meters[side];
      if (!m) continue;
      const load = fixedLoad(this.state.scene, this.state[side]);
      m.main.set(load.main.ratio, `${load.main.demand} cars/h arriving, about ${Math.round(load.main.capacity)} can get through`);
      m.side.set(load.side.ratio, `${load.side.demand} cars/h arriving, about ${Math.round(load.side.capacity)} can get through`);
    }
  }

  private updateLabels(): void {
    for (const side of ['a', 'b'] as Side[]) {
      const sig = this.state[side];
      const l = this.labels[side];
      l.name.textContent = describeSignals(sig);
      this.views[side].clickHint = sig.strategy === 'manual' ? 'Click to switch' : 'Click for details';
      const sel = this.selected?.side === side ? this.selected.j : null;
      l.info.hidden = !sel;
      if (sel) {
        clear(l.info);
        const world = this.worlds[side];
        const queues = sel.inRoads.map((road, arm) => {
          if (!road) return null;
          let n = 0;
          for (const l of road.all) for (const v of l.vehicles) if (v.v < 0.5) n++;
          return `${['E', 'N', 'W', 'S'][arm]} ${n}`;
        });
        l.info.append(h('b', {}, `Junction ${sel.name}`), h('div', {}, describeJunction(sel)));
        if (world?.signals.strategy === 'fixed') l.info.append(h('div', {}, `Offset ${Math.round(sel.offset)} s from the network clock`));
        l.info.append(h('div', {}, `Stopped cars by approach: ${queues.filter(Boolean).join(' · ')}`));
      }
    }
  }

  /** Refresh the numbers: a few times a second, not every frame. */
  private updatePanels(): void {
    const a = this.worlds.a;
    const b = this.worlds.b;
    this.clock.textContent = `${fmtClock(a.t)}${this.effectiveSpeed < this.speed - 0.5 && !this.paused ? ` (${this.effectiveSpeed.toFixed(0)}×)` : ''}`;
    for (const side of ['a', 'b'] as Side[]) {
      const w = this.worlds[side];
      const l = this.labels[side];
      if (!w) continue;
      const hd = w.headline(120);
      l.stat.textContent = hd.trips ? `delay ${Math.round(hd.delay)} s` : '';
      l.banner.hidden = !w.gridlocked;
      l.banner.textContent = w.gridlocked ? `Gridlock: nothing has moved for ${Math.round(w.frozenFor)} s` : '';
    }
    if (this.selected) this.updateLabels();

    // Results table.
    const ha = a.headline();
    const hb = b?.headline();
    const rows: [string, (x: ReturnType<World['headline']>, w: World) => string, ((x: ReturnType<World['headline']>, w: World) => number) | null, boolean][] = [
      ['Average delay per trip', (x) => (x.trips ? `${Math.round(x.delay)} s` : '–'), (x) => x.delay, false],
      ['Stops per trip', (x) => (x.trips ? x.stops.toFixed(1) : '–'), (x) => x.stops, false],
      ['Trips completed per hour', (x) => (x.trips ? `${Math.round(x.throughput)}` : '–'), (x) => x.throughput, true],
      ['Time lost, all drivers', (x) => fmtDuration(x.hoursLost), (x) => x.hoursLost, false],
      ['Cars on the streets', (_x, w) => String(w.vehicles.length), null, false],
      ['Waiting to get in', (_x, w) => String(w.waiting), null, false],
    ];
    // Only where it can happen: cars in the wrong lane for their turn.
    const sc = this.state.scene;
    if (sc.mainLanes > 1 || sc.sideLanes > 1 || sc.turnBays) {
      rows.push(['Turns missed (wrong lane)', (_x, w) => String(w.metrics.missedTurns), null, false]);
    }
    clear(this.results);
    const table = h('table', { class: 'results' });
    if (b && hb) {
      table.append(h('thead', {}, h('tr', {}, h('th', {}), h('th', {}, h('span', { class: 'tag tag-a' }, 'A')), h('th', {}, h('span', { class: 'tag tag-b' }, 'B')))));
    }
    const tbody = h('tbody');
    for (const [label, fmt, num, higherBetter] of rows) {
      const tr = h('tr', {}, h('th', { scope: 'row' }, label));
      const ca = h('td', {}, fmt(ha, a));
      tr.append(ca);
      if (b && hb) {
        const cb = h('td', {}, fmt(hb, b));
        tr.append(cb);
        if (num && ha.trips >= 20 && hb.trips >= 20) {
          const va = num(ha, a);
          const vb = num(hb, b);
          if (Math.abs(va - vb) > 0.05 * Math.max(Math.abs(va), Math.abs(vb))) {
            ((va < vb) !== higherBetter ? ca : cb).classList.add('better');
          }
        }
      }
      tbody.append(tr);
    }
    table.append(tbody);
    this.results.append(table);
    this.results.append(h('p', { class: 'hint' }, this.verdict(ha, hb)));
  }

  private verdict(ha: ReturnType<World['headline']>, hb: ReturnType<World['headline']> | undefined): string {
    const note = 'Trip figures cover the last 5 minutes.';
    const a = this.worlds.a;
    const b = this.worlds.b;
    if (a.gridlocked || b?.gridlocked) {
      const who = b ? (a.gridlocked && b.gridlocked ? 'Both sides are' : `${a.gridlocked ? 'A' : 'B'} is`) : 'The grid is';
      return `${who} gridlocked: nothing is moving, and no trips are finishing.`;
    }
    if (a.t < 300) {
      return b
        ? 'Let both run for at least 5 simulated minutes before judging. The streets start empty, and a few cycles can mislead.'
        : `Warming up: the streets started empty. ${note}`;
    }
    if (ha.trips < 20 || (hb && hb.trips < 20)) return `Very few trips are finishing. ${note}`;
    if (!hb) return note;
    const diff = (hb.delay - ha.delay) / Math.max(1e-9, ha.delay);
    if (Math.abs(diff) < 0.1) return `Delay is within 10% on both sides: too close to call from one run. Try “New random traffic” and see whether it holds. ${note}`;
    const [better, lo, hi] = diff < 0 ? ['B', hb.delay, ha.delay] : ['A', ha.delay, hb.delay];
    return `${better} has ${Math.round((1 - lo / hi) * 100)}% less delay per trip. Same cars, same streets: only the lights differ. ${note}`;
  }

  private drawCharts(): void {
    const sides: Side[] = this.worlds.b ? ['a', 'b'] : ['a'];
    const series = (k: 'delay' | 'throughput') =>
      sides.map((s) => ({
        label: s.toUpperCase(),
        color: s === 'a' ? C.a : C.b,
        points: this.worlds[s]!.metrics.series.map((p) => ({ t: p.t, y: p[k] })),
      }));
    clear(this.charts.legend);
    if (sides.length > 1) {
      for (const s of sides) {
        const last = this.worlds[s]!.metrics.series.at(-1);
        this.charts.legend.append(h('span', {}, h('b', { class: 'dot', style: `background:${s === 'a' ? C.a : C.b}` }), `${s.toUpperCase()} ${last ? Math.round(last.delay) + ' s' : ''}`));
      }
    }
    drawLines(this.charts.delay, series('delay'), 'seconds');
    drawLines(this.charts.thru, series('throughput'), 'trips / hour');
    for (const s of ['a', 'b'] as Side[]) {
      const w = this.worlds[s];
      this.charts.stWrap[s].hidden = !w;
      if (w) drawSpaceTime(this.charts.st[s], w, this.stShow);
    }
  }

  // ── Loop ────────────────────────────────────────────────────────────

  private frame(now: number): void {
    const dtReal = Math.min(0.1, (now - (this.lastFrame || now)) / 1000);
    this.lastFrame = now;
    if (!this.paused) {
      const want = Math.round((dtReal * this.speed) / DT + (this.carry ?? 0));
      this.carry = (dtReal * this.speed) / DT + (this.carry ?? 0) - want;
      const start = performance.now();
      let done = 0;
      for (; done < want; done++) {
        this.worlds.a.step();
        this.worlds.b?.step();
        if (performance.now() - start > 14) break;
      }
      if (done < want) this.carry = 0;
      if (dtReal > 0) this.effectiveSpeed = this.effectiveSpeed * 0.9 + ((done * DT) / dtReal) * 0.1;
    }
    this.views.a.draw();
    if (this.worlds.b) this.views.b.draw();
    if (now - this.lastPanel > 400) {
      this.lastPanel = now;
      this.updatePanels();
      this.drawCharts();
    }
    requestAnimationFrame((t) => this.frame(t));
  }

  private carry = 0;

  private showHelp(): void {
    const close = () => dlg.remove();
    const dlg: HTMLDivElement = h(
      'div',
      { class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'About', onclick: (e: Event) => e.target === dlg && close() },
      h(
        'div',
        { class: 'modal-body' },
        h('button', { class: 'icon-btn modal-close', title: 'Close', onclick: close }, '✕'),
        h('h2', {}, 'Traffic Light Lab'),
        h('p', {}, 'A traffic simulator for thinking about traffic lights: how they are timed, how far apart they are, and how they coordinate. Pick a scenario, follow its questions, and change things to see what happens.'),
        h('h4', {}, 'Reading the map'),
        h('ul', {}, h('li', {}, 'Cars are coloured by speed: red is stopped, pale blue is flowing.'), h('li', {}, 'Each stop line shows the light for that approach. Red badges at the edges count cars waiting to get in.'), h('li', {}, 'Click a junction for details, or to switch it when you are running the lights.')),
        h('h4', {}, 'Comparing'),
        h('p', {}, 'Compare runs a second set of signals against exactly the same cars: same arrival times, same routes, same drivers. Any difference is down to the lights. Runs still vary, so let them go a few minutes and try another seed before trusting a difference.'),
        h('h4', {}, 'The model'),
        h('p', {}, 'Cars follow the Intelligent Driver Model in metres and seconds, with braking limited to what tyres can do, so yellow lights have a real dilemma zone. A left turn waits for a gap in oncoming traffic. Nobody enters a junction while a conflicting movement is using it.'),
        h('p', {}, 'With more than one lane, drivers pick the lane their next turn needs, and change lanes into gaps they can take without hard braking; others let them in. A driver who cannot reach the right lane in time goes the way the lane goes, and the results count it as a missed turn.'),
        h('p', {}, h('a', { href: REPO, target: '_blank', rel: 'noopener' }, 'Source code and measurements on GitHub')),
      ),
    );
    document.body.append(dlg);
    window.addEventListener('keydown', function esc(e) {
      if (e.key === 'Escape') {
        close();
        window.removeEventListener('keydown', esc);
      }
    });
  }
}

function fmtClock(t: number): string {
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}
