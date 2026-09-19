"""ui2.py — Pure-pygame control panel for the v2 traffic simulation.

Provides widget primitives (Slider, Spinner, CycleButton, ToggleButton,
ProgressBar, Label) and a Panel class that owns three sub-sections:
  • GlobalControls  — grid size, spacing, scheme, global rate, speed
  • IntersectionPanel — per-intersection timing + live readout
  • SpawnerPanel     — per-spawner rate/fraction + live readout

Each call to Panel.handle_event() returns a list of Change namedtuples:
    Change(target, param, value)
where target is 'global', an inter_id string, or a spawner_id string.

main.py consumes those events and either applies them live or schedules
a grid rebuild.
"""

from __future__ import annotations
import pygame
from collections import namedtuple
from typing import Any

Change = namedtuple('Change', ['target', 'param', 'value'])

# ── Palette ───────────────────────────────────────────────────────────────────

_BG        = (30,  30,  30)
_BG2       = (40,  40,  40)
_BG3       = (50,  50,  50)
_BORDER    = (70,  70,  70)
_ACCENT    = (80, 160, 220)
_TEXT      = (210, 210, 210)
_TEXT_DIM  = (120, 120, 120)
_TEXT_WARN = (220, 160,  50)
_RED       = (220,  60,  60)
_GREEN     = ( 80, 220,  80)
_YELLOW    = (220, 200,  50)
_SIG       = {'GREEN': _GREEN, 'YELLOW': _YELLOW, 'RED': _RED}


# ═══════════════════════════════════════════════════════════════════════════════
# Widget primitives
# ═══════════════════════════════════════════════════════════════════════════════

class Slider:
    """Horizontal drag slider returning a float in [min_val, max_val]."""

    H = 22

    def __init__(self, label: str, min_val: float, max_val: float,
                 value: float, fmt: str = '{:.2f}', hint: str = ''):
        self.label   = label
        self.min_val = min_val
        self.max_val = max_val
        self.value   = max(min_val, min(max_val, value))
        self.fmt     = fmt
        self.hint    = hint
        self._rect   = pygame.Rect(0, 0, 200, self.H)
        self._drag   = False

    def layout(self, x: int, y: int, w: int) -> int:
        """Position the widget; returns height consumed."""
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 4 + (14 if self.hint else 0)

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             disabled: bool = False) -> None:
        r = self._rect
        col_bg  = _BG3 if not disabled else _BG2
        col_fg  = _ACCENT if not disabled else _BORDER
        col_txt = _TEXT if not disabled else _TEXT_DIM

        pygame.draw.rect(surf, col_bg, r, border_radius=3)
        t = (self.value - self.min_val) / max(1e-9, self.max_val - self.min_val)

        # Fill sits as a slim track along the bottom of the widget rather than
        # a block behind the label — text over a half-filled bar is hard to
        # read, and the label is the part that matters.
        track_h = 3
        track_y = r.bottom - track_h - 2
        pygame.draw.rect(surf, _BG2,
                         pygame.Rect(r.x + 3, track_y, r.width - 6, track_h),
                         border_radius=2)
        fill_w = int(t * (r.width - 6))
        if fill_w > 0:
            pygame.draw.rect(surf, col_fg,
                             pygame.Rect(r.x + 3, track_y, fill_w, track_h),
                             border_radius=2)
        pygame.draw.rect(surf, _BORDER, r, 1, border_radius=3)

        lbl = f'{self.label}: {self.fmt.format(self.value)}'
        tx = font.render(lbl, True, col_txt)
        surf.blit(tx, (r.x + 4, r.y))

        if self.hint:
            hint_col = (75, 75, 75) if disabled else _TEXT_DIM
            surf.blit(font.render(self.hint, True, hint_col),
                      (r.x + 4, r.bottom + 2))

    def handle_event(self, event: pygame.event.Event) -> bool:
        """Returns True if value changed."""
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._rect.collidepoint(event.pos):
                self._drag = True
                self._set_from_x(event.pos[0])
                return True
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._drag = False
        elif event.type == pygame.MOUSEMOTION and self._drag:
            self._set_from_x(event.pos[0])
            return True
        return False

    def _set_from_x(self, px: int) -> None:
        t = (px - self._rect.x) / max(1, self._rect.width)
        self.value = self.min_val + max(0.0, min(1.0, t)) * (self.max_val - self.min_val)


