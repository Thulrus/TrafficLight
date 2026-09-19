"""spawner.py — Per-entry-point car generation with individual controls.

Rate model
----------
effective_rate  =  spawns_per_second  ×  rate_multiplier

``spawns_per_second`` is the **global base rate** — set from the GlobalControls
slider and pushed to every spawner simultaneously.
``rate_multiplier`` is a **per-spawner deviation** (default 1.0×) that lets
individual entry points be busier or quieter than the grid average.

Pending queue
-------------
When the entry road is full the spawner no longer silently drops cars.
Instead, up to ``max_queue`` pending Routes are held in ``_pending``.
On every tick the head of the queue is injected as soon as space appears.
If the queue reaches ``max_queue``, new arrivals are dropped (rare at sane
rates).  ``queue_depth`` is readable so the renderer can display a badge.
"""

from __future__ import annotations
import random
from typing import Callable, TYPE_CHECKING

from network import LaneSegment
from car2 import Car, Route

if TYPE_CHECKING:
    pass


class Spawner:
    """Generates cars at a specific network entry point."""

    def __init__(self, spawner_id: str, entry: LaneSegment,
                 spawns_per_second: float = 0.5):
        self.spawner_id = spawner_id
        self.entry = entry

        # --- Rate controls ---
        self.spawns_per_second: float = spawns_per_second  # global base (cars/s)
        self.rate_multiplier: float   = 1.0                # per-spawner ×factor

        # --- Departure segment (Stage 2+) ---
        self.departure: LaneSegment | None = None

        # --- Route templates (Stage 3+, kept for compat) ---
        self.route_templates: list[tuple[list, float]] = []

        # --- Live route factory (Stage 8+) ---
        self.route_factory: Callable | None = None

        # --- Timing jitter ---
        # 0.0 = metronomic;  1.0 = ±50 % interval variation.
        self.jitter: float = 0.5

        # --- Pending queue (blocks-on-full handling) ---
        self.max_queue: int = 20
        self._pending: list[tuple[Route, float]] = []  # (route, time_queued_s)

        # --- Simulation clock mirror (incremented by try_spawn) ---
        self._sim_time: float = 0.0

        # --- Internal accumulator ---
        self._accumulator: float = 0.0

        # --- Statistics ---
        self.total_spawned: int = 0
        # Cars that wanted to enter but found the queue full.  This is
        # *unmet demand*: when it climbs, offered demand exceeds what the
        # network can physically accept.  Surfaced in the stats panel rather
        # than silently discarded.
        self.total_dropped: int = 0

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def effective_rate(self) -> float:
        """Cars per second after all multipliers are applied."""
        return max(0.0, self.spawns_per_second * self.rate_multiplier)

    @property
    def queue_depth(self) -> int:
        return len(self._pending)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _entry_cars(self, network, extra: list[Car]) -> list[Car]:
        """Cars currently on the entry segment, nearest-first.

        Reads the network's per-segment index (rebuilt each tick) and folds in
        any cars spawned earlier in this same tick, which are not indexed yet.
        """
        entry = self.entry
        indexed = network.seg_index.get(id(entry))
        cars = list(indexed[2]) if indexed else []
        cars.extend(c for c in extra
                    if not c.route.finished and c.route.current is entry)
        cars.sort(key=lambda c: c.dist_along)
        return cars

    def _entry_blocked(self, entry_cars: list[Car]) -> bool:
        """True if a car is already occupying the spawn zone at the entry."""
        min_dist = Car.MIN_GAP + Car.RADIUS * 2
        return bool(entry_cars) and entry_cars[0].dist_along < min_dist

    def _make_route(self) -> Route:
        if self.route_factory is not None:
            result = self.route_factory()
            if isinstance(result, Route):
                return result
            if result:
                return Route(result)

        if self.route_templates:
            total = sum(w for _, w in self.route_templates)
            r = random.random() * total
            acc = 0.0
            for segs, w in self.route_templates:
                acc += w
                if r <= acc:
                    return Route(list(segs))
            return Route(list(self.route_templates[-1][0]))

        if self.departure is not None:
            for mid in self.entry.successors:
                if self.departure in mid.successors:
                    return Route([self.entry, mid, self.departure])
            return Route([self.entry, self.departure])

        return Route([self.entry])

    def _inject(self, route: Route, spawned: list[Car],
                entry_cars: list[Car] | None = None,
                queue_time: float = 0.0) -> Car:
        """Materialise a pending Route into a live Car.

        Entry speed
        -----------
        A spawner is not a car park at the side of the road; it is the point
        where traffic already travelling arrives from outside the modelled
        network.  Injecting at rest made every entry a standing start, so
        each car had to accelerate from zero and the car behind it queued
        against that — a bottleneck the road itself never had, showing up as
        permanent congestion at the map edges.

        Cars therefore enter at their desired speed, reduced only as far as
        the gap to whatever is already on the entry road requires.  The
        allowance is the car-following steady state rearranged for speed: at
        a gap of ``MIN_GAP`` a car may do no better than match its leader,
        and every pixel beyond that buys ``1 / time_gap`` more.

        ``queue_time`` is the number of simulation seconds the route spent
        waiting in the pending queue.  The car is pre-aged so its trip_time
        and wait_time already reflect the time it spent queued before
        entering the network.
        """
        car = Car(route)
        car.spawner_id = self.spawner_id

        speed = car.max_speed
        if entry_cars:
            lead = entry_cars[0]
            gap = lead.dist_along - 2 * Car.RADIUS
            safe = lead.speed + (gap - Car.MIN_GAP) / max(0.1, car.time_gap)
            speed = min(speed, max(0.0, safe))
        car.speed = speed

        if queue_time > 0.0:
            car.trip_time = queue_time
            car.wait_time = queue_time
        spawned.append(car)
        self.total_spawned += 1
        return car

    # ------------------------------------------------------------------
    # Spawning
    # ------------------------------------------------------------------

    def try_spawn(self, dt: float, network) -> list[Car]:
        """Advance the timer and produce zero or more new Car instances.

        Cars blocked by a full entry road are held in the pending queue
        rather than dropped.  Queued cars are injected first each tick.
        """
        if self.effective_rate <= 0:
            return []

        self._sim_time += dt
        spawned: list[Car] = []

        # 1. Drain pending queue into the network whenever there is room.
        #    Queued cars are already physically present — inject them at the
        #    speed of the lead car so the platoon moves off together rather
        #    than each car re-accelerating from rest.
        while self._pending:
            entry_cars = self._entry_cars(network, spawned)
            if self._entry_blocked(entry_cars):
                break
            route, queued_at = self._pending.pop(0)
            self._inject(route, spawned, entry_cars=entry_cars,
                         queue_time=self._sim_time - queued_at)

        # 2. Advance the accumulator.
        self._accumulator += dt * self.effective_rate
        # Cap to prevent a burst after a long pause at high sim-speed.
        self._accumulator = min(self._accumulator, float(self.max_queue + 2))

        # 3. Convert accumulator ticks into cars / pending entries.
        while self._accumulator >= 1.0:
            self._accumulator -= 1.0 + random.uniform(
                -self.jitter * 0.5, self.jitter * 0.5
            )
            route = self._make_route()
            entry_cars = self._entry_cars(network, spawned)
            if not self._entry_blocked(entry_cars):
                self._inject(route, spawned, entry_cars=entry_cars)
            elif len(self._pending) < self.max_queue:
                self._pending.append((route, self._sim_time))
            else:
                # Queue full: the network cannot accept this car.  Count it as
                # unmet demand instead of discarding it silently.
                self.total_dropped += 1

        return spawned

    def __repr__(self) -> str:
        return (f'Spawner({self.spawner_id!r}, entry={self.entry.seg_id!r}, '
                f'rate={self.effective_rate:.2f}/s, q={self.queue_depth})')
