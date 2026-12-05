"""ui_panels.py — Tabbed panels: the instrument surface around the simulation.

The old panel was a single scrolling column of every control that existed.
That is a reasonable way to expose a parameter set and a poor way to support
an investigation, because the things you need at any one moment are scattered
among the things you don't.

These panels are organised by *what the user is doing*:

  Run       set up a situation and drive it — scenario, demand, control scheme
  Charts    read what the situation is doing — the instrument panel
  Tune      adjust one selected element — intersection, corridor, spawner, car
  Compare   measure one setup against another — run history and batch export

Built on the widget primitives in ui2 (Slider, Spinner, CycleButton,
ToggleButton, SectionHeader) so there is one implementation of each control.
"""

from __future__ import annotations

import pygame

import charts
import scenarios
from phases2 import SCHEMES
from ui2 import (Change, Slider, Spinner, CycleButton, ToggleButton,
                 SectionHeader, _BG, _BG2, _BG3, _BORDER, _ACCENT,
                 _TEXT, _TEXT_DIM, _TEXT_WARN, _RED, _GREEN, _YELLOW, _SIG)

PANEL_W = 400
TABS = ('Run', 'Charts', 'Tune', 'Compare')


class Button:
    """A plain click-once button."""

    H = 24

    def __init__(self, label: str, accent: bool = False):
        self.label = label
        self.accent = accent
        self.enabled = True
        self._rect = pygame.Rect(0, 0, 200, self.H)

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 4

    def draw(self, surf, font) -> None:
        bg = (46, 96, 140) if self.accent else _BG3
        if not self.enabled:
            bg = _BG2
        pygame.draw.rect(surf, bg, self._rect, border_radius=3)
        pygame.draw.rect(surf, _ACCENT if self.accent else _BORDER,
                         self._rect, 1, border_radius=3)
        col = _TEXT if self.enabled else _TEXT_DIM
        t = font.render(self.label, True, col)
        surf.blit(t, (self._rect.centerx - t.get_width() // 2,
                      self._rect.y + 4))

    def handle_event(self, event) -> bool:
        if (self.enabled and event.type == pygame.MOUSEBUTTONDOWN
                and event.button == 1 and self._rect.collidepoint(event.pos)):
            return True
        return False


