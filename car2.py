"""car2.py — Route-based Car with IDM-lite car-following model.

Position is stored as (route.current_segment, dist_along) so a car is always
on the lane graph.  Blocking detection uses the network's per-segment spatial
index, so a car sees whatever is genuinely in front of it regardless of which
queue or approach that car came from.
"""

from __future__ import annotations
import math
import random
from bisect import bisect_right
from typing import TYPE_CHECKING

from network import LaneSegment

if TYPE_CHECKING:
    from network import ConflictZone, SignalGroup

# How far into the NEXT segment to look for blocked cars (cross-boundary scan).
_LOOKAHEAD_PX: float = 100.0

# How close to the end of a segment a car must be before it starts watching
# the other movements converging on the same successor.
_MERGE_LOOKAHEAD_PX: float = 60.0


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
    # Seconds of clear oncoming road a driver needs before accepting an
    # unprotected turn across traffic.  The traffic-engineering "critical
    # gap"; varied per driver below.
    CRITICAL_GAP: float = 2.6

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
        self.critical_gap: float = (self.CRITICAL_GAP
                                    * random.uniform(0.7, 1.35))
        self.speed: float = 0.0

        # ── Diagnostics — updated every tick ──────────────────────────
        # Two orthogonal facts, deliberately kept separate:
        #
        #   constraint — WHAT currently limits me.  A car cruising happily at
        #                full speed 200 px behind a leader is still
        #                constrained by 'CAR'; that is not the same as being
        #                stuck behind one.
        #   motion     — HOW I am actually moving right now.
        #
        # Conflating the two (the old single `state` field) made a free-flowing
        # car render as "waiting" and a dead-stopped car render as "moving".
        # Colour by motion; report constraint.
        # 'NONE'|'CAR'|'SIGNAL'|'CONFLICT'|'MERGE'|'KEEP_CLEAR'|'INCIDENT'
        self.constraint: str = 'NONE'
        self.motion: str     = 'STOPPED'  # 'FREE'|'SLOW'|'STOPPED'
        self.blocker = None   # Car | 'SIGNAL' | ConflictZone | None

        self.wait_time: float       = 0.0   # total time at speed < 1 px/s
        self.stopped_time: float    = 0.0   # total time in motion == 'STOPPED'
        self.light_wait_time: float = 0.0   # time STOPPED at a signal
        self.trip_time: float       = 0.0
        self.spawner_id: str | None = None
        # Seconds spent held at a stop line by the keep-clear rule.
        self._hold_time: float = 0.0

    # Speed below this counts as stopped (px/s).
    STOPPED_SPEED: float = 2.0
    # Fraction of a car's own desired speed below which it counts as crawling.
    SLOW_FRACTION: float = 0.5

    @property
    def state(self) -> str:
        """Legacy combined label, derived from constraint + motion.

        Kept so older smoke tests keep working.  New code should read
        ``constraint`` and ``motion`` directly.
        """
        if self.motion == 'FREE' or self.constraint == 'NONE':
            return 'MOVING'
        return {'CAR': 'WAITING_CAR', 'SIGNAL': 'WAITING_LIGHT',
                'CONFLICT': 'WAITING_CONFLICT',
                'MERGE': 'WAITING_CONFLICT',
                'KEEP_CLEAR': 'WAITING_CONFLICT',
                'INCIDENT': 'WAITING_CONFLICT'}[self.constraint]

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

    def _scan_ahead(self, network) -> tuple[Car | None, float]:
        """Find the nearest car ahead on the current segment OR the next one.

        Returns (blocker_car, gap_px) where gap is bumper-to-bumper distance,
        or (None, inf) when the road ahead is clear.

        Uses ``network.seg_index`` — cars bucketed per segment and sorted by
        ``dist_along`` — so the search is a bisect plus one step instead of a
        sweep over every car in the network.

        Because every car on a given LaneSegment is by definition in the same
        lane and strictly ordered along it, no lateral displacement test is
        needed.  (The old test also mis-rejected cars ahead around sharp turn
        arcs, where curvature pushes the leader sideways relative to the
        follower's heading.)
        """
        seg = self.route.current
        my_dist = self.dist_along
        index = network.seg_index

        # --- Same segment: first car strictly ahead of us ---
        entry = index.get(id(seg))
        if entry is not None:
            _seg, dists, cars = entry
            i = bisect_right(dists, my_dist)
            while i < len(cars):
                other = cars[i]
                if other is not self:
                    return (other, other.dist_along - my_dist - 2 * self.RADIUS)
                i += 1

        # --- Cross-boundary lookahead into the next segment ---
        next_idx = self.route.idx + 1
        if next_idx < len(self.route.segments):
            next_seg = self.route.segments[next_idx]
            entry = index.get(id(next_seg))
            if entry is not None:
                _seg, dists, cars = entry
                # Nearest car on the next segment is the one with the
                # smallest dist_along — i.e. the head of the sorted list.
                for other in cars:
                    if other is self:
                        continue
                    if other.dist_along > _LOOKAHEAD_PX:
                        break   # sorted: everything beyond is further still
                    dist_to_end = seg.length_px - my_dist
                    return (other,
                            dist_to_end + other.dist_along - 2 * self.RADIUS)

        return (None, float('inf'))

    def _merge_gap(self, network) -> tuple[Car | None, float]:
        """Yield to traffic converging on the same lane from another path.

        Three box arcs can feed one departure lane — a straight-through, a
        left turn from one side and a right turn from the other.  Cars on
        different arcs are on different segments, so the ordinary forward
        scan cannot see across, and two of them would arrive at the same
        point on the departure lane in the same tick and overlap.

        Priority goes to whoever is closer to the merge point, with car id
        breaking exact ties.  That ordering is total, so exactly one of any
        pair yields and the two can never wait on each other.
        """
        seg = self.route.current
        if not seg.merge_peers:
            return (None, float('inf'))
        nxt_idx = self.route.idx + 1
        if nxt_idx >= len(self.route.segments):
            return (None, float('inf'))
        nxt = self.route.segments[nxt_idx]

        my_to_end = seg.length_px - self.dist_along
        if my_to_end > _MERGE_LOOKAHEAD_PX:
            return (None, float('inf'))

        best_gap = float('inf')
        best_car: Car | None = None
        my_key = (my_to_end, self.car_id)

        for peer in seg.merge_peers:
            if nxt not in peer.successors:
                continue
            entry = network.seg_index.get(id(peer))
            if not entry:
                continue
            _s, _dists, cars = entry
            # Nearest to the merge point is the last in dist_along order.
            for other in reversed(cars):
                their_to_end = peer.length_px - other.dist_along
                if their_to_end > _MERGE_LOOKAHEAD_PX:
                    break
                o_idx = other.route.idx + 1
                if o_idx >= len(other.route.segments):
                    continue
                if other.route.segments[o_idx] is not nxt:
                    continue
                if (their_to_end, other.car_id) < my_key:
                    gap = my_to_end - their_to_end - 2 * self.RADIUS
                    if gap < best_gap:
                        best_gap = gap
                        best_car = other
                break

        return (best_car, best_gap)

    def _signal_gap(self) -> float:
        """Distance to the next red/yellow stop line this car must respect.

        Both RED and YELLOW are treated as 'must stop' targets so that IDM
        can decide whether the car can physically stop in time (it will run
        the light at high speed / short gap — just like real traffic).
        Only GREEN returns inf (no braking needed).

        Two stop lines matter, not one:

        1. The stop line on the current segment.
        2. A stop line sitting at the *start of the next segment* — which is
           how a protected left-turn arc is signalled.  A car turning left on
           a protected phase must hold at the approach stop line while the
           through movement it shares that approach with runs green, so the
           relevant signal is the one governing the segment it is about to
           enter, not the one it is on.
        """
        best = float('inf')

        seg = self.route.current
        if seg.stop_line_dist is not None and seg.signal_group is not None:
            if seg.signal_group.state != 'GREEN':
                gap = seg.stop_line_dist - self.dist_along
                # Only brake if we haven't already crossed the stop line.
                if gap > -self.RADIUS:
                    best = gap

        next_idx = self.route.idx + 1
        if next_idx < len(self.route.segments):
            nxt = self.route.segments[next_idx]
            if (nxt.stop_line_dist is not None
                    and nxt.stop_line_dist <= 0.0
                    and nxt.signal_group is not None
                    and nxt.signal_group.state != 'GREEN'):
                best = min(best, seg.length_px - self.dist_along)

        return best

    def _incident_gap(self) -> float:
        """Stop before entering a segment that is blocked by an incident.

        A blocked lane is a wall.  Everything upstream of it has to queue,
        and that queue propagates back through junctions that are themselves
        working perfectly — which is the whole point of being able to create
        one.
        """
        next_idx = self.route.idx + 1
        if next_idx < len(self.route.segments):
            if getattr(self.route.segments[next_idx], 'blocked', False):
                return self.route.current.length_px - self.dist_along
        return float('inf')

    # A car will hold at the stop line for at most this long before entering
    # anyway.  See _keep_clear_gap for why an escape valve is required and
    # not merely realistic.
    KEEP_CLEAR_MAX_HOLD: float = 10.0

    def _keep_clear_gap(self, network) -> float:
        """Hold at the stop line unless there is room on the far side.

        Without this rule a car will drive into an intersection box it cannot
        clear and sit there through the cross street's green.  Do that on all
        four approaches at once and the junction jams with every individual
        driver having behaved reasonably.

        Whether the rule *helps* is an empirical question, and on this network
        the answer is "barely, if at all": measured on the dense-grid scenario
        it costs a few percent of throughput rather than saving any.  It is
        kept as a toggle precisely because that is worth being able to find
        out, rather than asserted as an improvement.

        Two details stop the cure being worse than the disease:

        *The exit must be genuinely jammed, not merely occupied.*  A leader
        20 px onto the exit and accelerating away will be gone by the time we
        arrive; only a stopped one is an obstruction.

        *The hold expires.*  An unconditional hold creates its own deadlock,
        and this was observed rather than theorised: a left-turner waiting in
        the box for a gap in oncoming traffic, while the oncoming traffic
        that would release it sat at its own stop line under keep-clear.
        Each driver was individually correct and the cycle never broke.  A
        bounded hold makes a circular wait impossible — someone always moves
        eventually — and matches what drivers actually do, which is edge
        forward once waiting stops looking productive.
        """
        if not getattr(network, 'keep_box_clear', False):
            self._hold_time = 0.0
            return float('inf')

        seg = self.route.current
        # Only applies while approaching a signalised stop line.
        if seg.stop_line_dist is None:
            self._hold_time = 0.0
            return float('inf')
        gap_to_line = seg.stop_line_dist - self.dist_along
        if gap_to_line < -self.RADIUS:
            return float('inf')      # already committed; too late to stop

        if self._hold_time >= self.KEEP_CLEAR_MAX_HOLD:
            return float('inf')      # waited long enough; go

        # Route shape through a junction is [approach, box_arc, departure].
        exit_idx = self.route.idx + 2
        if exit_idx >= len(self.route.segments):
            return float('inf')
        exit_seg = self.route.segments[exit_idx]

        entry = network.seg_index.get(id(exit_seg))
        if not entry:
            return float('inf')
        _seg, dists, cars = entry
        # Room for one vehicle plus its minimum gap at the head of the exit,
        # and that vehicle must actually be stuck rather than pulling away.
        needed = 2 * self.RADIUS + self.MIN_GAP
        if dists[0] < needed and cars[0].speed < self.STOPPED_SPEED * 2:
            return gap_to_line
        return float('inf')

    def _conflict_gap(self, network) -> float:
        """Zero gap when an unprotected movement must yield, else inf.

        This is what makes a permissive left turn a *permissive* left turn.
        Two separate reasons to hold:

        1. **Occupancy** — somebody with right of way is physically in the
           junction. Obvious, and cheap to check.

        2. **Gap acceptance** — somebody with right of way will arrive before
           this car could clear. Without this the driver only looks at what
           has already arrived, so it pulls out in front of oncoming traffic
           a second away and the two pass through each other. Measured before
           this existed, 46% of left turns were committed with oncoming
           traffic due within 2 s, against a crossing time of about 1.4 s.

        The required gap varies per driver, so some accept turns others
        refuse — which is where the ragged, bursty character of a real
        permissive left comes from.
        """
        seg = self.route.current

        # Decide BEFORE committing.  The zone belongs to the turn arc, but a
        # car travelling at speed cannot stop once it has crossed the stop
        # line onto that arc — it is already in the junction. Evaluating only
        # on the arc meant 62 of 157 turns were taken into gaps the model
        # itself had judged too short. So look one segment ahead while still
        # on the approach and, if the gap is unacceptable, stop at the line.
        nxt_idx = self.route.idx + 1
        if nxt_idx < len(self.route.segments):
            nxt = self.route.segments[nxt_idx]
            if nxt.conflict_zones:
                to_end = seg.length_px - self.dist_along
                if to_end <= _LOOKAHEAD_PX:
                    for cz in nxt.conflict_zones:
                        if (cz.is_blocked_for(self)
                                or cz.time_until_priority_arrives(network)
                                < self.critical_gap):
                            return to_end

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
            # Once genuinely under way across the junction, keep going:
            # stopping halfway is worse than completing the turn.  Measured
            # against distance travelled along the arc, not distance to the
            # zone centre — the zone radius is wider than the gap between the
            # arc's start and its centre, so a proximity test here counts
            # every car as committed before it has decided anything.
            if (self.speed > self.STOPPED_SPEED
                    and self.dist_along > 0.3 * seg.length_px):
                continue
            if cz.time_until_priority_arrives(network) < self.critical_gap:
                return 0.0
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

    def update(self, dt: float, network) -> bool:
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
        car_blocker, car_gap = self._scan_ahead(network)
        sig_gap               = self._signal_gap()
        cfl_gap               = self._conflict_gap(network)
        inc_gap               = self._incident_gap()
        merge_car, merge_gap  = self._merge_gap(network)
        keep_gap              = self._keep_clear_gap(network)

        eff_gap    = float('inf')
        lead_speed = 0.0

        if car_gap < eff_gap:
            eff_gap    = car_gap
            lead_speed = car_blocker.speed
            self.blocker    = car_blocker
            self.constraint = 'CAR'

        if sig_gap < eff_gap:
            eff_gap    = sig_gap
            lead_speed = 0.0
            self.blocker    = 'SIGNAL'
            self.constraint = 'SIGNAL'

        if cfl_gap < eff_gap:
            eff_gap    = cfl_gap
            lead_speed = 0.0
            self.blocker    = 'CONFLICT'
            self.constraint = 'CONFLICT'

        if merge_gap < eff_gap:
            eff_gap    = merge_gap
            lead_speed = merge_car.speed
            self.blocker    = merge_car
            self.constraint = 'MERGE'

        if keep_gap < eff_gap:
            eff_gap    = keep_gap
            lead_speed = 0.0
            self.blocker    = 'KEEP_CLEAR'
            self.constraint = 'KEEP_CLEAR'

        if inc_gap < eff_gap:
            eff_gap    = inc_gap
            lead_speed = 0.0
            self.blocker    = 'INCIDENT'
            self.constraint = 'INCIDENT'

        if eff_gap == float('inf'):
            self.blocker    = None
            self.constraint = 'NONE'

        # --- Acceleration ---
        if eff_gap == float('inf'):
            acc = self.acc * (1.0 - (self.speed / max(0.1, self.max_speed)) ** 4)
        else:
            acc = self._idm_acc(eff_gap, lead_speed)

        self.speed = max(0.0, min(self.max_speed, self.speed + acc * dt))

        # --- Motion classification (independent of what constrains us) ---
        if self.speed < self.STOPPED_SPEED:
            self.motion = 'STOPPED'
        elif self.speed < self.SLOW_FRACTION * self.max_speed:
            self.motion = 'SLOW'
        else:
            self.motion = 'FREE'

        # Track how long the keep-clear rule has been holding us, so the
        # hold can expire rather than persist into a circular wait.
        if self.constraint == 'KEEP_CLEAR':
            self._hold_time += dt
        elif self.motion != 'STOPPED':
            self._hold_time = 0.0

        if self.speed < 1.0:
            self.wait_time += dt
        if self.motion == 'STOPPED':
            self.stopped_time += dt
            # Light wait now means "actually held at a red", not merely
            # "approaching one" — the old test counted cars still cruising.
            if self.constraint == 'SIGNAL':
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
                f'{self.motion}/{self.constraint})')
