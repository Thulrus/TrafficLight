/** Form controls: slider, segmented choice, select, switch, meter. */

import { h } from './dom';

export interface Control<T> {
  el: HTMLElement;
  set(v: T): void;
}

let uid = 0;

export function slider(o: {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  format: (v: number) => string;
  hint?: string;
  /** Called while dragging. */
  onInput?: (v: number) => void;
  /** Called when the user lets go. */
  onChange?: (v: number) => void;
}): Control<number> {
  const id = `ctl${uid++}`;
  const out = h('output', { for: id }, o.format(o.value));
  const input = h('input', { id, type: 'range', min: o.min, max: o.max, step: o.step, value: o.value });
  input.addEventListener('input', () => {
    const v = Number(input.value);
    out.textContent = o.format(v);
    o.onInput?.(v);
  });
  input.addEventListener('change', () => o.onChange?.(Number(input.value)));
  const el = h(
    'div',
    { class: 'ctl slider' },
    h('div', { class: 'ctl-row' }, h('label', { for: id }, o.label), out),
    input,
    o.hint ? h('div', { class: 'hint' }, o.hint) : null,
  );
  return {
    el,
    set(v) {
      input.value = String(v);
      out.textContent = o.format(v);
    },
  };
}

export function segmented<T extends string>(o: {
  label?: string;
  options: { value: T; label: string; title?: string }[];
  value: T;
  onChange: (v: T) => void;
}): Control<T> {
  const buttons = o.options.map((opt) =>
    h(
      'button',
      {
        type: 'button',
        role: 'radio',
        title: opt.title,
        'aria-checked': String(opt.value === o.value),
        onclick: () => {
          set(opt.value);
          o.onChange(opt.value);
        },
      },
      opt.label,
    ),
  );
  const set = (v: T) => {
    o.options.forEach((opt, i) => buttons[i].setAttribute('aria-checked', String(opt.value === v)));
  };
  const el = h(
    'div',
    { class: 'ctl' },
    o.label ? h('div', { class: 'ctl-label' }, o.label) : null,
    h('div', { class: 'segmented', role: 'radiogroup', 'aria-label': o.label ?? '' }, buttons),
  );
  return { el, set };
}

export function select<T extends string>(o: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  hint?: string;
  onChange: (v: T) => void;
}): Control<T> {
  const id = `ctl${uid++}`;
  const sel = h(
    'select',
    { id, onchange: () => o.onChange(sel.value as T) },
    o.options.map((opt) => h('option', { value: opt.value, selected: opt.value === o.value }, opt.label)),
  );
  const el = h('div', { class: 'ctl' }, h('label', { class: 'ctl-label', for: id }, o.label), sel, o.hint ? h('div', { class: 'hint' }, o.hint) : null);
  return {
    el,
    set(v) {
      sel.value = v;
    },
  };
}

export function toggle(o: { label: string; value: boolean; hint?: string; onChange: (v: boolean) => void }): Control<boolean> {
  const id = `ctl${uid++}`;
  const input = h('input', { id, type: 'checkbox', role: 'switch', checked: o.value });
  input.addEventListener('change', () => o.onChange(input.checked));
  const el = h(
    'div',
    { class: 'ctl' },
    h('label', { class: 'switch', for: id }, input, h('span', { class: 'track' }), h('span', {}, o.label)),
    o.hint ? h('div', { class: 'hint' }, o.hint) : null,
  );
  return {
    el,
    set(v) {
      input.checked = v;
    },
  };
}

/** A load bar: demand as a share of capacity. */
export function meter(label: string): { el: HTMLElement; set(ratio: number, detail: string): void } {
  const fill = h('div', { class: 'meter-fill' });
  const val = h('span', { class: 'meter-val' });
  const detail = h('div', { class: 'hint' });
  const el = h('div', { class: 'meter' }, h('div', { class: 'ctl-row' }, h('span', {}, label), val), h('div', { class: 'meter-track' }, fill), detail);
  return {
    el,
    set(ratio, d) {
      const pct = Math.round(ratio * 100);
      val.textContent = Number.isFinite(ratio) ? `${pct}%` : '–';
      fill.style.width = `${Math.min(100, pct)}%`;
      fill.dataset.level = ratio >= 1 ? 'over' : ratio >= 0.85 ? 'near' : 'ok';
      detail.textContent = d;
    },
  };
}