class Spinner:
    """Integer spinner with − / + buttons."""

    H = 20

    def __init__(self, label: str, min_val: int, max_val: int, value: int):
        self.label   = label
        self.min_val = min_val
        self.max_val = max_val
        self.value   = max(min_val, min(max_val, value))
        self._rect   = pygame.Rect(0, 0, 200, self.H)
        self._btn_m  = pygame.Rect(0, 0, 20, self.H)
        self._btn_p  = pygame.Rect(0, 0, 20, self.H)

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect  = pygame.Rect(x, y, w, self.H)
        self._btn_m = pygame.Rect(x + w - 44, y, 20, self.H)
        self._btn_p = pygame.Rect(x + w - 22, y, 20, self.H)
        return self.H + 4

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             disabled: bool = False) -> None:
        col = _TEXT if not disabled else _TEXT_DIM
        pygame.draw.rect(surf, _BG3, self._rect, border_radius=3)
        pygame.draw.rect(surf, _BORDER, self._rect, 1, border_radius=3)
        lbl = f'{self.label}: {self.value}'
        surf.blit(font.render(lbl, True, col), (self._rect.x + 4, self._rect.y + 2))
        for btn, ch in ((self._btn_m, '-'), (self._btn_p, '+')):
            pygame.draw.rect(surf, _BG2, btn, border_radius=2)
            pygame.draw.rect(surf, _BORDER, btn, 1, border_radius=2)
            t = font.render(ch, True, _ACCENT)
            surf.blit(t, (btn.x + btn.w // 2 - t.get_width() // 2,
                          btn.y + btn.h // 2 - t.get_height() // 2))

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._btn_m.collidepoint(event.pos):
                old = self.value
                self.value = max(self.min_val, self.value - 1)
                return self.value != old
            if self._btn_p.collidepoint(event.pos):
                old = self.value
                self.value = min(self.max_val, self.value + 1)
                return self.value != old
        return False


class CycleButton:
    """Clicks cycle through a list of string options."""

    H = 22

    def __init__(self, label: str, options: list[str], index: int = 0):
        self.label   = label
        self.options = options
        self.index   = index % len(options)
        self._rect   = pygame.Rect(0, 0, 200, self.H)

    @property
    def value(self) -> str:
        return self.options[self.index]

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 4

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             disabled: bool = False) -> None:
        col = _TEXT if not disabled else _TEXT_DIM
        pygame.draw.rect(surf, _BG3, self._rect, border_radius=3)
        pygame.draw.rect(surf, _ACCENT, self._rect, 1, border_radius=3)
        txt = f'{self.label}: {self.value}  ▶'
        surf.blit(font.render(txt, True, col),
                  (self._rect.x + 6, self._rect.y + 3))

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._rect.collidepoint(event.pos):
                self.index = (self.index + 1) % len(self.options)
                return True
        return False


class ToggleButton:
    """Simple on/off button."""

    H = 22

    def __init__(self, label: str, state: bool = False):
        self.label = label
        self.state = state
        self._rect = pygame.Rect(0, 0, 200, self.H)

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 4

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             disabled: bool = False) -> None:
        bg  = (50, 130, 60) if self.state else _BG3
        col = _TEXT if not disabled else _TEXT_DIM
        pygame.draw.rect(surf, bg, self._rect, border_radius=3)
        pygame.draw.rect(surf, _BORDER, self._rect, 1, border_radius=3)
        st = 'ON' if self.state else 'OFF'
        surf.blit(font.render(f'{self.label}: {st}', True, col),
                  (self._rect.x + 6, self._rect.y + 3))

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._rect.collidepoint(event.pos):
                self.state = not self.state
                return True
        return False


class ProgressBar:
    """Horizontal bar displaying a fraction 0–1."""

    H = 10

    def __init__(self, color: tuple = _ACCENT):
        self.value  = 0.0
        self.color  = color
        self._rect  = pygame.Rect(0, 0, 200, self.H)

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 4

    def draw(self, surf: pygame.Surface, **_) -> None:
        pygame.draw.rect(surf, _BG3, self._rect, border_radius=2)
        fw = int(max(0.0, min(1.0, self.value)) * self._rect.width)
        if fw:
            pygame.draw.rect(surf, self.color,
                             pygame.Rect(self._rect.x, self._rect.y, fw, self._rect.height),
                             border_radius=2)
        pygame.draw.rect(surf, _BORDER, self._rect, 1, border_radius=2)


class SectionHeader:
    """Collapsible section header."""

    H = 22

    def __init__(self, title: str, collapsed: bool = False):
        self.title     = title
        self.collapsed = collapsed
        self._rect     = pygame.Rect(0, 0, 200, self.H)

    def layout(self, x: int, y: int, w: int) -> int:
        self._rect = pygame.Rect(x, y, w, self.H)
        return self.H + 2

    def draw(self, surf: pygame.Surface, font: pygame.font.Font, **_) -> None:
        pygame.draw.rect(surf, _BG2, self._rect)
        arrow = '▶' if self.collapsed else '▼'
        surf.blit(font.render(f'{arrow} {self.title}', True, _ACCENT),
                  (self._rect.x + 4, self._rect.y + 2))

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._rect.collidepoint(event.pos):
                self.collapsed = not self.collapsed
                return True
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# Sub-panels
# ═══════════════════════════════════════════════════════════════════════════════

# Two-line descriptions shown inside SchemeSelector.
_SCHEME_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    'fixed':             ('Fixed green_time seconds per phase; ignores demand.',
                          'Predictable and simple. Best for low-traffic grids.'),
    'adaptive':          ('Switches early if current demand drops to zero,',
                          'or next phase has more waiting cars (min/max apply).'),
    'actuated':          ('Loop detector: green extends until no car seen for',
                          'gap_time seconds near the stop line (max_green cap).'),
    'max_pressure':      ('Switches to phase with highest pressure =',
                          'approach queue minus departure backlog (1.2x hysteresis).'),
    'sotl':              ('Self-Organising: gap-out like actuated, but also',
                          'requires red-queue >= kappa before switching.'),
    'demand_responsive': ('Webster optimal cycle: C=(1.5L+5)/(1-Y). Green split',
                          'recalculated from live queue counts each cycle.'),
}

_SCHEME_ROW_H = 20


