"""SimUI — control panel built with pygame_gui 0.5.x.

Layout (right-hand panel, SIM_WIDTH … WINDOW_WIDTH):
  Traffic Density section  — global + per-direction sliders
  Signal Control section   — scheme dropdown, sim-speed dropdown
  Action buttons           — Pause / Reset
  Statistics section       — live readout updated every frame
"""

import pygame
import pygame_gui
from pygame_gui.elements import UIHorizontalSlider, UILabel, UIButton, UIDropDownMenu

from typing import Any

from const import SIM_WIDTH, PANEL_WIDTH

# ── layout constants ──────────────────────────────────────────────────────────
_PAD   = 10        # outer padding
_LH    = 22        # label height
_SH    = 32        # slider / dropdown height
_BH    = 36        # button height
_GAP   = 6         # gap between elements
_SEC   = 14        # extra gap before a new section

_EX    = SIM_WIDTH + _PAD               # element left edge
_EW    = PANEL_WIDTH - _PAD * 2        # element width
_BW    = (_EW - _GAP) // 2             # half-width for paired buttons


def _r(y: int, h: int) -> pygame.Rect:
    """Return a Rect at the standard element x position."""
    return pygame.Rect(_EX, y, _EW, h)


def _br(y: int, side: int) -> pygame.Rect:
    """Return a half-width Rect for left (0) or right (1) button."""
    return pygame.Rect(_EX + side * (_BW + _GAP), y, _BW, _BH)


# ── SPEED_MAP — maps dropdown text → simulation speed multiplier ──────────────
SPEED_MAP: dict[str, float] = {
    '0.25×': 0.25,
    '0.5×':  0.5,
    '1×':    1.0,
    '2×':    2.0,
    '5×':    5.0,
}

# ── SCHEME_MAP — maps dropdown text → PhaseManager.scheme string ─────────────
SCHEME_MAP: dict[str, str] = {
    'Adaptive':    'adaptive',
    'Fixed Time':  'fixed_time',
    'Green Wave':  'green_wave',
}


