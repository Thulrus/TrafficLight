"""car2.py — Route-based Car with IDM-lite car-following model.

Position is stored as (route.current_segment, dist_along) so a car is always
on the lane graph.  Blocking detection is a spatial forward scan over ALL cars
in the network, not just cars in the same queue.
"""

from __future__ import annotations
import math
import random
from typing import TYPE_CHECKING

from network import LaneSegment

if TYPE_CHECKING:
    from network import ConflictZone, SignalGroup

# How wide a lane "shadow" to accept when searching for cars ahead.
# Cars more than this many pixels laterally displaced are in a different lane.
_LANE_HALF_W: float = 14.0

# How far into the NEXT segment to look for blocked cars (cross-boundary scan).
_LOOKAHEAD_PX: float = 100.0


class Route:
    """An ordered list of LaneSegments from spawn to exit.

    Optional lazy extension
    -----------------------
    When ``extender`` is set to a callable, it is invoked the moment the car
    enters its last known segment (a departure from an intersection).  The
    callable receives that departure segment and must return a list of
    LaneSegments to append (the next hop), or an empty list at grid edges.

    This means exit-weight changes on any intersection take effect for every
    car that hasn't yet committed to traversing that intersection — typically
    within one intersection-traversal time (~3–6 s at normal speeds).
    """

    def __init__(self, segments: list[LaneSegment]):
        if not segments:
            raise ValueError("Route must have at least one segment")
        self.segments = segments
        self.idx = 0
        self.extender = None   # Callable[[LaneSegment], list] | None

    @property
    def current(self) -> LaneSegment:
        return self.segments[self.idx]

    @property
    def finished(self) -> bool:
        return self.idx >= len(self.segments)

    def advance(self) -> bool:
        """Step to the next segment.  Returns True if the route continues."""
        # Ask the extender for more segments BEFORE stepping off the current
        # one.  Because advance() is called the moment the car physically exits
        # a segment, firing here means:
        #   - For an approach segment: the turn choice is made at the stop line
        #     (latest possible moment — live exit_weights are always used).
        #   - For a departure segment: bridges to the next intersection's
        #     approach, box, and departure using that intersection's live weights.
        # This eliminates the old behaviour where the first hop was committed
        # at spawn time, making weight changes take effect for any car that
        # hasn't yet reached the stop line of the intersection in question.
        if (self.extender is not None
                and self.idx == len(self.segments) - 1):
            extra = self.extender(self.current)
            if extra:
                self.segments.extend(extra)
        self.idx += 1
        return not self.finished

    def __repr__(self) -> str:
        segs = '→'.join(s.seg_id for s in self.segments)
        return f'Route([{segs}], idx={self.idx})'