class SchemeSelector:
    """Vertical list of clickable scheme rows + two-line description of selected."""

    def __init__(self, schemes: list[str], index: int = 0):
        self.schemes = schemes
        self.index   = max(0, min(index, len(schemes) - 1))
        self._rows:  list[pygame.Rect] = []
        self._desc_y: int = 0
        self._x: int = 0

    @property
    def value(self) -> str:
        return self.schemes[self.index]

    # Inner pad between container border and row list
    _PAD = 5
    # Header bar height above the list
    _HDR_H = 18

    def layout(self, x: int, y: int, w: int) -> int:
        self._x, self._w_total = x, w
        ip = self._PAD
        inner_x = x + ip
        inner_w = w - ip * 2
        # Rows start below the header bar + padding
        row_y0 = y + self._HDR_H + ip
        self._rows = [
            pygame.Rect(inner_x, row_y0 + i * (_SCHEME_ROW_H + 2), inner_w, _SCHEME_ROW_H)
            for i in range(len(self.schemes))
        ]
        list_h = len(self.schemes) * (_SCHEME_ROW_H + 2)
        self._desc_y = row_y0 + list_h + 4
        # Container rect covers header + rows + desc + bottom padding
        total_inner = self._HDR_H + ip + list_h + 4 + 36 + ip  # 36 = 2 desc lines
        self._container = pygame.Rect(x, y, w, total_inner)
        return total_inner + 4   # +4 bottom margin

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             disabled: bool = False) -> None:
        # Container background + border
        pygame.draw.rect(surf, _BG2, self._container, border_radius=4)
        pygame.draw.rect(surf, _BORDER, self._container, 1, border_radius=4)

        # "Signal Scheme" header bar inside container
        hdr_rect = pygame.Rect(self._container.x, self._container.y,
                               self._container.w, self._HDR_H)
        pygame.draw.rect(surf, (45, 45, 55), hdr_rect,
                         border_top_left_radius=4, border_top_right_radius=4)
        surf.blit(font.render('Signal Scheme', True, _ACCENT),
                  (hdr_rect.x + 6, hdr_rect.y + 2))

        # Scheme rows
        for i, (scheme, row) in enumerate(zip(self.schemes, self._rows)):
            selected = (i == self.index)
            bg  = _ACCENT if selected else (38, 38, 42)
            fg  = (230, 230, 230) if selected else (_TEXT_DIM if disabled else _TEXT)
            pygame.draw.rect(surf, bg, row, border_radius=3)
            if not selected:
                pygame.draw.rect(surf, _BORDER, row, 1, border_radius=3)
            surf.blit(font.render(scheme, True, fg), (row.x + 6, row.y + 2))

        # Two-line description of selected scheme
        desc = _SCHEME_DESCRIPTIONS.get(self.value, ('', ''))
        col  = _TEXT_DIM if not disabled else (60, 60, 60)
        for i, ln in enumerate(desc):
            surf.blit(font.render(ln, True, col),
                      (self._x + self._PAD + 2, self._desc_y + i * 18))

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, row in enumerate(self._rows):
                if row.collidepoint(event.pos) and i != self.index:
                    self.index = i
                    return True
        return False