class SimUI:
    """Owns all pygame_gui elements that make up the right-hand control panel."""

    def __init__(self, manager: pygame_gui.UIManager):
        self._manager = manager
        self._paused     = False
        self._speed      = 1.0
        self._scheme     = 'Adaptive'
        self._grid_rows  = 1
        self._grid_cols  = 1

        # Container for every element so we can look them up later.
        self._e: dict[str, Any] = {}
        self._build()

    # ── construction ──────────────────────────────────────────────────────────

    def _lbl(self, y: int, text: str) -> UILabel:
        return UILabel(_r(y, _LH), text, self._manager)

    def _slider(self, y: int, start: float = 1.0) -> UIHorizontalSlider:
        return UIHorizontalSlider(_r(y, _SH), start, (0.0, 3.0), self._manager)

    def _build(self):
        e = self._e
        y = _PAD

        # ── Traffic Density ───────────────────────────────────────────────────
        e['hdr_density'] = self._lbl(y, '── Traffic Density ──')
        y += _LH + _GAP

        e['lbl_global'] = self._lbl(y, 'Global:')
        y += _LH + 2
        e['sl_global'] = self._slider(y)
        y += _SH + _GAP + _SEC

        for direction in ('North', 'South', 'East', 'West'):
            key = direction[0]
            e[f'lbl_{key}'] = self._lbl(y, f'{direction}:')
            y += _LH + 2
            e[f'sl_{key}'] = self._slider(y)
            y += _SH + _GAP

        y += _SEC

        # ── Signal Control ────────────────────────────────────────────────────
        e['hdr_signal'] = self._lbl(y, '── Signal Control ──')
        y += _LH + _GAP

        e['lbl_scheme'] = self._lbl(y, 'Phase Scheme:')
        y += _LH + 2
        e['dd_scheme'] = UIDropDownMenu(
            list(SCHEME_MAP.keys()), 'Adaptive', _r(y, _SH), self._manager)
        y += _SH + _GAP + _SEC

        e['lbl_speed'] = self._lbl(y, 'Sim Speed:')
        y += _LH + 2
        e['dd_speed'] = UIDropDownMenu(
            list(SPEED_MAP.keys()), '1×', _r(y, _SH), self._manager)
        y += _SH + _GAP + _SEC

        # ── Action Buttons ────────────────────────────────────────────────────
        e['btn_pause'] = UIButton(_br(y, 0), 'Pause', self._manager)
        e['btn_reset'] = UIButton(_br(y, 1), 'Reset', self._manager)
        y += _BH + _GAP + _SEC

        # ── Grid Layout ───────────────────────────────────────────────────────
        e['hdr_grid'] = self._lbl(y, '── Grid Layout ──')
        y += _LH + _GAP
        e['lbl_rowcol'] = self._lbl(y, 'Rows / Cols:')
        y += _LH + 2
        e['dd_rows'] = UIDropDownMenu(['1','2','3','4'], '1', _br(y, 0), self._manager)
        e['dd_cols'] = UIDropDownMenu(['1','2','3','4'], '1', _br(y, 1), self._manager)
        y += _SH + _GAP
        e['lbl_spacing'] = self._lbl(y, 'Spacing (px):')
        y += _LH + 2
        e['sl_spacing'] = UIHorizontalSlider(_r(y, _SH), 300, (150, 500), self._manager)
        y += _SH + _GAP + _SEC

        # ── Statistics ────────────────────────────────────────────────────────
        e['hdr_stats']  = self._lbl(y, '── Statistics ──')
        y += _LH + _GAP
        e['stat_wait']   = self._lbl(y, 'Avg Wait:   --')
        y += _LH + 2
        e['stat_cars']   = self._lbl(y, 'Total Cars: 0')
        y += _LH + 2
        e['stat_active'] = self._lbl(y, 'Active Cars: 0')
        y += _LH + 2
        e['stat_phase']  = self._lbl(y, 'Phase: --')

    # ── public properties ─────────────────────────────────────────────────────

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def scheme(self) -> str:
        """Returns the UI scheme name ('Adaptive' or 'Fixed Time')."""
        return self._scheme

    def get_spawn_multiplier(self, direction: str) -> float:
        """Combined spawn multiplier for a direction letter (N/S/E/W)."""
        global_mult = self._e['sl_global'].get_current_value()
        dir_mult    = self._e[f'sl_{direction}'].get_current_value()
        return global_mult * dir_mult

    # ── event handling ────────────────────────────────────────────────────────

    def process_event(self, event: pygame.event.Event) -> None:
        """Handle UI-sourced events (button presses, dropdown changes)."""
        if event.type != pygame.USEREVENT:
            return

        if event.user_type == pygame_gui.UI_BUTTON_PRESSED:
            if event.ui_element is self._e['btn_pause']:
                self._paused = not self._paused
                self._e['btn_pause'].set_text('Resume' if self._paused else 'Pause')

        elif event.user_type == pygame_gui.UI_DROP_DOWN_MENU_CHANGED:
            if event.ui_element is self._e['dd_scheme']:
                self._scheme = event.text
            elif event.ui_element is self._e['dd_speed']:
                self._speed = SPEED_MAP.get(event.text, 1.0)
            elif event.ui_element is self._e['dd_rows']:
                self._grid_rows = int(event.text)
            elif event.ui_element is self._e['dd_cols']:
                self._grid_cols = int(event.text)

    def should_reset(self, event: pygame.event.Event) -> bool:
        """Returns True if the Reset button was pressed."""
        return (event.type == pygame.USEREVENT
                and event.user_type == pygame_gui.UI_BUTTON_PRESSED
                and event.ui_element is self._e['btn_reset'])

    @property
    def grid_rows(self) -> int:
        return self._grid_rows

    @property
    def grid_cols(self) -> int:
        return self._grid_cols

    @property
    def grid_spacing(self) -> int:
        return int(self._e['sl_spacing'].get_current_value())

    # ── per-frame update ──────────────────────────────────────────────────────

    def update_stats(self, world) -> None:
        """Refresh the statistics labels from the current world state."""
        avg    = world.average_wait_time
        total  = world.total_cars
        ixs    = world.all_intersections
        active = sum(len(q) for ix in ixs for q in ix.car_queues.values())
        first  = ixs[0]
        phase  = (first.phase_manager.current_phase.name
                  if first.phase_manager.current_phase else '--')

        self._e['stat_wait'].set_text(f'Avg Wait:   {avg:.1f} s')
        self._e['stat_cars'].set_text(f'Total Cars: {total}')
        self._e['stat_active'].set_text(f'Active Cars: {active}')
        self._e['stat_phase'].set_text(f'Phase: {phase}')
