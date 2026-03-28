import copy
import random

import pygame

from car import Car
from phases import PhaseManager
from phases import phases as _default_phases
from const import RED, GREEN, INTERSECTION_SIZE, WIDTH, HEIGHT


# Car travel direction → which side of this intersection it exits toward.
_EXIT_SIDE: dict[str, str] = {'N': 'S', 'S': 'N', 'E': 'W', 'W': 'E'}

_SPAWN_BUFFER = 10  # same gap used by Car.update_position


def _spawn_blocked(candidate: 'Car', tail: 'Car') -> bool:
    """Return True if *candidate*'s spawn rect would be too close to *tail*.

    Uses the same direction-aware gap logic as Car.update_position so a
    just-spawned car never materially overlaps the existing tail of the queue.
    """
    d = candidate.direction
    r, t = candidate.rect, tail.rect
    if d == 'N':
        return r.bottom + _SPAWN_BUFFER >= t.top
    if d == 'S':
        return r.top - _SPAWN_BUFFER <= t.bottom
    if d == 'E':
        return r.left - _SPAWN_BUFFER <= t.right
    if d == 'W':
        return r.right + _SPAWN_BUFFER >= t.left
    return False


def _find_blocker(car: 'Car', all_cars: list) -> 'Car | None':
    """Return the nearest car physically ahead of *car* in its travel direction.

    Scans ALL cars from ALL queues so that:
    - Cars waiting at a red perpendicular light block crossing traffic.
    - Exiting cars from one lane block cars from another lane that hasn't
      cleared yet during the all-red interval.

    Lateral overlap is required so cars in truly separate lanes (different
    road segments) don't interfere with each other.
    """
    best_gap = float('inf')
    blocker = None
    d = car.direction
    cr = car.rect

    for other in all_cars:
        if other is car:
            continue
        or_ = other.rect

        if d == 'N':           # moves y+ (southward / downward)
            gap = or_.top - cr.bottom
            if gap < 0 or or_.right <= cr.left or or_.left >= cr.right:
                continue
        elif d == 'S':         # moves y- (northward / upward)
            gap = cr.top - or_.bottom
            if gap < 0 or or_.right <= cr.left or or_.left >= cr.right:
                continue
        elif d == 'E':         # moves x- (westward / leftward)
            gap = cr.left - or_.right
            if gap < 0 or or_.bottom <= cr.top or or_.top >= cr.bottom:
                continue
        elif d == 'W':         # moves x+ (eastward / rightward)
            gap = or_.left - cr.right
            if gap < 0 or or_.bottom <= cr.top or or_.top >= cr.bottom:
                continue
        else:
            continue

        if gap < best_gap:
            best_gap = gap
            blocker = other

    return blocker


