"""phases2.py — Signal phase management for v2 intersections.

A PhaseManager owns a set of named SignalGroups and cycles through a list of
phases, each specifying the target state for every group.

Transition sequence:
    GREEN (variable) → YELLOW (yellow_time s) → ALL-RED (clearance_time s)
                     → next GREEN …

Three timing *schemes* control when the green phase ends:
  'fixed'             — after exactly green_time seconds (default).
  'adaptive'          — between min_green and max_green; switches early when
                        current phase has no demand or next phase has more
                        waiting cars.
  'actuated'          — after min_green a gap-out timer runs; green ends when
                        no car has been detected within gap_time seconds (max
                        capped by max_green).
  'max_pressure'      — approach queue minus departure backlog; switch when
                        the next phase's net pressure exceeds the current's by
                        _MP_RATIO (hysteresis prevents rapid oscillation).
  'sotl'              — Self-Organising Traffic Lights: gap-out logic (same as
                        actuated) PLUS the red-side queue must have grown to at
                        least kappa vehicles before a switch is allowed.
  'demand_responsive' — Webster optimal cycle C = (1.5L+5)/(1-Y); green split
                        proportional to demand.  Recomputed every cycle.

For schemes that measure demand, pass cars_ref=network.cars at construction
or assign it later; if None the manager falls back to 'fixed' behaviour.
"""

from __future__ import annotations
from network import SignalGroup

# Pixels before stop line where the virtual loop detector sits.
_DETECTOR_DIST: float = 80.0

# max_pressure: next phase must exceed current pressure by this ratio to trigger.
_MP_RATIO: float = 1.2

# All timing schemes supported by PhaseManager.
SCHEMES = ('fixed', 'adaptive', 'actuated', 'max_pressure', 'sotl', 'demand_responsive')