class Car:
    """A single vehicle travelling the lane graph under IDM-lite dynamics.

    IDM-lite acceleration law (Treiber 2000, simplified):

        a_free  = ACC * (1 − (v/v0)⁴)
        a_inter = ACC * (s* / gap)²           # braking term
        a       = a_free − a_inter

        s* = MIN_GAP + v·TIME_GAP + v·(v−v_lead) / (2·√(ACC·DEC))

    When there is no blocker ahead: a = a_free only.
    A red stop line is treated as a stationary lead vehicle (v_lead = 0).
    """

    # IDM parameters — tuned so 120 px/s ≈ comfortable cruise on a 200 px-wide road.
    MAX_SPEED: float = 120.0   # px/s
    ACC: float       = 80.0    # px/s²  comfortable acceleration
    DEC: float       = 150.0   # px/s²  comfortable deceleration
    MIN_GAP: float   = 12.0    # px     minimum bumper-to-bumper gap
    TIME_GAP: float  = 1.2     # s      desired time headway
    RADIUS: float    = 5.0     # px     visual / collision radius

    _next_id: int = 0

    def __init__(self, route: Route):
        self.car_id: int = Car._next_id
        Car._next_id += 1

        self.route = route
        self.dist_along: float = 0.0

        # Per-car driving-style variation (±25 % speed; wide time-gap spread
        # gives a realistic mix of patient and aggressive drivers).
        self.max_speed: float = self.MAX_SPEED * random.uniform(0.75, 1.25)
        self.time_gap:  float = self.TIME_GAP  * random.uniform(0.65, 1.50)
        self.acc:       float = self.ACC       * random.uniform(0.75, 1.25)
        self.dec:       float = self.DEC       * random.uniform(0.75, 1.25)
        self.speed: float = 0.0

        # Diagnostics — updated every tick.
        self.state: str = 'MOVING'
        # 'MOVING' | 'WAITING_CAR' | 'WAITING_LIGHT' | 'WAITING_CONFLICT'
        self.blocker = None   # Car | 'SIGNAL' | ConflictZone | None

        self.wait_time: float       = 0.0   # total time at speed < 1 px/s
        self.light_wait_time: float = 0.0   # time blocked specifically by signals
        self.trip_time: float       = 0.0
        self.spawner_id: str | None = None

    # ------------------------------------------------------------------
    # Position queries
    # ------------------------------------------------------------------

    @property
    def world_pos(self) -> tuple[float, float]:
        if self.route.finished:
            return (0.0, 0.0)
        return self.route.current.pos_at(self.dist_along)

    @property
    def direction(self) -> tuple[float, float]:
        if self.route.finished:
            return (1.0, 0.0)
        return self.route.current.direction_at(self.dist_along)

    # ------------------------------------------------------------------
    # Blocking detection
    # ------------------------------------------------------------------

    def _scan_ahead(self, all_cars: list[Car]) -> tuple[Car | None, float]:
        """Find the nearest car ahead on the current segment OR the next one.

        Returns (blocker_car, gap_px) where gap is bumper-to-bumper distance,
        or (None, inf) when the road ahead is clear.

        Same-segment:  lateral displacement check (_LANE_HALF_W) is applied.
        Next-segment:  cars within _LOOKAHEAD_PX of the segment start are also
                       considered, enabling smooth braking across the boundary.
        """
        seg = self.route.current
        my_dist = self.dist_along
        dx, dy = self.direction
        my_x, my_y = self.world_pos

        best_gap = float('inf')
        best_car: Car | None = None

        # --- Same segment ---
        for other in all_cars:
            if other is self:
                continue
            if other.route.finished or other.route.current is not seg:
                continue
            ahead = other.dist_along - my_dist
            if ahead <= 0:
                continue
            # Lateral check: perpendicular component of offset vector.
            ox, oy = other.world_pos
            lateral = abs(-(oy - my_y) * dx + (ox - my_x) * dy)
            if lateral > _LANE_HALF_W:
                continue
            gap = ahead - 2 * self.RADIUS
            if gap < best_gap:
                best_gap = gap
                best_car = other

        # --- Cross-boundary lookahead into the next segment ---
        dist_to_end = seg.length_px - my_dist
        next_idx = self.route.idx + 1
        if next_idx < len(self.route.segments):
            next_seg = self.route.segments[next_idx]
            for other in all_cars:
                if other is self:
                    continue
                if other.route.finished or other.route.current is not next_seg:
                    continue
                if other.dist_along > _LOOKAHEAD_PX:
                    continue   # too far into next segment to affect us yet
                gap = dist_to_end + other.dist_along - 2 * self.RADIUS
                if gap < best_gap:
                    best_gap = gap
                    best_car = other

        return (best_car, best_gap)

    def _signal_gap(self) -> float:
        """Return distance to a red/yellow stop line on the current segment.

        Both RED and YELLOW are treated as 'must stop' targets so that IDM
        can decide whether the car can physically stop in time (it will run
        the light at high speed / short gap — just like real traffic).
        Only GREEN returns inf (no braking needed).
        """
        seg = self.route.current
        if seg.stop_line_dist is None or seg.signal_group is None:
            return float('inf')
        if seg.signal_group.state == 'GREEN':
            return float('inf')
        gap = seg.stop_line_dist - self.dist_along
        # Only brake if we haven't already crossed the stop line.
        return gap if gap > -self.RADIUS else float('inf')

    def _conflict_gap(self) -> float:
        """Return 0 if any upcoming conflict zone on this segment is blocked,
        else inf.  (Full gap-based logic replaces this in Stage 3.)"""
        seg = self.route.current
        for cz in seg.conflict_zones:
            # Is the conflict zone ahead of us?
            cz_x, cz_y = cz.center
            # Project onto our forward direction to get longitudinal position.
            my_x, my_y = self.world_pos
            dx, dy = self.direction
            fwd = (cz_x - my_x) * dx + (cz_y - my_y) * dy
            if fwd < 0:         # already behind us
                continue
            if fwd > 80:        # too far ahead to worry yet
                continue
            if cz.is_blocked_for(self):
                return 0.0      # treat as zero gap — stop now
        return float('inf')

    # ------------------------------------------------------------------
    # IDM-lite
    # ------------------------------------------------------------------

    def _idm_acc(self, gap: float, lead_speed: float) -> float:
        v    = self.speed
        v0   = self.max_speed
        s_st = (self.MIN_GAP
                + max(0.0, v * self.time_gap
                      + v * (v - lead_speed) / (2.0 * math.sqrt(self.acc * self.dec))))
        return self.acc * (1.0 - (v / max(0.1, v0)) ** 4
                           - (s_st / max(0.5, gap)) ** 2)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, dt: float, all_cars: list[Car]) -> bool:
        """Advance the car by *dt* seconds.

        Returns True if the car has exited the network (caller removes it).
        """
        self.trip_time += dt

        # ── Eager route pre-planning for cross-boundary lookahead ──────────
        # When the car is within _LOOKAHEAD_PX of the end of its last known
        # segment (approach or departure), invoke the extender NOW — before
        # _scan_ahead — so that the upcoming box/approach segment is visible
        # for the forward-distance check.  The extender reads exit_weights at
        # this moment (≈ 0.8 s before the stop line at full speed), making the
        # turn choice nearly as live as it can be without position-tracking.
        if (not self.route.finished
                and self.route.extender is not None
                and self.route.idx == len(self.route.segments) - 1):
            seg = self.route.current
            if seg.length_px - self.dist_along <= _LOOKAHEAD_PX:
                extra = self.route.extender(seg)
                if extra:
                    self.route.segments.extend(extra)

        # --- Determine effective gap and lead speed ---
        car_blocker, car_gap = self._scan_ahead(all_cars)
        sig_gap               = self._signal_gap()
        cfl_gap               = self._conflict_gap()

        eff_gap    = float('inf')
        lead_speed = 0.0

        if car_gap < eff_gap:
            eff_gap    = car_gap
            lead_speed = car_blocker.speed
            self.blocker = car_blocker
            self.state   = 'WAITING_CAR'

        if sig_gap < eff_gap:
            eff_gap    = sig_gap
            lead_speed = 0.0
            self.blocker = 'SIGNAL'
            self.state   = 'WAITING_LIGHT'

        if cfl_gap < eff_gap:
            eff_gap    = cfl_gap
            lead_speed = 0.0
            self.blocker = 'CONFLICT'
            self.state   = 'WAITING_CONFLICT'

        if eff_gap == float('inf'):
            self.blocker = None
            self.state   = 'MOVING'

        # --- Acceleration ---
        if eff_gap == float('inf'):
            acc = self.acc * (1.0 - (self.speed / max(0.1, self.max_speed)) ** 4)
        else:
            acc = self._idm_acc(eff_gap, lead_speed)

        self.speed = max(0.0, min(self.max_speed, self.speed + acc * dt))

        if self.speed < 1.0:
            self.wait_time += dt
        if self.state == 'WAITING_LIGHT':
            self.light_wait_time += dt

        # --- Register in conflict zones (for Stage 3 occupancy checks) ---
        wx, wy = self.world_pos
        all_zones = (self.route.current.conflict_zones
                     + self.route.current.occupancy_zones)
        for cz in all_zones:
            if cz.contains((wx, wy)):
                if self not in cz.occupants:
                    cz.occupants.append(self)

        # --- Advance position ---
        self.dist_along += self.speed * dt

        # --- Segment transition ---
        seg = self.route.current
        if self.dist_along >= seg.length_px:
            overshoot = self.dist_along - seg.length_px
            if self.route.advance():
                self.dist_along = overshoot
            else:
                return True  # Exited the network

        return False

    def __repr__(self) -> str:
        return (f'Car(id={self.car_id}, seg={self.route.current.seg_id!r}, '
                f'dist={self.dist_along:.0f}, speed={self.speed:.1f}, '
                f'state={self.state})')
