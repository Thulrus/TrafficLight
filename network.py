"""network.py — Core lane-graph data structures for the v2 simulation.

A road network is a directed graph of LaneSegments.  Each car's position is
(current_segment, dist_along_segment), making blocking detection purely
spatial and independent of any N/S/E/W assumptions.
"""

from __future__ import annotations
import math


class LaneSegment:
    """A directed path defined by an ordered polyline of (x, y) waypoints.

    Attributes
    ----------
    seg_id          Unique identifier.
    waypoints       Ordered list of (x, y) world-space points.
    length_px       Total arc length (computed from waypoints).
    stop_line_dist  Distance along the segment at which cars must halt for a
                    red signal.  None means no stop line (free-flow segment).
    successors      LaneSegments a car may continue onto at the end.
    signal_group    SignalGroup governing this stop line; None if no signal.
    conflict_zones  ConflictZones whose area overlaps this segment.
    """

    def __init__(self, seg_id: str, waypoints: list[tuple[float, float]],
                 stop_line_dist: float | None = None):
        self.seg_id = seg_id
        self.waypoints = waypoints
        self.stop_line_dist = stop_line_dist
        self.successors: list[LaneSegment] = []
        self.signal_group: SignalGroup | None = None
        self.conflict_zones: list[ConflictZone] = []
        # Zones this segment occupies for OTHER cars' benefit (priority
        # vehicles register here without being blocked by the zone).
        self.occupancy_zones: list[ConflictZone] = []
        # Incident flag — a blocked segment cannot be entered.  Set from the
        # UI to close a lane and watch the queue propagate upstream.
        self.blocked: bool = False
        # Other segments that feed a successor this segment also feeds.
        # Populated by Network.link_merges().  Cars on separate box arcs
        # converging on one departure lane cannot see each other through the
        # ordinary forward scan — they are not on the same segment — so
        # without this they drive through one another at the merge point.
        self.merge_peers: list[LaneSegment] = []

        # Pre-compute cumulative distances for efficient pos_at / direction_at.
        self._cum: list[float] = [0.0]
        for i in range(len(waypoints) - 1):
            dx = waypoints[i + 1][0] - waypoints[i][0]
            dy = waypoints[i + 1][1] - waypoints[i][1]
            self._cum.append(self._cum[-1] + math.sqrt(dx * dx + dy * dy))
        self.length_px: float = self._cum[-1]

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    def pos_at(self, dist: float) -> tuple[float, float]:
        """Interpolate world (x, y) at *dist* pixels along this segment."""
        dist = max(0.0, min(dist, self.length_px))
        for i in range(len(self._cum) - 1):
            if dist <= self._cum[i + 1] or i == len(self._cum) - 2:
                seg_len = self._cum[i + 1] - self._cum[i]
                t = (dist - self._cum[i]) / seg_len if seg_len > 0 else 0.0
                ax, ay = self.waypoints[i]
                bx, by = self.waypoints[i + 1]
                return (ax + t * (bx - ax), ay + t * (by - ay))
        return self.waypoints[-1]

    def direction_at(self, dist: float) -> tuple[float, float]:
        """Unit direction vector at *dist* pixels along this segment."""
        dist = max(0.0, min(dist, self.length_px))
        for i in range(len(self._cum) - 1):
            if dist <= self._cum[i + 1] or i == len(self._cum) - 2:
                ax, ay = self.waypoints[i]
                bx, by = self.waypoints[i + 1]
                dx, dy = bx - ax, by - ay
                length = math.sqrt(dx * dx + dy * dy)
                if length == 0:
                    return (1.0, 0.0)
                return (dx / length, dy / length)
        return (1.0, 0.0)

    def retarget_end(self, point: tuple[float, float]) -> None:
        """Move this segment's final waypoint and recompute its geometry.

        Used to taper a link into a neighbour whose lanes sit at a different
        offset — which happens wherever a junction with left-turn bays meets
        one without, because the road is a lane wider on the bay side.
        Without the taper the two ends simply fail to meet and cars jump
        sideways at the join.
        """
        self.waypoints = list(self.waypoints[:-1]) + [tuple(point)]
        self._cum = [0.0]
        for i in range(len(self.waypoints) - 1):
            dx = self.waypoints[i + 1][0] - self.waypoints[i][0]
            dy = self.waypoints[i + 1][1] - self.waypoints[i][1]
            self._cum.append(self._cum[-1] + math.sqrt(dx * dx + dy * dy))
        self.length_px = self._cum[-1]

    def __repr__(self) -> str:
        return f'LaneSegment({self.seg_id!r}, len={self.length_px:.0f}px)'