class GlobalControls:
    """Global simulation controls rendered at the top of the panel."""

    def __init__(self, init: dict):
        self._hdr     = SectionHeader('Global Controls')
        self._cols    = Spinner('Cols', 1, 6, init.get('cols', 2))
        self._rows    = Spinner('Rows', 1, 6, init.get('rows', 2))
        self._spacing = Slider('Spacing', 200.0, 600.0,
                               init.get('spacing', 380.0), fmt='{:.0f}px')
        _idx = (_ALL_SCHEMES.index(init.get('scheme', 'fixed'))
                if init.get('scheme', 'fixed') in _ALL_SCHEMES else 0)
        self._scheme  = SchemeSelector(_ALL_SCHEMES, _idx)
        self._ns_lanes = Spinner('NS lanes', 1, 4, init.get('ns_lanes', 1))
        self._ew_lanes = Spinner('EW lanes', 1, 4, init.get('ew_lanes', 1))
        self._rate    = Slider('Spawn rate (cars/s)', 0.0, 5.0,
                               init.get('global_rate', 0.65), fmt='{:.2f}')
        self._speed   = Slider('Sim speed', 0.25, 8.0,
                               init.get('speed', 1.0), fmt='{:.1f}x')
        self._pause   = ToggleButton('Paused', init.get('paused', False))
        self._debug   = ToggleButton('Debug overlay', init.get('debug', False))
        self._rebuild_btn = pygame.Rect(0, 0, 0, 0)
        self._fit_btn     = pygame.Rect(0, 0, 0, 0)
        self._needs_rebuild = False

        self._rebuild_widgets = [self._cols, self._rows, self._spacing,
                                 self._ns_lanes, self._ew_lanes]
        self._live_widgets    = [self._rate, self._speed, self._pause, self._debug]
        self._all_widgets     = ([self._hdr, self._cols, self._rows,
                                  self._spacing, self._scheme,
                                  self._ns_lanes, self._ew_lanes]
                                 + self._live_widgets)

    def layout(self, x: int, y: int, w: int) -> int:
        dy = self._hdr.layout(x, y, w)
        y += dy; total = dy
        if self._hdr.collapsed:
            return total
        pad = 6
        for wgt in [self._cols, self._rows, self._spacing, self._scheme,
                    self._ns_lanes, self._ew_lanes,
                    self._rate, self._speed, self._pause, self._debug]:
            dh = wgt.layout(x + pad, y, w - pad * 2)
            y += dh; total += dh
        # Rebuild / Fit-view buttons
        bh = 26
        self._rebuild_btn = pygame.Rect(x + pad, y, w - pad * 2, bh)
        y += bh + 4; total += bh + 4
        self._fit_btn = pygame.Rect(x + pad, y, w - pad * 2, bh)
        total += bh + 6
        return total

    def draw(self, surf: pygame.Surface, font: pygame.font.Font) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed:
            return
        for wgt in [self._cols, self._rows, self._spacing, self._scheme,
                    self._ns_lanes, self._ew_lanes,
                    self._rate, self._speed, self._pause, self._debug]:
            wgt.draw(surf, font)
        # Rebuild button
        col = (180, 80, 80) if self._needs_rebuild else _BG3
        pygame.draw.rect(surf, col, self._rebuild_btn, border_radius=3)
        pygame.draw.rect(surf, _BORDER, self._rebuild_btn, 1, border_radius=3)
        lbl = '[!] Rebuild grid' if self._needs_rebuild else 'Rebuild grid'
        surf.blit(font.render(lbl, True, _TEXT), (self._rebuild_btn.x + 6,
                                                   self._rebuild_btn.y + 5))
        # Fit-view button
        pygame.draw.rect(surf, _BG3, self._fit_btn, border_radius=3)
        pygame.draw.rect(surf, _BORDER, self._fit_btn, 1, border_radius=3)
        surf.blit(font.render('Fit view', True, _TEXT),
                  (self._fit_btn.x + 6, self._fit_btn.y + 5))

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        changes: list[Change] = []
        if self._hdr.handle_event(event):
            return changes

        # Rebuild-trigger widgets
        for wgt, param in [(self._cols, 'cols'), (self._rows, 'rows'),
                           (self._spacing, 'spacing'),
                           (self._ns_lanes, 'ns_lanes'), (self._ew_lanes, 'ew_lanes')]:
            if wgt.handle_event(event):
                self._needs_rebuild = True
                changes.append(Change('global', param, wgt.value))

        # Scheme is live-applied (no rebuild needed — only affects timing logic).
        if self._scheme.handle_event(event):
            changes.append(Change('global', 'set_scheme', self._scheme.value))

        # Live-apply widgets
        if self._rate.handle_event(event):
            changes.append(Change('global', 'global_rate', self._rate.value))
        if self._speed.handle_event(event):
            changes.append(Change('global', 'speed', self._speed.value))
        if self._pause.handle_event(event):
            changes.append(Change('global', 'paused', self._pause.state))
        if self._debug.handle_event(event):
            changes.append(Change('global', 'debug', self._debug.state))

        # Rebuild button click
        if (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                and self._rebuild_btn.collidepoint(event.pos)):
            self._needs_rebuild = False
            changes.append(Change('global', 'rebuild', True))
        # Fit-view button click
        if (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                and self._fit_btn.collidepoint(event.pos)):
            changes.append(Change('global', 'fit_view', True))

        return changes

    # Convenience accessors for main.py
    @property
    def cols(self) -> int:      return self._cols.value
    @property
    def rows(self) -> int:      return self._rows.value
    @property
    def spacing(self) -> float: return self._spacing.value
    @property
    def scheme(self) -> str:    return self._scheme.value
    @property
    def ns_lanes(self) -> int:  return self._ns_lanes.value
    @property
    def ew_lanes(self) -> int:  return self._ew_lanes.value
    @property
    def speed(self) -> float:   return self._speed.value
    @property
    def paused(self) -> bool:   return self._pause.state
    @property
    def debug(self) -> bool:    return self._debug.state


_ALL_SCHEMES = ['fixed', 'adaptive', 'actuated',
                'max_pressure', 'sotl', 'demand_responsive']