class TabBar:
    """Row of tabs across the top of the panel."""

    H = 26

    def __init__(self, labels, index: int = 0):
        self.labels = list(labels)
        self.index = index
        self._rects: list[pygame.Rect] = []

    @property
    def value(self) -> str:
        return self.labels[self.index]

    def layout(self, x: int, y: int, w: int) -> int:
        n = len(self.labels)
        tw = w // n
        self._rects = [pygame.Rect(x + i * tw, y, tw, self.H)
                       for i in range(n)]
        return self.H + 3

    def draw(self, surf, font) -> None:
        # Inactive tabs must not be painted in the panel's own background
        # colour, or the strip is invisible and the only way to find it is to
        # click blindly at the top of the panel.
        for i, r in enumerate(self._rects):
            active = i == self.index
            pygame.draw.rect(surf, _BG3 if active else _BG2, r)
            pygame.draw.rect(surf, _BORDER, r, 1)
            t = font.render(self.labels[i], True,
                            _ACCENT if active else _TEXT)
            surf.blit(t, (r.centerx - t.get_width() // 2, r.y + 5))
            if active:
                pygame.draw.line(surf, _ACCENT, (r.x + 1, r.bottom - 2),
                                 (r.right - 2, r.bottom - 2), 3)

    def handle_event(self, event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, r in enumerate(self._rects):
                if r.collidepoint(event.pos):
                    if i != self.index:
                        self.index = i
                        return True
        return False


def _wrap(text: str, font, width: int) -> list[str]:
    """Greedy word wrap to *width* pixels."""
    words = text.split()
    lines, cur = [], ''
    for wd in words:
        trial = (cur + ' ' + wd).strip()
        if font.size(trial)[0] <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def _text_block(surf, font, text, x, y, width, color=_TEXT_DIM) -> int:
    """Draw wrapped text; return height consumed."""
    lines = _wrap(text, font, width)
    for i, ln in enumerate(lines):
        surf.blit(font.render(ln, True, color), (x, y + i * 16))
    return len(lines) * 16


# ═══════════════════════════════════════════════════════════════════════════
# Run tab
# ═══════════════════════════════════════════════════════════════════════════

class RunPanel:
    """Scenario selection and the controls that drive a situation."""

    def __init__(self, settings):
        keys = [s.key for s in scenarios.SCENARIOS]
        idx = keys.index(settings.scenario) if settings.scenario in keys else 0
        self._scenario = CycleButton('Scenario', keys, idx)
        self._load_btn = Button('Load this scenario', accent=True)

        # Demand expressed against capacity, not in raw cars/second.  This is
        # the control that makes the phase transition findable: the knee is
        # near 1.0 on every grid size and every signal timing, so it can be
        # hunted for rather than stumbled on.
        self._load = Slider('Demand', 0.05, 1.60, settings.load, fmt='{:.2f}x',
                            hint='Fraction of estimated network capacity')
        self._scheme = CycleButton('Control', list(SCHEMES),
                                   list(SCHEMES).index(settings.scheme))
        self._phasing = CycleButton('Phasing',
                                    ['permissive', 'protected_left'],
                                    0 if settings.phasing == 'permissive' else 1)
        self._keep = ToggleButton('Keep box clear', settings.keep_box_clear)
        self._bays = CycleButton('Left-turn bays', ['none', 'all'],
                                 1 if settings.left_bays is True else 0)
        self._lefts = Slider('Left-turn demand', 0.05, 1.00,
                             settings.left_turn_bias, fmt='{:.2f}',
                             hint='Relative to straight-through movements')
        self._green = Slider('Green time', 5.0, 60.0, settings.green_time,
                             fmt='{:.0f}s')
        self._cols = Spinner('Columns', 1, 6, settings.cols)
        self._rows = Spinner('Rows', 1, 6, settings.rows)
        self._nsl = Spinner('NS lanes', 1, 3, settings.ns_lanes)
        self._ewl = Spinner('EW lanes', 1, 3, settings.ew_lanes)
        self._speed = Slider('Sim speed', 0.25, 20.0, 1.0, fmt='{:.1f}x')
        self._pause = ToggleButton('Paused', False)
        self._heat = ToggleButton('Heatmap', True)
        self._debug = ToggleButton('Debug overlay', False)
        self._rebuild = Button('Rebuild grid', accent=True)
        self._reset = Button('Reset statistics')
        self._fit = Button('Fit view')
        self._hdr_setup = SectionHeader('Network', collapsed=True)
        self._hdr_view = SectionHeader('View & speed', collapsed=False)

        self._widgets_top = [self._scenario, self._load_btn]
        self._q_h = 0

        # Live treatment, refreshed from the grid by sync().
        self._n_inter = 0
        self._n_bays = 0
        self._n_prot = 0

    def sync(self, grid) -> None:
        """Read the treatment actually in force off the built network.

        The two cycle buttons are requests, not state: a bay can also be
        added to a single junction from the Tune tab, and protected phasing
        engages per junction only where a bay exists.  Describing the buttons
        instead of the grid told users "lefts stay permissive" while an
        arrow was running, and vice versa.
        """
        inters = [i for col in grid for i in col]
        self._n_inter = len(inters)
        self._n_bays = sum(1 for i in inters if i.left_bay)
        self._n_prot = sum(1 for i in inters
                           if i.phasing == 'protected_left')

    def left_turn_status(self) -> str:
        """Plain-language description of the left-turn treatment in force."""
        total, bays, prot = self._n_inter, self._n_bays, self._n_prot
        where = ('every junction' if prot == total
                 else f'{prot} of {total} junctions')

        if prot:
            msg = (f'Lefts get their own green arrow on a 4th phase at '
                   f'{where}. Turners never conflict, but every movement '
                   f'waits longer.')
            if prot < total:
                msg += (' The rest have no bay, so their lefts stay '
                        'permissive.')
            return msg

        if self._phasing.value == 'protected_left':
            return ('Protected left needs a turn bay to hold at red, and no '
                    'junction has one. Set Left-turn bays to "all", or give '
                    'one junction a bay in Tune. Until then lefts stay '
                    'permissive.')
        if bays:
            return (f'A bay at {bays} of {total} junctions, but Phasing is '
                    'permissive: there is no arrow. Bay lefts still wait for '
                    'a gap in oncoming traffic — they just no longer block '
                    'through traffic. Set Phasing to protected_left for an '
                    'arrow.')
        return ('Lefts share the through lane and wait for a gap in oncoming '
                'traffic, blocking everything behind them.')

    # -- layout -----------------------------------------------------------
    def layout(self, x, y, w, font) -> int:
        y0 = y
        for wd in self._widgets_top:
            y += wd.layout(x, y, w)

        sc = scenarios.get(self._scenario.value)
        self._q_y = y
        self._q_h = (_wrap_height(sc.question, font, w - 8) +
                     _wrap_height(sc.notes, font, w - 8) + 10)
        y += self._q_h

        for wd in (self._load, self._scheme, self._phasing, self._bays):
            y += wd.layout(x, y, w)
        # Spell out what left turns will actually do, because "protected"
        # silently means "permissive" without a bay to hold at red.
        self._lt_y = y
        self._lt_h = _wrap_height(self.left_turn_status(), font, w - 8) + 4
        y += self._lt_h
        for wd in (self._lefts, self._keep, self._green):
            y += wd.layout(x, y, w)

        y += self._hdr_setup.layout(x, y, w)
        if not self._hdr_setup.collapsed:
            for wd in (self._cols, self._rows, self._nsl, self._ewl):
                y += wd.layout(x, y, w)
            y += self._rebuild.layout(x, y, w)

        y += self._hdr_view.layout(x, y, w)
        if not self._hdr_view.collapsed:
            for wd in (self._speed, self._pause, self._heat, self._debug):
                y += wd.layout(x, y, w)
            half = (w - 6) // 2
            self._reset.layout(x, y, half)
            y += self._fit.layout(x + half + 6, y, half)
        return y - y0

    def draw(self, surf, font, x, w) -> None:
        for wd in self._widgets_top:
            wd.draw(surf, font)

        sc = scenarios.get(self._scenario.value)
        y = self._q_y + 4
        y += _text_block(surf, font, sc.question, x + 4, y, w - 8, _TEXT_WARN)
        y += 2
        _text_block(surf, font, sc.notes, x + 4, y, w - 8, _TEXT_DIM)

        for wd in (self._load, self._scheme, self._phasing, self._bays):
            wd.draw(surf, font)
        _text_block(surf, font, self.left_turn_status(), x + 4, self._lt_y,
                    w - 8, _TEXT_WARN if self._phasing.value == 'protected_left'
                    and not self._n_prot else _TEXT_DIM)
        for wd in (self._lefts, self._keep, self._green):
            wd.draw(surf, font)
        self._hdr_setup.draw(surf, font)
        if not self._hdr_setup.collapsed:
            for wd in (self._cols, self._rows, self._nsl, self._ewl):
                wd.draw(surf, font)
            self._rebuild.draw(surf, font)
        self._hdr_view.draw(surf, font)
        if not self._hdr_view.collapsed:
            for wd in (self._speed, self._pause, self._heat, self._debug):
                wd.draw(surf, font)
            self._reset.draw(surf, font)
            self._fit.draw(surf, font)

    def handle_event(self, event) -> list[Change]:
        out: list[Change] = []
        if self._scenario.handle_event(event):
            pass                      # selection only; Load applies it
        if self._load_btn.handle_event(event):
            out.append(Change('global', 'load_scenario', self._scenario.value))
        if self._load.handle_event(event):
            out.append(Change('global', 'load', self._load.value))
        if self._scheme.handle_event(event):
            out.append(Change('global', 'set_scheme', self._scheme.value))
        if self._phasing.handle_event(event):
            out.append(Change('global', 'set_phasing', self._phasing.value))
        if self._bays.handle_event(event):
            out.append(Change('global', 'left_bays', self._bays.value))
        if self._lefts.handle_event(event):
            out.append(Change('global', 'left_turn_bias', self._lefts.value))
        if self._keep.handle_event(event):
            out.append(Change('global', 'keep_box_clear', self._keep.state))
        if self._green.handle_event(event):
            out.append(Change('global', 'green_time', self._green.value))
        self._hdr_setup.handle_event(event)
        self._hdr_view.handle_event(event)
        if not self._hdr_setup.collapsed:
            for wd, name in ((self._cols, 'cols'), (self._rows, 'rows'),
                             (self._nsl, 'ns_lanes'), (self._ewl, 'ew_lanes')):
                if wd.handle_event(event):
                    out.append(Change('global', name, wd.value))
            if self._rebuild.handle_event(event):
                out.append(Change('global', 'rebuild', True))
        if not self._hdr_view.collapsed:
            if self._speed.handle_event(event):
                out.append(Change('global', 'speed', self._speed.value))
            if self._pause.handle_event(event):
                out.append(Change('global', 'paused', self._pause.state))
            if self._heat.handle_event(event):
                out.append(Change('global', 'heatmap', self._heat.state))
            if self._debug.handle_event(event):
                out.append(Change('global', 'debug', self._debug.state))
            if self._reset.handle_event(event):
                out.append(Change('global', 'reset_stats', True))
            if self._fit.handle_event(event):
                out.append(Change('global', 'fit_view', True))
        return out


def _wrap_height(text: str, font, width: int) -> int:
    return len(_wrap(text, font, width)) * 16


# ═══════════════════════════════════════════════════════════════════════════
# Charts tab
# ═══════════════════════════════════════════════════════════════════════════

class ChartsPanel:
    """The instrument panel: what the network is doing, over time."""

    def __init__(self):
        self._rects: list[tuple[str, pygame.Rect]] = []

    def layout(self, x, y, w, font) -> int:
        y0 = y
        heights = [('summary', 96), ('throughput', 104), ('delay', 96),
                   ('fd', 150), ('spacetime', 150), ('queues', 118)]
        self._rects = []
        for name, h in heights:
            self._rects.append((name, pygame.Rect(x, y, w, h)))
            y += h + 6
        return y - y0

    def draw(self, surf, font, network, recorder) -> None:
        by = dict(self._rects)

        # Headline numbers first: a chart shows a trend, a number answers
        # "what is it right now".
        r = by['summary']
        pygame.draw.rect(surf, charts.PANEL_BG, r, border_radius=4)
        served = recorder.series.throughput.latest
        offered = recorder.series.demand.latest
        delay = recorder.series.mean_delay.latest
        stopped = recorder.series.stopped_frac.latest
        unmet = network.total_dropped
        cells = [
            ('served', f'{served:.0f}/min', charts.TEXT_PRIMARY),
            ('offered', f'{offered:.0f}/min', charts.TEXT_SECOND),
            ('delay', f'{delay:.1f}s', charts.TEXT_PRIMARY),
            ('stopped', f'{stopped * 100:.0f}%', charts.TEXT_PRIMARY),
            ('on road', f'{len(network.cars)}', charts.TEXT_SECOND),
            ('unmet', f'{unmet}', _RED if unmet else charts.TEXT_SECOND),
        ]
        cw = r.width // 3
        for i, (label, val, col) in enumerate(cells):
            cx = r.x + (i % 3) * cw + 8
            cy = r.y + 6 + (i // 3) * 44
            surf.blit(font.render(label, True, charts.TEXT_MUTED), (cx, cy))
            surf.blit(font.render(val, True, col), (cx, cy + 15))

        charts.draw_strip_chart(
            surf, by['throughput'],
            [('served', recorder.series.throughput, 0),
             ('offered', recorder.series.demand, 1)],
            font, 'Throughput', 'cars/min · served vs offered')
        charts.draw_strip_chart(
            surf, by['delay'],
            [('delay', recorder.series.mean_delay, 2)],
            font, 'Mean delay', 'seconds stopped per completed trip',
            y_fmt='{:.1f}')
        charts.draw_fundamental_diagram(surf, by['fd'], recorder.fd, font)
        charts.draw_space_time(surf, by['spacetime'], recorder.space_time, font)
        entries = [(iid.lstrip('i'), st.queue_ns, st.queue_ew)
                   for iid, st in sorted(recorder.inter_stats.items())]
        charts.draw_queue_bars(surf, by['queues'], entries, font)

    def handle_event(self, event) -> list[Change]:
        return []


# ═══════════════════════════════════════════════════════════════════════════
# Tune tab — corridor coordination plus whatever is selected
# ═══════════════════════════════════════════════════════════════════════════

class CorridorPanel:
    """Green-wave coordination across a corridor.

    Offsets are the parameter that couples neighbouring intersections into a
    single system.  Set them well and a platoon rides a wave of greens the
    length of the corridor; set them badly and the same platoon stops at
    every junction.  Nothing else in the simulation changes behaviour this
    much for this little.
    """

    def __init__(self, wave_speed: float = 80.0):
        self._hdr = SectionHeader('Corridor coordination')
        self._wave = Slider('Wave speed', 10.0, 200.0, wave_speed,
                            fmt='{:.0f} px/s',
                            hint='Speed the green wave travels east')
        self._apply = Button('Apply green wave', accent=True)
        self._zero = Button('Clear all offsets')
        self._note_h = 0

    def layout(self, x, y, w, font) -> int:
        y0 = y
        y += self._hdr.layout(x, y, w)
        if self._hdr.collapsed:
            return y - y0
        y += self._wave.layout(x, y, w)
        half = (w - 6) // 2
        self._apply.layout(x, y, half)
        y += self._zero.layout(x + half + 6, y, half)
        self._note_y = y
        self._note_h = _wrap_height(
            'Offsets are set per column so eastbound platoons meet green. '
            'Sweep the wave speed and watch the space-time chart.',
            font, w - 8)
        return y + self._note_h - y0

    def draw(self, surf, font, x, w, grid) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed:
            return
        self._wave.draw(surf, font)
        self._apply.draw(surf, font)
        self._zero.draw(surf, font)
        _text_block(surf, font,
                    'Offsets are set per column so eastbound platoons meet '
                    'green. Sweep the wave speed and watch the space-time '
                    'chart.', x + 4, self._note_y, w - 8)

    def handle_event(self, event) -> list[Change]:
        out = []
        self._hdr.handle_event(event)
        if self._hdr.collapsed:
            return out
        self._wave.handle_event(event)
        if self._apply.handle_event(event):
            out.append(Change('global', 'green_wave', self._wave.value))
        if self._zero.handle_event(event):
            out.append(Change('global', 'green_wave', 0.0))
        return out


# ═══════════════════════════════════════════════════════════════════════════
# Compare tab
# ═══════════════════════════════════════════════════════════════════════════

class ComparePanel:
    """Run history and headless A/B comparison.

    Statistics that vanish on rebuild cannot be compared, so every finished
    run is kept here.  The A/B button runs both configurations headlessly on
    identical seeds, which is the only way a difference means anything.
    """

    def __init__(self):
        self._hdr = SectionHeader('Compare runs')
        self._snapshot = Button('Snapshot current run', accent=True)
        self._ab = Button('A/B all control schemes')
        self._clear = Button('Clear history')
        self._dur = Slider('A/B duration', 60.0, 600.0, 180.0, fmt='{:.0f}s')
        self._seeds = Spinner('A/B seeds', 1, 5, 2)
        self._export = Button('Export history to CSV')
        self.history: list[dict] = []
        self.status: str = ''
        self._rows_y = 0

    def layout(self, x, y, w, font) -> int:
        y0 = y
        y += self._hdr.layout(x, y, w)
        y += self._snapshot.layout(x, y, w)
        y += self._dur.layout(x, y, w)
        y += self._seeds.layout(x, y, w)
        y += self._ab.layout(x, y, w)
        half = (w - 6) // 2
        self._export.layout(x, y, half)
        y += self._clear.layout(x + half + 6, y, half)
        if self.status:
            y += _wrap_height(self.status, font, w - 8) + 4
        self._rows_y = y
        y += 18 + 17 * min(len(self.history), 14)
        return y - y0

    def draw(self, surf, font, x, w) -> None:
        self._hdr.draw(surf, font)
        self._snapshot.draw(surf, font)
        self._dur.draw(surf, font)
        self._seeds.draw(surf, font)
        self._ab.draw(surf, font)
        self._export.draw(surf, font)
        self._clear.draw(surf, font)

        y = self._rows_y
        if self.status:
            y -= _wrap_height(self.status, font, w - 8) + 4
            _text_block(surf, font, self.status, x + 4, y, w - 8, _TEXT_WARN)
            y = self._rows_y

        hdr = f'{"label":<17}{"thru":>7}{"delay":>7}{"unmet":>7}'
        surf.blit(font.render(hdr, True, charts.TEXT_MUTED), (x + 4, y))
        y += 18

        if not self.history:
            _text_block(surf, font,
                        'No runs recorded yet. Snapshot the live run, or use '
                        'A/B to sweep every control scheme headlessly.',
                        x + 4, y, w - 8)
            return

        # Mark the best value in each column so a winner is visible without
        # the reader doing arithmetic.
        best_thru = max(r['throughput_pm'] for r in self.history)
        best_delay = min(r['avg_delay'] for r in self.history)
        for r in self.history[-14:]:
            label = r['label'][:16]
            t_col = _GREEN if r['throughput_pm'] == best_thru else _TEXT
            d_col = _GREEN if r['avg_delay'] == best_delay else _TEXT
            surf.blit(font.render(f'{label:<17}', True, _TEXT), (x + 4, y))
            surf.blit(font.render(f'{r["throughput_pm"]:>7.1f}', True, t_col),
                      (x + 4 + font.size('x' * 17)[0], y))
            surf.blit(font.render(f'{r["avg_delay"]:>7.1f}', True, d_col),
                      (x + 4 + font.size('x' * 24)[0], y))
            unmet = r.get('dropped', 0)
            surf.blit(font.render(f'{unmet:>7}', True,
                                  _RED if unmet else _TEXT_DIM),
                      (x + 4 + font.size('x' * 31)[0], y))
            y += 17

    def handle_event(self, event) -> list[Change]:
        out = []
        self._hdr.handle_event(event)
        self._dur.handle_event(event)
        self._seeds.handle_event(event)
        if self._snapshot.handle_event(event):
            out.append(Change('global', 'snapshot', True))
        if self._ab.handle_event(event):
            out.append(Change('global', 'ab_schemes',
                              (self._dur.value, self._seeds.value)))
        if self._export.handle_event(event):
            out.append(Change('global', 'export_history', True))
        if self._clear.handle_event(event):
            self.history.clear()
            self.status = ''
        return out


# ═══════════════════════════════════════════════════════════════════════════
# The whole right-hand panel
# ═══════════════════════════════════════════════════════════════════════════

class AppPanel:
    """Tabbed container for every panel, with scrolling and selection."""

    def __init__(self, panel_x: int, height: int, settings):
        self.panel_x = panel_x
        self.height = height
        self._font = None

        self.tabs = TabBar(TABS)
        self.run = RunPanel(settings)
        self.charts = ChartsPanel()
        self.corridor = CorridorPanel(settings.wave_speed)
        self._bay_btn = ToggleButton('Left-turn bay', False)
        self.compare = ComparePanel()

        from ui2 import IntersectionPanel, SpawnerPanel, CarPanel
        self.inter_pn = IntersectionPanel()
        self.spawn_pn = SpawnerPanel()
        self.car_pn = CarPanel()

        self.selected_inter = None
        self.selected_spawner = None
        self.selected_car = None
        self.selected_seg = None
        # Selecting something jumps to the Tune tab; deselecting must put the
        # user back where they were rather than stranding them there.
        self._tab_before_select: int | None = None

        self._scroll = 0
        self._surf = pygame.Surface((PANEL_W, height * 4))
        self._content_h = height

    # -- fonts ------------------------------------------------------------
    def init_font(self) -> None:
        path = (pygame.font.match_font('dejavusansmono')
                or pygame.font.match_font('liberationmono')
                or pygame.font.match_font('dejavusans'))
        self._font = (pygame.font.Font(path, 12) if path
                      else pygame.font.SysFont('monospace', 12))

    @property
    def font(self):
        if self._font is None:
            self.init_font()
        return self._font

    # -- selection --------------------------------------------------------
    def _to_tune(self) -> None:
        """Switch to Tune, remembering the tab to return to on deselect."""
        tune = TABS.index('Tune')
        if self.tabs.index != tune and self._tab_before_select is None:
            self._tab_before_select = self.tabs.index
        self.tabs.index = tune
        self._scroll = 0

    def select_intersection(self, inter) -> None:
        self._clear_selection()
        self.selected_inter = inter
        self.inter_pn.select(inter)
        self._to_tune()

    def select_spawner(self, sp) -> None:
        self._clear_selection()
        self.selected_spawner = sp
        self.spawn_pn.select(sp)
        self._to_tune()

    def select_car(self, car) -> None:
        self._clear_selection()
        self.selected_car = car
        self.car_pn.select(car)
        self._to_tune()

    def select_segment(self, seg) -> None:
        self._clear_selection()
        self.selected_seg = seg

    def _clear_selection(self) -> None:
        """Drop the current selection without touching the active tab."""
        self.selected_inter = None
        self.selected_spawner = None
        self.selected_car = None
        self.selected_seg = None
        self.inter_pn.select(None)
        self.spawn_pn.select(None)
        self.car_pn.select(None)

    def deselect(self) -> None:
        """Drop the selection and return to whichever tab we came from."""
        self._clear_selection()
        if self._tab_before_select is not None:
            self.tabs.index = self._tab_before_select
            self._tab_before_select = None
            self._scroll = 0

    # -- draw -------------------------------------------------------------
    def draw(self, screen, network, grid, recorder, fps: float) -> None:
        f = self.font
        s = self._surf
        s.fill(_BG)
        x, w = 6, PANEL_W - 12
        y = 4
        y += self.tabs.layout(x, y, w)
        self.tabs.draw(s, f)

        tab = self.tabs.value
        if tab == 'Run':
            self.run.sync(grid)
            h = self.run.layout(x, y, w, f)
            self.run.draw(s, f, x, w)
            y += h
        elif tab == 'Charts':
            h = self.charts.layout(x, y, w, f)
            self.charts.draw(s, f, network, recorder)
            y += h
        elif tab == 'Tune':
            h = self.corridor.layout(x, y, w, f)
            self.corridor.draw(s, f, x, w, grid)
            y += h + 6
            if self.selected_inter is not None:
                self._bay_btn.label = (
                    f'Left-turn bay at {self.selected_inter.inter_id}')
                self._bay_btn.state = bool(self.selected_inter.left_bay)
                y += self._bay_btn.layout(x, y, w) + 2
                self._bay_btn.draw(s, f)
                y += _text_block(
                    s, f,
                    'Rebuilds the network. A bay gives left-turners their own '
                    'lane so they stop blocking through traffic. A bay alone '
                    'gets no arrow: set Phasing to protected_left in the Run '
                    'tab for that, which a bay is the prerequisite for.',
                    x + 4, y, w - 8) + 6
                y += self.inter_pn.layout(x, y, w)
                self.inter_pn.draw(s, f, network)
            elif self.selected_spawner is not None:
                y += self.spawn_pn.layout(x, y, w)
                self.spawn_pn.draw(s, f, network)
            elif self.selected_car is not None:
                y += self.car_pn.layout(x, y, w)
                self.car_pn.draw(s, f)
            else:
                y += _text_block(
                    s, f,
                    'Click an intersection, an entry point or (right-click) '
                    'a car on the map to tune it here.',
                    x + 4, y + 4, w - 8) + 8
        else:
            h = self.compare.layout(x, y, w, f)
            self.compare.draw(s, f, x, w)
            y += h

        # Status strip, always present regardless of tab.
        y += 6
        pygame.draw.line(s, _BORDER, (x, y), (x + w, y), 1)
        y += 5
        status = (f'{"PAUSED" if self._paused else "running"}  '
                  f'{fps:4.0f} fps  t={network.sim_time:6.0f}s  '
                  f'cars={len(network.cars)}')
        s.blit(f.render(status, True, _TEXT_DIM), (x + 4, y))
        y += 18
        s.blit(f.render('SPACE pause · +/- speed · F fit · X block road',
                        True, _TEXT_DIM), (x + 4, y))
        y += 18
        self._content_h = y

        max_scroll = max(0, self._content_h - self.height + 12)
        self._scroll = max(0, min(self._scroll, max_scroll))
        screen.blit(s, (self.panel_x, 0),
                    pygame.Rect(0, self._scroll, PANEL_W, self.height))
        if max_scroll > 0:
            frac_h = self.height * self.height / max(1, self._content_h)
            frac_y = (self._scroll / max_scroll) * (self.height - frac_h)
            pygame.draw.rect(screen, _BG3,
                             (self.panel_x + PANEL_W - 4, int(frac_y),
                              3, int(frac_h)), border_radius=2)

    _paused = False

    # -- events -----------------------------------------------------------
    def handle_event(self, event) -> list[Change]:
        if not hasattr(event, 'pos'):
            return self._dispatch(event)
        if event.pos[0] < self.panel_x:
            return []
        if event.type == pygame.MOUSEWHEEL:
            self._scroll = max(0, self._scroll - event.y * 28)
            return []
        local = event.__class__(event.type, {
            **{k: v for k, v in event.__dict__.items() if k != 'pos'},
            'pos': (event.pos[0] - self.panel_x, event.pos[1] + self._scroll)})
        return self._dispatch(local)

    def _dispatch(self, event) -> list[Change]:
        if event.type == pygame.MOUSEWHEEL:
            self._scroll = max(0, self._scroll - event.y * 28)
            return []
        if self.tabs.handle_event(event):
            # An explicit tab choice replaces any remembered one.
            self._tab_before_select = None
            self._scroll = 0
            return []
        tab = self.tabs.value
        if tab == 'Run':
            return self.run.handle_event(event)
        if tab == 'Charts':
            return self.charts.handle_event(event)
        if tab == 'Tune':
            out = self.corridor.handle_event(event)
            if self.selected_inter is not None:
                if self._bay_btn.handle_event(event):
                    out.append(Change('global', 'toggle_bay',
                                      self.selected_inter.inter_id))
                out += self.inter_pn.handle_event(event)
            elif self.selected_spawner is not None:
                out += self.spawn_pn.handle_event(event)
            elif self.selected_car is not None:
                out += self.car_pn.handle_event(event)
            return out
        return self.compare.handle_event(event)