class SignalGroup:
    """Controls the state of one or more stop lines simultaneously.

    state is one of 'RED', 'YELLOW', 'GREEN'.
    """

    def __init__(self, group_id: str):
        self.group_id = group_id
        self.segments: list[LaneSegment] = []
        self.state: str = 'RED'

    def set_state(self, state: str) -> None:
        self.state = state
        for seg in self.segments:
            if seg.signal_group is self:
                pass  # state is read directly from this object

    def attach(self, seg: LaneSegment) -> None:
        """Link this signal group to a segment's stop line."""
        seg.signal_group = self
        if seg not in self.segments:
            self.segments.append(seg)

    def __repr__(self) -> str:
        return f'SignalGroup({self.group_id!r}, {self.state})'


class ConflictZone:
    """A circular region where two or more lane paths cross.

    A yielding car may only enter if no *other* car currently occupies the
    zone, **and** no priority vehicle is due to arrive before it could clear.
    Occupants are cleared at the start of each tick and re-registered as cars
    are updated.

    ``priority_lanes`` holds (segment, distance_from_segment_end_to_zone)
    pairs for the movements that have right of way.  Occupancy alone is not
    enough to model an unprotected turn: a driver who only checks whether the
    junction is *currently* empty will pull out in front of oncoming traffic
    that is one second away.  Real drivers accept or reject a *gap*, and that
    needs to know what is approaching, not just what has arrived.
    """

    def __init__(self, zone_id: str, center: tuple[float, float],
                 radius: float = 18.0):
        self.zone_id = zone_id
        self.center = center
        self.radius = radius
        self.occupants: list = []
        self.priority_lanes: list[tuple[LaneSegment, float]] = []

    def add_priority_lane(self, seg: LaneSegment, offset: float) -> None:
        """Register a movement that has right of way over this zone."""
        self.priority_lanes.append((seg, offset))

    def time_until_priority_arrives(self, network) -> float:
        """Seconds until the soonest priority vehicle reaches this zone.

        ``inf`` when nothing with right of way is coming.  Stopped vehicles
        are ignored: a car held at a red light on the opposing approach is
        not a reason to refuse the turn.
        """
        best = float('inf')
        for seg, offset in self.priority_lanes:
            entry = network.seg_index.get(id(seg))
            if not entry:
                continue
            _s, _dists, cars = entry
            for car in cars:
                if car.speed <= 5.0:
                    continue
                dist = (seg.length_px - car.dist_along) + offset
                if dist <= 0.0:
                    return 0.0
                best = min(best, dist / car.speed)
        return best

    def clear(self) -> None:
        self.occupants.clear()

    def contains(self, pos: tuple[float, float]) -> bool:
        dx = pos[0] - self.center[0]
        dy = pos[1] - self.center[1]
        return dx * dx + dy * dy <= self.radius * self.radius

    def is_blocked_for(self, car) -> bool:
        """True if another car already occupies this zone."""
        return any(c is not car for c in self.occupants)

    def __repr__(self) -> str:
        return f'ConflictZone({self.zone_id!r}, center={self.center})'