class IntersectionPanel:
    """Per-intersection controls, shown when an intersection is selected."""

    def __init__(self):
        self._inter  = None
        self._hdr    = SectionHeader('Intersection')
        self._scheme = SchemeSelector(_ALL_SCHEMES)
        self._ns_g   = Slider('NS green', 5.0, 60.0, 18.0, fmt='{:.0f}s')
        self._ew_g   = Slider('EW green', 5.0, 60.0, 18.0, fmt='{:.0f}s')
        self._min_g  = Slider('Min green', 2.0, 20.0, 5.0, fmt='{:.0f}s',
                              hint='Min time before adaptive/actuated can switch')
        self._gap    = Slider('Gap-out', 1.0, 10.0, 3.0, fmt='{:.1f}s',
                              hint='Switch after no car detected for this long')
        self._kappa  = Slider('SOTL kappa', 1.0, 20.0, 5.0, fmt='{:.0f}',
                              hint='Min red-queue size required before switching')
        self._dr_sat = Slider('DR saturation', 5.0, 50.0, 15.0, fmt='{:.0f}',
                              hint='Vehicles/phase that equals 100% demand')
        self._xw_n   = Slider('Exit N wt', 0.0, 5.0, 1.0, fmt='{:.1f}')
        self._xw_s   = Slider('Exit S wt', 0.0, 5.0, 1.0, fmt='{:.1f}')
        self._xw_e   = Slider('Exit E wt', 0.0, 5.0, 1.0, fmt='{:.1f}')
        self._xw_w   = Slider('Exit W wt', 0.0, 5.0, 1.0, fmt='{:.1f}')
        self._ns_q_bar = ProgressBar(color=_SIG['RED'])
        self._ew_q_bar = ProgressBar(color=_SIG['YELLOW'])
        self._apply_btn = pygame.Rect(0, 0, 0, 0)
        self._live_y = 0  # y of live-status area (set in layout)
        self._y = 0   # top of this section (set in layout)
        self._x = 0
        self._w = 0

    def select(self, inter) -> None:
        self._inter = inter
        if inter is None:
            return
        pm = inter.phase_manager
        self._scheme.index = (_ALL_SCHEMES.index(pm.scheme)
                              if pm.scheme in _ALL_SCHEMES else 0)
        self._ns_g.value   = pm.green_time
        self._ew_g.value   = pm.green_time
        self._min_g.value  = pm.min_green
        self._gap.value    = pm.gap_time
        self._kappa.value  = pm.kappa
        self._dr_sat.value = pm.saturation
        ew = inter.exit_weights
        self._xw_n.value = ew.get('N', 1.0)
        self._xw_s.value = ew.get('S', 1.0)
        self._xw_e.value = ew.get('E', 1.0)
        self._xw_w.value = ew.get('W', 1.0)

    def layout(self, x: int, y: int, w: int) -> int:
        self._x, self._y, self._w = x, y, w
        dy = self._hdr.layout(x, y, w); y += dy; total = dy
        if self._hdr.collapsed or self._inter is None:
            return total
        pad = 6
        for wgt in [self._scheme, self._ns_g, self._ew_g, self._min_g, self._gap,
                    self._kappa, self._dr_sat,
                    self._xw_n, self._xw_s, self._xw_e, self._xw_w]:
            dh = wgt.layout(x + pad, y, w - pad * 2); y += dh; total += dh
        # Apply-to-all button
        bh = 24
        self._apply_btn = pygame.Rect(x + pad, y, w - pad * 2, bh)
        y += bh + 6; total += bh + 6
        # Live status section: separator gap + 2 text lines + 2 queue bars
        y += 8; total += 8
        self._live_y = y
        y += 36; total += 36        # 2 x 18 px text lines
        dh = self._ns_q_bar.layout(x + pad, y, w - pad * 2); y += dh; total += dh
        dh = self._ew_q_bar.layout(x + pad, y, w - pad * 2); y += dh; total += dh
        return total + 4

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             network=None) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed or self._inter is None:
            return

        pm  = self._inter.phase_manager
        uses_timing = pm.scheme != 'fixed'  # min_green active for all non-fixed

        for wgt in [self._scheme, self._ns_g, self._ew_g]:
            wgt.draw(surf, font)
        self._min_g.draw(surf, font, disabled=not uses_timing)
        self._gap.draw(surf, font,   disabled=pm.scheme not in ('actuated', 'sotl'))
        self._kappa.draw(surf, font, disabled=pm.scheme != 'sotl')
        self._dr_sat.draw(surf, font, disabled=pm.scheme != 'demand_responsive')
        for wgt in [self._xw_n, self._xw_s, self._xw_e, self._xw_w]:
            wgt.draw(surf, font)
        # Apply-to-all button
        pygame.draw.rect(surf, _BG3, self._apply_btn, border_radius=3)
        pygame.draw.rect(surf, _BORDER, self._apply_btn, 1, border_radius=3)
        surf.blit(font.render('Apply to all intersections', True, _TEXT_DIM),
                  (self._apply_btn.x + 6, self._apply_btn.y + 5))

        # Live status (drawn in the area reserved by layout)
        x, pad = self._x, 6
        ns  = self._inter.ns_signal.state
        ew  = self._inter.ew_signal.state
        ns_q = sum(1 for c in (network.cars if network else [])
                   if not c.route.finished and
                      c.route.current.signal_group is self._inter.ns_signal)
        ew_q = sum(1 for c in (network.cars if network else [])
                   if not c.route.finished and
                      c.route.current.signal_group is self._inter.ew_signal)

        # Separator line
        pygame.draw.line(surf, _BORDER,
                         (x + pad, self._live_y - 4),
                         (x + self._w - pad, self._live_y - 4))
        # Line 1: signal states and queue depths
        surf.blit(font.render(
            f'NS: {ns}  (q={ns_q})     EW: {ew}  (q={ew_q})',
            True, _TEXT), (x + pad, self._live_y))
        # Line 2: phase timer and intersection identity
        surf.blit(font.render(
            f'Timer: {pm.time_remaining:.1f}s     {self._inter.inter_id}   [{pm.scheme}]',
            True, _TEXT_DIM), (x + pad, self._live_y + 18))

        # Queue depth bars
        self._ns_q_bar.color = _SIG[ns]
        self._ew_q_bar.color = _SIG[ew]
        self._ns_q_bar.value = min(1.0, ns_q / 10)
        self._ew_q_bar.value = min(1.0, ew_q / 10)
        self._ns_q_bar.draw(surf)
        self._ew_q_bar.draw(surf)

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        changes: list[Change] = []
        if self._inter is None:
            return changes
        iid = self._inter.inter_id

        if self._hdr.handle_event(event):
            return changes

        if self._scheme.handle_event(event):
            self._inter.phase_manager.scheme = self._scheme.value
            changes.append(Change(iid, 'scheme', self._scheme.value))
        if self._ns_g.handle_event(event):
            self._inter.phase_manager.green_time = self._ns_g.value
            self._inter.phase_manager.max_green  = max(self._ns_g.value,
                                                       self._inter.phase_manager.max_green)
            changes.append(Change(iid, 'ns_green', self._ns_g.value))
        if self._ew_g.handle_event(event):
            self._inter.phase_manager.green_time = self._ew_g.value
            changes.append(Change(iid, 'ew_green', self._ew_g.value))
        if self._min_g.handle_event(event):
            self._inter.phase_manager.min_green = self._min_g.value
            changes.append(Change(iid, 'min_green', self._min_g.value))
        if self._gap.handle_event(event):
            self._inter.phase_manager.gap_time = self._gap.value
            changes.append(Change(iid, 'gap_time', self._gap.value))
        if self._kappa.handle_event(event):
            self._inter.phase_manager.kappa = self._kappa.value
            changes.append(Change(iid, 'kappa', self._kappa.value))
        if self._dr_sat.handle_event(event):
            self._inter.phase_manager.saturation = self._dr_sat.value
            changes.append(Change(iid, 'saturation', self._dr_sat.value))
        if self._xw_n.handle_event(event):
            self._inter.exit_weights['N'] = self._xw_n.value
        if self._xw_s.handle_event(event):
            self._inter.exit_weights['S'] = self._xw_s.value
        if self._xw_e.handle_event(event):
            self._inter.exit_weights['E'] = self._xw_e.value
        if self._xw_w.handle_event(event):
            self._inter.exit_weights['W'] = self._xw_w.value
        # Apply-to-all button
        if (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                and self._apply_btn.collidepoint(event.pos)):
            changes.append(Change(iid, 'apply_to_all', True))
        return changes