class PhaseManager:
    """Phase cycler supporting fixed, adaptive, and actuated timing.

    Parameters
    ----------
    signal_groups : {name: SignalGroup}
    phases        : [{name: 'RED'|'YELLOW'|'GREEN'}, ...]
    green_time    : nominal green time used by 'fixed' and as max_green
                    default for other schemes.
    yellow_time   : seconds of yellow before all-red.
    clearance_time: seconds of all-red between phases.
    scheme        : 'fixed' | 'adaptive' | 'actuated'
    min_green     : minimum enforced green time (adaptive/actuated).
    max_green     : maximum green time before forced switch (adaptive/actuated).
    gap_time      : gap-out threshold in seconds (actuated only).
    cars_ref      : reference to network.cars list; updated externally.
    """

    def __init__(
        self,
        signal_groups: dict[str, SignalGroup],
        phases: list[dict[str, str]],
        green_time: float     = 25.0,
        yellow_time: float    = 3.0,
        clearance_time: float = 1.5,
        scheme: str           = 'fixed',
        min_green: float      = 5.0,
        max_green: float      = 0.0,    # 0 → defaults to green_time
        gap_time: float       = 3.0,
        cars_ref: list | None = None,
        # --- new scheme parameters ---
        kappa: float          = 5.0,    # sotl: min red-queue size before switch
        saturation: float     = 15.0,   # demand_responsive: cars = full demand
        departure_segs: list | None = None,  # max_pressure per-phase depart lists
        offset: float         = 0.0,    # coordination offset, seconds
    ):
        if not phases:
            raise ValueError("PhaseManager needs at least one phase")
        self.signal_groups  = signal_groups
        self.phases         = phases
        self.green_time     = green_time
        self.yellow_time    = yellow_time
        self.clearance_time = clearance_time
        self.scheme         = scheme
        self.min_green      = min_green
        self.max_green      = max_green if max_green > 0 else green_time
        self.gap_time       = gap_time
        self.cars_ref: list = cars_ref if cars_ref is not None else []
        self.kappa          = kappa
        self.saturation     = saturation
        self.departure_segs = departure_segs  # list[list[LaneSegment]] or None

        self._phase_idx: int   = 0
        self._sub_state: str   = 'GREEN'   # 'GREEN' | 'YELLOW' | 'CLEARANCE'
        self._timer: float     = 0.0
        self._offset: float    = 0.0
        self._gap_timer: float = 0.0       # time since last detector hit
        self._dr_green: float  = green_time  # demand_responsive computed green

        # Apply the initial phase immediately.
        self._apply_phase(0)
        if offset:
            self.offset = offset

    # ------------------------------------------------------------------
    # State-transition helpers
    # ------------------------------------------------------------------

    def _apply_phase(self, idx: int) -> None:
        """Set every signal group to the state defined for phase *idx*."""
        phase_def = self.phases[idx]
        for name, sg in self.signal_groups.items():
            sg.set_state(phase_def.get(name, 'RED'))

    def _to_yellow(self) -> None:
        """Turn GREEN signals YELLOW; leave RED signals unchanged."""
        for sg in self.signal_groups.values():
            if sg.state == 'GREEN':
                sg.set_state('YELLOW')

    def _to_all_red(self) -> None:
        for sg in self.signal_groups.values():
            sg.set_state('RED')

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Demand helpers  (adaptive / actuated)
    # ------------------------------------------------------------------

    def _green_sgs_for(self, phase_idx: int) -> set:
        """Return the set of SignalGroup objects that are GREEN in *phase_idx*."""
        return {
            self.signal_groups[name]
            for name, state in self.phases[phase_idx].items()
            if state == 'GREEN'
        }

    def _demand_for(self, phase_idx: int) -> int:
        """Count cars whose stop-line signal is in the green group of *phase_idx*."""
        sgs = self._green_sgs_for(phase_idx)
        return sum(
            1 for c in self.cars_ref
            if not c.route.finished and c.route.current.signal_group in sgs
        )

    def _car_at_detector(self) -> bool:
        """True if any car is within _DETECTOR_DIST of its stop line on
        a currently-green approach (resets the actuated gap timer)."""
        sgs = self._green_sgs_for(self._phase_idx)
        for c in self.cars_ref:
            if c.route.finished:
                continue
            seg = c.route.current
            if seg.signal_group in sgs and seg.stop_line_dist is not None:
                dist_to_line = seg.stop_line_dist - c.dist_along
                if 0.0 <= dist_to_line <= _DETECTOR_DIST:
                    return True
        return False

    def _departure_backlog(self, phase_idx: int) -> int:
        """Count cars currently on the departure segments for *phase_idx*.

        Used by max_pressure to discount pressure on congested exits.
        Returns 0 if departure_segs was not provided.
        """
        if not self.departure_segs or phase_idx >= len(self.departure_segs):
            return 0
        dep_set = set(id(s) for s in self.departure_segs[phase_idx])
        return sum(
            1 for c in self.cars_ref
            if not c.route.finished and id(c.route.current) in dep_set
        )

    def _compute_dr_green(self, next_idx: int) -> float:
        """Webster optimal green time for *next_idx* phase.

        C_opt = (1.5L + 5) / (1 - Y)  where L = total lost time per cycle,
        Y = sum of phase demand / saturation.  Green split ∝ demand.
        """
        cur_idx = self._phase_idx  # phase still in CLEARANCE
        L = len(self.phases) * (self.yellow_time + self.clearance_time)
        sat = max(1.0, self.saturation)
        y_next = min(0.95, self._demand_for(next_idx) / sat)
        y_cur  = min(0.95, self._demand_for(cur_idx)  / sat)
        Y = y_next + y_cur
        if Y <= 1e-6:
            return self.green_time
        C = (1.5 * L + 5.0) / max(0.05, 1.0 - min(0.95, Y))
        g = (C - L) * y_next / Y
        return float(max(self.min_green, min(self.max_green, g)))

    def _should_leave_green(self) -> bool:
        """Return True when the current green phase should end."""
        if self.scheme == 'fixed' or not self.cars_ref:
            return self._timer >= self.green_time

        # All non-fixed schemes respect hard min/max bounds.
        if self._timer < self.min_green:
            return False
        if self._timer >= self.max_green:
            return True

        nxt = (self._phase_idx + 1) % len(self.phases)

        if self.scheme == 'adaptive':
            cur_q  = self._demand_for(self._phase_idx)
            next_q = self._demand_for(nxt)
            # Switch if nothing left to serve OR next phase has more demand.
            return cur_q == 0 or next_q > cur_q

        if self.scheme == 'actuated':
            return self._gap_timer >= self.gap_time

        if self.scheme == 'max_pressure':
            cur_p  = (self._demand_for(self._phase_idx)
                      - self._departure_backlog(self._phase_idx))
            next_p = self._demand_for(nxt) - self._departure_backlog(nxt)
            # Switch only when next pressure exceeds current by the hysteresis ratio.
            return next_p > cur_p * _MP_RATIO

        if self.scheme == 'sotl':
            # Gap-out like actuated, but also require red-queue reached kappa.
            red_queue = self._demand_for(nxt)
            return self._gap_timer >= self.gap_time and red_queue >= self.kappa

        if self.scheme == 'demand_responsive':
            return self._timer >= self._dr_green

        # Fallback to fixed behaviour.
        return self._timer >= self.green_time

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Coordination offset
    # ------------------------------------------------------------------

    @property
    def cycle_length(self) -> float:
        """Nominal seconds for one full pass through every phase."""
        return len(self.phases) * (self.green_time + self.yellow_time
                                   + self.clearance_time)

    @property
    def offset(self) -> float:
        """Phase offset relative to a notional network-wide clock.

        Offsets are what couple neighbouring intersections into one system
        rather than a row of independent ones.  Getting them right is what
        creates a green wave; getting them wrong can be worse than no
        coordination at all.  Adjustable live, because the interesting thing
        is sweeping it and watching the corridor respond.
        """
        return self._offset

    @offset.setter
    def offset(self, value: float) -> None:
        cycle = self.cycle_length
        if cycle <= 0.0:
            self._offset = 0.0
            return
        value = value % cycle
        delta = value - self._offset
        self._offset = value
        # Shift the running clock so the change takes effect immediately
        # rather than at the top of the next cycle.
        self._advance_clock(delta)

    def _advance_clock(self, seconds: float) -> None:
        """Fast-forward (or rewind) the phase clock by *seconds*."""
        if seconds == 0.0:
            return
        if seconds < 0.0:
            seconds += self.cycle_length
        # Step in small increments so every sub-state transition still fires.
        step = 0.25
        remaining = seconds
        while remaining > 0.0:
            self.update(min(step, remaining))
            remaining -= step

    def update(self, dt: float) -> None:
        """Advance the phase clock by *dt* seconds."""
        self._timer += dt

        if self._sub_state == 'GREEN':
            # Actuated + SOTL: maintain gap timer after min_green.
            if self.scheme in ('actuated', 'sotl') and self._timer >= self.min_green:
                if self._car_at_detector():
                    self._gap_timer = 0.0
                else:
                    self._gap_timer += dt

            if self._should_leave_green():
                self._timer     = 0.0
                self._gap_timer = 0.0
                self._to_yellow()
                self._sub_state = 'YELLOW'

        elif self._sub_state == 'YELLOW':
            if self._timer >= self.yellow_time:
                self._timer -= self.yellow_time
                self._to_all_red()
                self._sub_state = 'CLEARANCE'

        elif self._sub_state == 'CLEARANCE':
            if self._timer >= self.clearance_time:
                self._timer -= self.clearance_time
                next_idx = (self._phase_idx + 1) % len(self.phases)
                # demand_responsive: compute the next phase's green time NOW,
                # while we still have queue measurements from both phases.
                if self.scheme == 'demand_responsive' and self.cars_ref:
                    self._dr_green = self._compute_dr_green(next_idx)
                self._phase_idx = next_idx
                self._apply_phase(self._phase_idx)
                self._sub_state = 'GREEN'

    @property
    def phase_label(self) -> str:
        """Human-readable label for the HUD."""
        return f'Phase {self._phase_idx}  [{self._sub_state}]  [{self.scheme}]'

    @property
    def time_remaining(self) -> float:
        """Seconds left in the current sub-state."""
        if self._sub_state == 'GREEN':
            if self.scheme == 'fixed':
                cap = self.green_time
            elif self.scheme == 'demand_responsive':
                cap = self._dr_green
            else:
                cap = self.max_green
            return max(0.0, cap - self._timer)
        if self._sub_state == 'YELLOW':
            return max(0.0, self.yellow_time - self._timer)
        return max(0.0, self.clearance_time - self._timer)

    def __repr__(self) -> str:
        return (f'PhaseManager(phase={self._phase_idx}, '
                f'sub={self._sub_state}, t={self._timer:.1f}s)')