class Network:
    """Top-level container for all network elements and live cars.

    Keeping all cars in a single flat list (not per-queue or per-intersection)
    is the key design choice that allows any car to see any other car for
    blocking detection.
    """

    def __init__(self):
        self.segments: dict[str, LaneSegment] = {}
        self.signal_groups: dict[str, SignalGroup] = {}
        self.conflict_zones: dict[str, ConflictZone] = {}
        self.intersections: dict[str, object] = {}   # populated in Stage 2+
        self.spawners: list = []
        self.cars: list = []

        # When True, a car will not enter an intersection box unless its exit
        # has room.  A purely local rule that prevents a global deadlock; see
        # Car._keep_clear_gap.
        self.keep_box_clear: bool = True

        # ── Spatial index (Phase 1) ───────────────────────────────────
        # id(segment) → (segment, dists, cars), with dists and cars sorted
        # ascending by dist_along.  Rebuilt once per tick; turns the old O(N)
        # per-car forward scan into a bisect plus a single step.
        #
        # The segment is stored explicitly so no consumer ever has to reach
        # through a car to find it.  Cars that finish their route mid-tick are
        # removed from `cars` but remain in this structure until the next
        # rebuild, and `car.route.current` raises for them — deriving the
        # segment from `cars[0]` crashed the renderer the first time any
        # vehicle completed a trip.
        self.seg_index: dict[int, tuple[LaneSegment, list[float], list]] = {}

        # Aggregate statistics
        self.sim_time: float = 0.0
        self.total_exited: int = 0
        self.total_wait_time: float = 0.0
        self.total_trip_time: float = 0.0
        self.total_stop_time: float = 0.0

        # Light-wait statistics (time cars spent blocked at red signals).
        self.total_light_wait: float    = 0.0
        self.sum_sq_light_wait: float   = 0.0
        self.min_light_wait: float      = float('inf')
        self.max_light_wait: float      = 0.0

    def add_segment(self, seg: LaneSegment) -> LaneSegment:
        self.segments[seg.seg_id] = seg
        return seg

    def add_signal_group(self, sg: SignalGroup) -> SignalGroup:
        self.signal_groups[sg.group_id] = sg
        return sg

    def add_conflict_zone(self, cz: ConflictZone) -> ConflictZone:
        self.conflict_zones[cz.zone_id] = cz
        return cz

    # ------------------------------------------------------------------
    # Demand accounting
    # ------------------------------------------------------------------

    @property
    def total_spawned(self) -> int:
        return sum(sp.total_spawned for sp in self.spawners)

    @property
    def total_dropped(self) -> int:
        """Cars that wanted to enter but were turned away (queue full).

        This is *unmet demand* — it is information, not an error.  When it
        climbs, offered demand exceeds what the network can physically accept.
        """
        return sum(sp.total_dropped for sp in self.spawners)

    @property
    def pending_demand(self) -> int:
        """Cars currently held in spawner queues, waiting to enter."""
        return sum(sp.queue_depth for sp in self.spawners)

    @property
    def offered_rate(self) -> float:
        """Total cars/second currently being offered by all spawners."""
        return sum(sp.effective_rate for sp in self.spawners)

    @property
    def served_rate(self) -> float:
        """Cars/second that have completed their trip, averaged over the run."""
        if self.sim_time <= 0.0:
            return 0.0
        return self.total_exited / self.sim_time

    @property
    def average_wait_time(self) -> float:
        if self.total_exited == 0:
            return 0.0
        return self.total_wait_time / self.total_exited

    @property
    def average_trip_time(self) -> float:
        if self.total_exited == 0:
            return 0.0
        return self.total_trip_time / self.total_exited

    @property
    def average_stop_time(self) -> float:
        """Mean seconds each completed trip spent fully stopped."""
        if self.total_exited == 0:
            return 0.0
        return self.total_stop_time / self.total_exited

    @property
    def avg_light_wait(self) -> float:
        if self.total_exited == 0:
            return 0.0
        return self.total_light_wait / self.total_exited

    @property
    def std_light_wait(self) -> float:
        if self.total_exited < 2:
            return 0.0
        mean = self.total_light_wait / self.total_exited
        variance = self.sum_sq_light_wait / self.total_exited - mean * mean
        return math.sqrt(max(0.0, variance))

    @property
    def light_wait_range(self) -> tuple[float, float]:
        """(min, max) light wait across all exited cars.  (0, 0) if none yet."""
        if self.total_exited == 0:
            return (0.0, 0.0)
        mn = self.min_light_wait if self.min_light_wait != float('inf') else 0.0
        return (mn, self.max_light_wait)

    def link_merges(self) -> None:
        """Work out which segments compete for the same successor.

        Static topology, so this is computed once after the network is built
        rather than per tick.
        """
        feeders: dict[int, list[LaneSegment]] = {}
        for seg in self.segments.values():
            for succ in seg.successors:
                feeders.setdefault(id(succ), []).append(seg)

        for seg in self.segments.values():
            seg.merge_peers = []
        for group in feeders.values():
            if len(group) < 2:
                continue
            for seg in group:
                for other in group:
                    if other is not seg and other not in seg.merge_peers:
                        seg.merge_peers.append(other)

    def rebuild_index(self) -> None:
        """Bucket every live car by its current segment, sorted by dist_along.

        Cars move at most a couple of pixels per tick, so rebuilding once per
        tick (rather than maintaining the structure incrementally) keeps the
        ordering correct while staying simple and allocation-light.
        """
        buckets: dict[int, tuple[LaneSegment, list]] = {}
        for car in self.cars:
            if car.route.finished:
                continue
            seg = car.route.current
            buckets.setdefault(id(seg), (seg, []))[1].append(car)

        index: dict[int, tuple[LaneSegment, list[float], list]] = {}
        for key, (seg, cars) in buckets.items():
            cars.sort(key=lambda c: c.dist_along)
            index[key] = (seg, [c.dist_along for c in cars], cars)
        self.seg_index = index

    def update(self, dt: float) -> None:
        """Tick all spawners and cars.  Remove exited cars and record stats."""
        # Clear conflict zone occupants before re-registering this tick.
        for cz in self.conflict_zones.values():
            cz.clear()

        self.sim_time += dt

        # Tick intersection phase managers (Stage 2+).
        for inter in self.intersections.values():
            if hasattr(inter, 'update'):
                inter.update(dt)

        # Spawn
        for sp in self.spawners:
            new_cars = sp.try_spawn(dt, self)
            self.cars.extend(new_cars)

        # Refresh the spatial index now that spawning is done, so every car
        # sees a consistent snapshot during its own update.
        self.rebuild_index()

        # Update cars
        exited = []
        for car in self.cars:
            if car.update(dt, self):
                exited.append(car)

        for car in exited:
            self.cars.remove(car)
            self.total_exited += 1
            self.total_wait_time += car.wait_time
            self.total_trip_time += car.trip_time
            self.total_stop_time += car.stopped_time
            lw = car.light_wait_time
            self.total_light_wait  += lw
            self.sum_sq_light_wait += lw * lw
            if lw < self.min_light_wait:
                self.min_light_wait = lw
            if lw > self.max_light_wait:
                self.max_light_wait = lw