class SpawnerPanel:
    """Per-spawner controls, shown when a spawner dot is selected."""

    def __init__(self):
        self._spawner = None
        self._hdr     = SectionHeader('Spawner')
        self._rate    = Slider('Rate (cars/s)', 0.0, 5.0, 0.65, fmt='{:.2f}')
        self._mult    = Slider('Multiplier',    0.0, 3.0, 1.0,  fmt='{:.2f}x')
        self._jitter  = Slider('Jitter',        0.0, 1.0, 0.5,  fmt='{:.2f}')

    def select(self, spawner) -> None:
        self._spawner = spawner
        if spawner is None:
            return
        self._rate.value   = spawner.spawns_per_second
        self._mult.value   = spawner.rate_multiplier
        self._jitter.value = spawner.jitter

    def layout(self, x: int, y: int, w: int) -> int:
        dy = self._hdr.layout(x, y, w); y += dy; total = dy
        if self._hdr.collapsed or self._spawner is None:
            return total
        pad = 6
        for wgt in [self._rate, self._mult, self._jitter]:
            dh = wgt.layout(x + pad, y, w - pad * 2); y += dh; total += dh
        return total + 6 + 4 * 18 + 4   # gap + 4 info lines + bottom padding

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             network=None) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed or self._spawner is None:
            return
        for wgt in [self._rate, self._mult, self._jitter]:
            wgt.draw(surf, font)
        sp = self._spawner
        live_n = sum(1 for c in (network.cars if network else [])
                     if c.spawner_id == sp.spawner_id)
        q = sp.queue_depth
        q_col = (255, 160, 40) if q > 0 else _TEXT_DIM
        lines: list[tuple[str, tuple]] = [
            (f'Eff. rate:       {sp.effective_rate:.2f} cars/s', _TEXT_DIM),
            (f'Spawned total:   {sp.total_spawned}',             _TEXT_DIM),
            (f'Live in network: {live_n}',                       _TEXT_DIM),
            (f'Queued:          {q}',                            q_col),
        ]
        pad = 6
        y = self._jitter._rect.bottom + 6
        for ln, col in lines:
            surf.blit(font.render(ln, True, col), (self._hdr._rect.x + pad, y))
            y += 18

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        changes: list[Change] = []
        if self._spawner is None:
            return changes
        sid = self._spawner.spawner_id

        if self._hdr.handle_event(event):
            return changes

        if self._rate.handle_event(event):
            self._spawner.spawns_per_second = self._rate.value
            changes.append(Change(sid, 'rate', self._rate.value))
        if self._mult.handle_event(event):
            self._spawner.rate_multiplier = self._mult.value
            changes.append(Change(sid, 'multiplier', self._mult.value))
        if self._jitter.handle_event(event):
            self._spawner.jitter = self._jitter.value
            changes.append(Change(sid, 'jitter', self._jitter.value))
        return changes


# ═══════════════════════════════════════════════════════════════════════════════
# Top-level Panel
# ═══════════════════════════════════════════════════════════════════════════════

PANEL_W = 400   # new wider panel


class CarPanel:
    """Inspector panel shown when a car is selected (right-click in viewport)."""

    def __init__(self):
        self._car = None
        self._hdr = SectionHeader('Selected Car', collapsed=False)

    def select(self, car) -> None:
        self._car = car

    def layout(self, x: int, y: int, w: int) -> int:
        dy = self._hdr.layout(x, y, w); y += dy; total = dy
        if self._hdr.collapsed or self._car is None:
            return total
        # 7 lines @ 18px each + padding
        return total + 7 * 18 + 8

    def draw(self, surf: pygame.Surface, font: pygame.font.Font) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed or self._car is None:
            return
        c   = self._car
        pad = 6
        x   = self._hdr._rect.x + pad
        y   = self._hdr._rect.bottom + 4
        _full_route = ' > '.join(s.seg_id for s in c.route.segments)
        route_ids = (_full_route if len(_full_route) <= 44
                     else _full_route[:41] + '...')
        lines = [
            (f'Car #{c.car_id}',                           _TEXT),
            (f'State:  {c.state}',                         _TEXT_DIM),
            (f'Seg:    {c.route.current.seg_id if not c.route.finished else "(done)"}', _TEXT_DIM),
            (f'Speed:  {c.speed:.1f} px/s',                _TEXT_DIM),
            (f'Wait:   {c.wait_time:.1f}s',                _TEXT_DIM),
            (f'Trip:   {c.trip_time:.1f}s',                _TEXT_DIM),
            (f'Route:  {route_ids}',                       _TEXT_DIM),
        ]
        for txt, col in lines:
            surf.blit(font.render(txt, True, col), (x, y))
            y += 18

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        if self._hdr.handle_event(event):
            return []
        return []