class Intersection:
    """Encapsulates all state and logic for a single signalised intersection.

    Owning your own geometry, traffic lights, car queues, spawn settings,
    and phase manager means multiple Intersection instances can coexist
    independently in a grid without sharing any mutable state.
    """

    def __init__(self, center_x, center_y, phases=None, spawn_settings=None):
        self.center_x = center_x
        self.center_y = center_y

        # Screen bounds used by Car to detect when it has fully exited.
        self.world_rect = pygame.Rect(0, 0, WIDTH, HEIGHT)

        # Collision boxes — offsets matched exactly to the original world.py
        # constants so car behaviour is identical to the single-intersection build.
        half = INTERSECTION_SIZE // 2
        self.intersection_box = pygame.Rect(
            center_x - half + 20,
            center_y - half + 20,
            INTERSECTION_SIZE,
            INTERSECTION_SIZE,
        )
        self.arrived_box = pygame.Rect(
            center_x - half + 40,
            center_y - half + 40,
            INTERSECTION_SIZE - 40,
            INTERSECTION_SIZE - 40,
        )

        # Traffic light states (all start red).
        _keys = [
            "N_straight", "N_left",
            "S_straight", "S_left",
            "E_straight", "E_left",
            "W_straight", "W_left",
        ]
        self.traffic_lights: dict[str, tuple[int, int, int]] = {k: RED for k in _keys}
        self.car_queues = {k: [] for k in _keys}
        self.spawn_counters = {k: 0 for k in _keys}

        self.spawn_settings = spawn_settings or {
            "N_straight": {"interval": 60,  "chance": 0.5},
            "N_left":     {"interval": 120, "chance": 0.3},
            "S_straight": {"interval": 45,  "chance": 0.6},
            "S_left":     {"interval": 90,  "chance": 0.25},
            "E_straight": {"interval": 50,  "chance": 0.5},
            "E_left":     {"interval": 80,  "chance": 0.3},
            "W_straight": {"interval": 40,  "chance": 0.7},
            "W_left":     {"interval": 100, "chance": 0.2},
        }

        # Deep-copy phases so each intersection has independent mutable state
        # and phase durations don't bleed between instances.
        phase_list = copy.deepcopy(
            phases if phases is not None else _default_phases
        )
        self.phase_manager = PhaseManager(phase_list)

        # Per-direction spawn rate multipliers (applied by simulation.py / UI).
        # Direction key: 'N', 'S', 'E', 'W'.  1.0 = normal, 2.0 = twice as frequent.
        self.spawn_multipliers: dict[str, float] = {'N': 1.0, 'S': 1.0, 'E': 1.0, 'W': 1.0}

        # Per-intersection statistics.
        self.total_wait_time = 0
        self.total_cars = 0
        self.average_wait_time = 0.0

        # Adjacent intersections — set by World after the grid is built.
        self.neighbors: dict[str, 'Intersection | None'] = {
            'N': None, 'S': None, 'E': None, 'W': None
        }
        # Cars that exited toward a neighbor this tick, waiting to be routed.
        self._departing: list[tuple['Car', 'Intersection']] = []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _spawn_cars(self):
        for key, queue in self.car_queues.items():
            self.spawn_counters[key] += 1
            settings = self.spawn_settings[key]
            direction, lane = key.split("_", 1)
            # Combine per-direction multiplier; guard against divide-by-zero.
            mult = max(0.01, self.spawn_multipliers.get(direction, 1.0))
            effective_interval = max(5, int(settings["interval"] / mult))
            if self.spawn_counters[key] >= effective_interval:
                jitter = random.randint(-5, 5)
                self.spawn_counters[key] = max(0, jitter)
                if random.random() < settings["chance"]:
                    candidate = Car(
                        direction, lane,
                        self.center_x, self.center_y,
                        self.world_rect,
                        self.intersection_box,
                        self.arrived_box,
                    )
                    # Don't spawn if the spawn point is blocked by the tail
                    # of the queue (queue backed up to the world edge).
                    if queue and _spawn_blocked(candidate, queue[-1]):
                        continue
                    queue.append(candidate)

    def _update_queues(self):
        # Flat list of every car in this intersection — used for cross-queue
        # blocker detection so perpendicular waiting cars are visible.
        all_cars = [car for queue in self.car_queues.values() for car in queue]

        for key, queue in self.car_queues.items():
            green_light = self.traffic_lights[key] == GREEN
            to_remove = []
            for car in queue:
                blocker = _find_blocker(car, all_cars)
                if car.update_position(green_light, blocker):
                    to_remove.append(car)
            for car in to_remove:
                neighbor = self.neighbors.get(_EXIT_SIDE.get(car.direction, ''))
                if neighbor is not None:
                    self._departing.append((car, neighbor))
                else:
                    self.total_wait_time += car.time_waiting
                    self.total_cars += 1
                    self.average_wait_time = self.total_wait_time / self.total_cars
                queue.remove(car)

    def _apply_phase(self, phase):
        for key in self.traffic_lights:
            self.traffic_lights[key] = RED
        for light in phase.active_lights:
            if light in self.traffic_lights:
                self.traffic_lights[light] = GREEN

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def flush_departing(self) -> list[tuple['Car', 'Intersection']]:
        """Return and clear cars that exited toward a neighbor this tick."""
        result = self._departing[:]
        self._departing.clear()
        return result

    def receive_car(self, car: 'Car') -> None:
        """Accept a car transferred from an adjacent intersection."""
        car.intersection_box = self.intersection_box
        car.arrived_box = self.arrived_box
        car.world_rect = self.world_rect
        car.center_x = self.center_x
        car.center_y = self.center_y
        car.reached_intersection = False
        car.has_stopped = False
        car.state = 'approaching'
        car.turning = False
        car.turn_progress = 0
        car.angle = 0
        car.lane = 'straight'
        car.rect = car.calculate_initial_position()
        key = f'{car.direction}_straight'
        if key in self.car_queues:
            queue = self.car_queues[key]
            # Respect the same spawn-blocking rule used by _spawn_cars: if the
            # territory entry is congested (queue backed up to the boundary),
            # silently drop this car rather than teleporting it on top of another.
            if queue and _spawn_blocked(car, queue[-1]):
                return
            queue.append(car)

    def update(self, dt):
        """Advance the intersection simulation by *dt* seconds."""
        phase = self.phase_manager.update(dt, self.car_queues)
        self._apply_phase(phase)
        self._spawn_cars()
        self._update_queues()
