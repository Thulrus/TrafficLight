"""spawner.py — Per-entry-point car generation with individual controls.

Each Spawner is attached to a single entry LaneSegment and controls its own
spawn rate independently of all other spawners.  This allows simulating
scenarios like one busy arterial with light side-street traffic.
"""

from __future__ import annotations
import random
from typing import Callable, TYPE_CHECKING

from network import LaneSegment
from car2 import Car, Route

if TYPE_CHECKING:
    pass


class Spawner:
    """Generates cars at a specific network entry point.

    Rate controls
    -------------
    effective_rate = spawns_per_second × rate_multiplier × global_multiplier

    ``rate_multiplier`` is adjusted per-spawner (e.g. a UI slider specific to
    this entry point).  ``global_multiplier`` is a network-wide scalar driven
    by the global density slider.

    Turn behaviour (used from Stage 3 onward when turn paths exist)
    ---------------------------------------------------------------
    straight_fraction : share going straight   (default 0.6)
    left_fraction     : share turning left      (default 0.2)
    right_fraction    : 1 − straight − left     (derived)

    Destination routing (Stage 4+)
    ------------------------------
    route_weights : {exit_seg_id: weight}  — populated by GridBuilder.
    If empty a trivial pass-through route is used (the entry segment itself).
    """

    def __init__(self, spawner_id: str, entry: LaneSegment,
                 spawns_per_second: float = 0.5):
        self.spawner_id = spawner_id
        self.entry = entry

        # --- Rate controls (all independently adjustable) ---
        self.spawns_per_second: float = spawns_per_second
        self.rate_multiplier: float = 1.0    # per-spawner UI slider
        self.global_multiplier: float = 1.0  # shared global density slider

        # --- Turn behaviour (Stage 3+) ---
        self.straight_fraction: float = 0.60
        self.left_fraction: float     = 0.20
        # right_fraction = 1 − straight − left  (derived, not stored)

        # --- Destination weights (Stage 4+) ---
        # Maps exit segment id → relative weight.
        self.route_weights: dict[str, float] = {}

        # --- Departure segment (Stage 2+) ---
        # When set, _make_route returns Route([entry, box_seg, departure]).
        self.departure: LaneSegment | None = None

        # --- Route templates (Stage 3+) ---
        # List of (segments_list, weight) tuples for weighted random routes.
        self.route_templates: list[tuple[list, float]] = []

        # --- Live route factory (Stage 8+) ---
        # Callable() -> list[LaneSegment].  When set, called fresh for every
        # spawn instead of the static route_templates pool.  Allows routes to
        # respond to live exit-weight changes on intersections.
        self.route_factory: Callable | None = None

        # --- Timing jitter ---
        # 0.0 = perfectly uniform spawns; 1.0 = ±50 % interval variation.
        # At jitter=0.5 the inter-spawn interval is uniformly distributed
        # over [0.75, 1.25] × (1/rate), giving organic platoon breaks.
        self.jitter: float = 0.5

        # --- Internal ---
        self._accumulator: float = 0.0

        # --- Statistics ---
        self.total_spawned: int = 0
        self.live_count: int = 0   # cars currently in network from this spawner

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def effective_rate(self) -> float:
        """Cars per second after all multipliers are applied."""
        return max(0.0,
                   self.spawns_per_second
                   * self.rate_multiplier
                   * self.global_multiplier)

    @property
    def right_fraction(self) -> float:
        return max(0.0, 1.0 - self.straight_fraction - self.left_fraction)

    # ------------------------------------------------------------------
    # Spawning
    # ------------------------------------------------------------------

    def _entry_blocked(self, all_cars: list[Car]) -> bool:
        """True if a car is already occupying the spawn zone at the entry."""
        min_dist = Car.MIN_GAP + Car.RADIUS * 2
        for car in all_cars:
            if not car.route.finished and car.route.current is self.entry:
                if car.dist_along < min_dist:
                    return True
        return False

    def _make_route(self) -> Route:
        """Build a Route for the next car.

        Stage 1: trivial single-segment route.
        Stage 2: finds the box segment connecting entry → departure.
        Stage 3+: weighted random choice from route_templates.
        Stage 8+: live stochastic route from route_factory.
        """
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
            # Find the box segment that sits between entry and departure.
            for mid in self.entry.successors:
                if self.departure in mid.successors:
                    return Route([self.entry, mid, self.departure])
            # Fallback: direct 2-segment route.
            return Route([self.entry, self.departure])

        return Route([self.entry])

    def try_spawn(self, dt: float, all_cars: list[Car]) -> list[Car]:
        """Advance the timer and produce 0 or 1 new Car instances.

        The accumulator accrues fractional cars each tick; a car is emitted
        each time it crosses a whole integer.  If the entry is congested
        (queue backed up to the spawn point), the spawn is suppressed rather
        than forcing a car on top of existing traffic.
        """
        if self.effective_rate <= 0:
            return []

        self._accumulator += dt * self.effective_rate

        # Cap to prevent burst spawning after a long pause at high speed.
        self._accumulator = min(self._accumulator, 2.0)

        spawned: list[Car] = []

        while self._accumulator >= 1.0:
            # Subtract a jittered interval so consecutive spawns are not
            # perfectly evenly spaced.  jitter=0.5 → ±25 % of the base period.
            self._accumulator -= 1.0 + random.uniform(
                -self.jitter * 0.5, self.jitter * 0.5
            )

            if self._entry_blocked(all_cars):
                continue  # Road is full — suppress this spawn

            route = self._make_route()
            car = Car(route)
            car.spawner_id = self.spawner_id
            spawned.append(car)
            self.total_spawned += 1

        return spawned

    def __repr__(self) -> str:
        return (f'Spawner({self.spawner_id!r}, entry={self.entry.seg_id!r}, '
                f'rate={self.effective_rate:.2f}/s)')