class StatsPanel:
    """Collapsible section showing aggregate simulation statistics."""

    def __init__(self):
        self._hdr = SectionHeader('Simulation Stats', collapsed=False)

    def layout(self, x: int, y: int, w: int) -> int:
        dy = self._hdr.layout(x, y, w); y += dy; total = dy
        if self._hdr.collapsed:
            return total
        return total + 8 * 18 + 8

    def draw(self, surf: pygame.Surface, font: pygame.font.Font,
             network) -> None:
        self._hdr.draw(surf, font)
        if self._hdr.collapsed or network is None:
            return

        x   = self._hdr._rect.x + 6
        y   = self._hdr._rect.bottom + 4

        n   = network.total_exited
        mn, mx = network.light_wait_range
        avg = network.avg_light_wait
        std = network.std_light_wait
        avg_all = network.average_wait_time
        sim_min = network.sim_time / 60.0

        # Throughput
        tput = (n / sim_min) if sim_min > 0.001 else 0.0

        lines = [
            (f'Sim time:     {network.sim_time:.0f} s  ({sim_min:.1f} min)', _TEXT),
            (f'Exited:       {n}  ({tput:.1f} cars/min)',                    _TEXT_DIM),
            ('-' * 34,                                                        _TEXT_DIM),
            (f'Light wait — avg:  {avg:.1f} s',                              _TEXT),
            (f'           ± std:  {std:.1f} s',                              _TEXT_DIM),
            (f'           min:   {mn:.1f} s',                                _TEXT_DIM),
            (f'           max:   {mx:.1f} s',                                _TEXT_DIM),
            (f'Total wait — avg:  {avg_all:.1f} s  (incl. queuing)',          _TEXT_DIM),
        ]
        for txt, col in lines:
            surf.blit(font.render(txt, True, col), (x, y))
            y += 18

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        if self._hdr.handle_event(event):
            return []
        return []


class Panel:
    """Owns all sub-panels; positioned at (panel_x, 0) within the window."""

    def __init__(self, panel_x: int, height: int, init: dict):
        self.panel_x = panel_x
        self.height  = height
        self._font_sm: pygame.font.Font | None = None

        self.globals  = GlobalControls(init)
        self.inter_pn = IntersectionPanel()
        self.spawn_pn = SpawnerPanel()
        self.car_pn   = CarPanel()
        self.stats_pn = StatsPanel()

        # Selection state
        self.selected_inter   = None
        self.selected_spawner = None
        self.selected_car     = None

        # Scroll
        self._scroll_y   = 0
        self._surf_h     = height * 3   # tall off-screen surface
        self._panel_surf = pygame.Surface((PANEL_W, self._surf_h))

    def init_font(self) -> None:
        # DejaVu Sans has broad Unicode coverage (arrows, symbols, etc.).
        # Fall back through common alternatives to a plain system sans.
        path = (pygame.font.match_font('dejavusans')
                or pygame.font.match_font('liberationsans')
                or pygame.font.match_font('freesans'))
        if path:
            self._font_sm = pygame.font.Font(path, 13)
        else:
            self._font_sm = pygame.font.SysFont('sans', 13)

    @property
    def font(self) -> pygame.font.Font:
        if self._font_sm is None:
            self.init_font()
        return self._font_sm

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def select_intersection(self, inter) -> None:
        self.selected_inter   = inter
        self.selected_spawner = None
        self.inter_pn.select(inter)

    def select_spawner(self, spawner) -> None:
        self.selected_spawner = spawner
        self.selected_inter   = None
        self.spawn_pn.select(spawner)

    def select_car(self, car) -> None:
        self.selected_car     = car
        self.selected_inter   = None
        self.selected_spawner = None
        self.inter_pn.select(None)
        self.spawn_pn.select(None)
        self.car_pn.select(car)

    def deselect(self) -> None:
        self.selected_inter   = None
        self.selected_spawner = None
        self.selected_car     = None
        self.inter_pn.select(None)
        self.spawn_pn.select(None)
        self.car_pn.select(None)

    # ------------------------------------------------------------------
    # Layout + draw
    # ------------------------------------------------------------------

    def _layout_and_draw(self, network, fps: float) -> int:
        """Draw all sub-panels onto _panel_surf; returns total height used."""
        f  = self.font
        s  = self._panel_surf
        w  = PANEL_W
        s.fill(_BG)

        y = 4
        y += self.globals.layout(0, y, w)
        y += 6

        if self.selected_inter is not None:
            y += self.inter_pn.layout(0, y, w)
            y += 6

        if self.selected_spawner is not None:
            y += self.spawn_pn.layout(0, y, w)
            y += 6

        if self.selected_car is not None:
            y += self.car_pn.layout(0, y, w)
            y += 6

        # ── Live stats strip ────────────────────────────────────────
        if network is not None:
            y += 4
            live   = len(network.cars)
            exited = network.total_exited
            mv  = sum(1 for c in network.cars if c.state == 'MOVING')
            wl  = sum(1 for c in network.cars if c.state == 'WAITING_LIGHT')
            wc  = sum(1 for c in network.cars if c.state == 'WAITING_CAR')
            wk  = sum(1 for c in network.cars if c.state == 'WAITING_CONFLICT')
            for ln, col in [
                (f'Live: {live}  Exited: {exited}  FPS: {fps:.0f}', _TEXT),
                (f'Moving:{mv}  Light:{wl}  Car:{wc}  Conflict:{wk}', _TEXT_DIM),
            ]:
                s.blit(f.render(ln, True, col), (6, y)); y += 18
            y += 4

        # ── Stats panel ─────────────────────────────────────────────────
        y += self.stats_pn.layout(0, y, w)
        y += 6

        # Draw passes
        self.globals.draw(s, f)
        if self.selected_inter is not None:
            self.inter_pn.draw(s, f, network)
        if self.selected_spawner is not None:
            self.spawn_pn.draw(s, f, network)
        if self.selected_car is not None:
            self.car_pn.draw(s, f)
        self.stats_pn.draw(s, f, network)

        return y

    def draw(self, screen: pygame.Surface, network=None, fps: float = 0.0) -> None:
        total_h = self._layout_and_draw(network, fps)
        # Clamp scroll
        max_scroll = max(0, total_h - self.height + 20)
        self._scroll_y = max(0, min(self._scroll_y, max_scroll))

        # Blit visible slice
        pygame.draw.rect(screen, _BG,
                         pygame.Rect(self.panel_x, 0, PANEL_W, self.height))
        screen.blit(self._panel_surf,
                    (self.panel_x, 0),
                    pygame.Rect(0, self._scroll_y, PANEL_W, self.height))

        # Scroll indicator
        if max_scroll > 0:
            frac = self._scroll_y / max_scroll
            bar_h = max(20, int(self.height * self.height / total_h))
            bar_y = int(frac * (self.height - bar_h))
            pygame.draw.rect(screen, _BORDER,
                             pygame.Rect(self.panel_x + PANEL_W - 4, bar_y, 4, bar_h))

    # ------------------------------------------------------------------
    # Event handling
    # ------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> list[Change]:
        # Translate absolute screen pos → panel-surface pos (accounting for scroll).
        if hasattr(event, 'pos'):
            ox, oy = event.pos
            if ox < self.panel_x:
                return []   # click was in viewport
            rel = (ox - self.panel_x, oy + self._scroll_y)
            event = _repatch_pos(event, rel)

        # Scroll wheel inside panel
        if event.type == pygame.MOUSEWHEEL:
            if pygame.mouse.get_pos()[0] >= self.panel_x:
                self._scroll_y = max(0, self._scroll_y - event.y * 20)
                return []

        changes: list[Change] = []
        changes += self.globals.handle_event(event)
        changes += self.inter_pn.handle_event(event)
        changes += self.spawn_pn.handle_event(event)
        changes += self.car_pn.handle_event(event)
        changes += self.stats_pn.handle_event(event)
        return changes

    # ------------------------------------------------------------------
    # Hit-testing helpers (called from main.py for viewport clicks)
    # ------------------------------------------------------------------

    @staticmethod
    def inter_at(grid, screen_pos: tuple[int, int], camera) -> Any | None:
        """Return the Intersection2 whose box contains screen_pos, or None."""
        for col in grid:
            for inter in col:
                b  = inter.box_half
                sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
                size   = max(4, int(camera.scale(b * 2)))
                if pygame.Rect(sx, sy, size, size).collidepoint(screen_pos):
                    return inter
        return None

    @staticmethod
    def spawner_at(spawners: list, screen_pos: tuple[int, int],
                   camera, radius: int = 14) -> Any | None:
        """Return the spawner whose entry dot is within *radius* screen px."""
        for sp in spawners:
            wx, wy = sp.entry.waypoints[0]
            sx, sy = camera.world_to_screen(wx, wy)
            dx, dy = screen_pos[0] - sx, screen_pos[1] - sy
            if dx * dx + dy * dy <= radius * radius:
                return sp
        return None

    @staticmethod
    def car_at(network, screen_pos: tuple[int, int],
               camera, radius: int = 10) -> Any | None:
        """Return the car whose dot is within *radius* screen px of screen_pos."""
        from renderer import CAR_RADIUS
        for car in network.cars:
            wx, wy = car.world_pos
            sx, sy = camera.world_to_screen(wx, wy)
            dx, dy = screen_pos[0] - sx, screen_pos[1] - sy
            r = max(CAR_RADIUS + 3, int(camera.scale(CAR_RADIUS) + 3))
            if dx * dx + dy * dy <= r * r:
                return car
        return None


# ── Utility ───────────────────────────────────────────────────────────────────

def _repatch_pos(event: pygame.event.Event, new_pos: tuple) -> pygame.event.Event:
    """Return a shallow copy of *event* with pos replaced by *new_pos*."""
    d = event.__dict__.copy()
    d['pos'] = new_pos
    new_ev = pygame.event.Event(event.type, d)
    return new_ev
