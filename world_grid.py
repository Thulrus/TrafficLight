"""World — manages a grid of Intersections connected by Roads.

Phase 3a: scaffolding only.
  - Grid of fully-independent Intersections (each runs its own phase manager,
    spawns its own cars, collects its own stats).
  - Road objects drawn between intersections for visual continuity.
  - Edge roads drawn from world boundary to the outer intersections.
  - Cars do NOT yet travel between intersections; they still exit the world when
    they leave their own intersection's world_rect.

Next phase will add inter-intersection car transit.
"""

import pygame

from const import GRAY, DARK_GRAY, ROAD_WIDTH, LINE_COLOR, SIM_WIDTH, HEIGHT
from intersection import Intersection
from road import Road
from world import draw_traffic_lights


_EDGE_LEN = 300   # pixels of entry/exit road from world edge to first / last intersection


class World:
    """Owns and coordinates a (rows × cols) grid of intersections."""

    def __init__(self, rows: int, cols: int,
                 spacing_x: int, spacing_y: int,
                 sim_center_x: int, sim_center_y: int):
        self.rows       = rows
        self.cols       = cols
        self.spacing_x  = spacing_x
        self.spacing_y  = spacing_y
        self.sim_center_x = sim_center_x
        self.sim_center_y = sim_center_y

        self.intersections: list[list[Intersection]] = []
        self.roads: list[Road] = []
        self._build()

    # ------------------------------------------------------------------
    # Grid construction
    # ------------------------------------------------------------------

    def _build(self) -> None:
        self.intersections = []
        self.roads = []

        total_w = (self.cols - 1) * self.spacing_x
        total_h = (self.rows - 1) * self.spacing_y
        ox = self.sim_center_x - total_w // 2
        oy = self.sim_center_y - total_h // 2

        # Create intersections.
        for r in range(self.rows):
            row: list[Intersection] = []
            for c in range(self.cols):
                cx = ox + c * self.spacing_x
                cy = oy + r * self.spacing_y
                row.append(Intersection(cx, cy))
            self.intersections.append(row)

        # Assign territory rects — each intersection "owns" the screen area
        # bounded by the midpoints to its neighbours (world edges for outermost).
        # Cars exit their intersection when they leave this rect; this ensures
        # they are handed off to the next intersection *before* they reach it,
        # so that intersection's red-light logic can take effect.
        cx_list = [ox + c * self.spacing_x for c in range(self.cols)]
        cy_list = [oy + r * self.spacing_y for r in range(self.rows)]
        for r in range(self.rows):
            for c in range(self.cols):
                north = 0         if r == 0             else (cy_list[r - 1] + cy_list[r]) // 2
                south = HEIGHT    if r == self.rows - 1  else (cy_list[r] + cy_list[r + 1]) // 2
                west  = 0         if c == 0             else (cx_list[c - 1] + cx_list[c]) // 2
                east  = SIM_WIDTH if c == self.cols - 1  else (cx_list[c] + cx_list[c + 1]) // 2
                self.intersections[r][c].world_rect = pygame.Rect(
                    west, north, east - west, south - north
                )

        # Internal horizontal roads (E-direction).
        for r in range(self.rows):
            for c in range(self.cols - 1):
                a = self.intersections[r][c]
                b = self.intersections[r][c + 1]
                self.roads.append(Road((a.center_x, a.center_y),
                                       (b.center_x, b.center_y), 'E'))

        # Internal vertical roads (S-direction).
        for r in range(self.rows - 1):
            for c in range(self.cols):
                a = self.intersections[r][c]
                b = self.intersections[r + 1][c]
                self.roads.append(Road((a.center_x, a.center_y),
                                       (b.center_x, b.center_y), 'S'))

        # Link neighbor references so inter-intersection transit works.
        for r in range(self.rows):
            for c in range(self.cols):
                ix = self.intersections[r][c]
                ix.neighbors['N'] = self.intersections[r - 1][c] if r > 0 else None
                ix.neighbors['S'] = self.intersections[r + 1][c] if r < self.rows - 1 else None
                ix.neighbors['E'] = self.intersections[r][c + 1] if c < self.cols - 1 else None
                ix.neighbors['W'] = self.intersections[r][c - 1] if c > 0 else None

        # Set green-wave offset: each column offset by (spacing / car_speed).
        # Car speed: 4 px/frame * 50 fps = 200 px/s.
        _CAR_SPEED_PX_S = 200.0
        for r in range(self.rows):
            for c in range(self.cols):
                offset = c * (self.spacing_x / _CAR_SPEED_PX_S)
                self.intersections[r][c].phase_manager.phase_offset_s = offset

        # Edge roads (entry/exit stubs from world boundary).
        self._build_edge_roads(ox, oy)

    def _build_edge_roads(self, ox: int, oy: int) -> None:
        half = ROAD_WIDTH // 2

        for r in range(self.rows):
            # West edge → leftmost intersection.
            a = self.intersections[r][0]
            self.roads.append(
                Road((max(0, a.center_x - _EDGE_LEN), a.center_y),
                     (a.center_x, a.center_y), 'E'))
            # Rightmost intersection → East edge.
            b = self.intersections[r][self.cols - 1]
            self.roads.append(
                Road((b.center_x, b.center_y),
                     (min(SIM_WIDTH, b.center_x + _EDGE_LEN), b.center_y), 'E'))

        for c in range(self.cols):
            # North edge → topmost intersection.
            a = self.intersections[0][c]
            self.roads.append(
                Road((a.center_x, max(0, a.center_y - _EDGE_LEN)),
                     (a.center_x, a.center_y), 'S'))
            # Bottommost intersection → South edge.
            b = self.intersections[self.rows - 1][c]
            self.roads.append(
                Road((b.center_x, b.center_y),
                     (b.center_x, min(HEIGHT, b.center_y + _EDGE_LEN)), 'S'))

    # ------------------------------------------------------------------
    # Public rebuild (called when grid params change)
    # ------------------------------------------------------------------

    def rebuild(self, rows: int, cols: int,
                spacing_x: int, spacing_y: int) -> None:
        self.rows      = rows
        self.cols      = cols
        self.spacing_x = spacing_x
        self.spacing_y = spacing_y
        self._build()

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, dt: float,
               spawn_multipliers: dict[str, float] | None = None,
               scheme: str = 'adaptive') -> None:
        for ix in self.all_intersections:
            ix.phase_manager.scheme = scheme
            if spawn_multipliers:
                for d, m in spawn_multipliers.items():
                    ix.spawn_multipliers[d] = m
            ix.update(dt)
        # Route cars departing toward neighbours.
        for ix in self.all_intersections:
            for car, neighbor in ix.flush_departing():
                neighbor.receive_car(car)

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------

    def draw(self, screen: pygame.Surface, draw_car_fn, camera=None) -> None:
        """Draw background, roads, intersection overlays, then cars."""
        # Sim-area background.
        pygame.draw.rect(screen, DARK_GRAY, (0, 0, SIM_WIDTH, HEIGHT))

        # Road segments.
        for road in self.roads:
            road.draw(screen, camera)

        # Draw intersection box + traffic lights for each node.
        for ix in self.all_intersections:
            _draw_intersection_box(screen, ix, camera)
            draw_traffic_lights(screen, ix.traffic_lights,
                                ix.center_x, ix.center_y, camera)

        # Cars (caller supplies the per-car draw function).
        for ix in self.all_intersections:
            for queue in ix.car_queues.values():
                for car in queue:
                    draw_car_fn(car, camera)

    # ------------------------------------------------------------------
    # Aggregate statistics
    # ------------------------------------------------------------------

    @property
    def all_intersections(self) -> list[Intersection]:
        return [ix for row in self.intersections for ix in row]

    @property
    def total_cars(self) -> int:
        return sum(ix.total_cars for ix in self.all_intersections)

    @property
    def average_wait_time(self) -> float:
        processed = [ix for ix in self.all_intersections if ix.total_cars > 0]
        if not processed:
            return 0.0
        total_w = sum(ix.average_wait_time * ix.total_cars for ix in processed)
        total_n = sum(ix.total_cars for ix in processed)
        return total_w / total_n


# ------------------------------------------------------------------
# Helper – draw the intersection box at a given centre
# ------------------------------------------------------------------

def _draw_intersection_box(screen: pygame.Surface, ix: Intersection,
                           camera=None) -> None:
    """Re-draw the grey intersection square that roads pass through."""
    from const import INTERSECTION_SIZE
    lw = 3
    half = INTERSECTION_SIZE // 2
    ox = ix.center_x - half + 20
    oy = ix.center_y - half + 20

    if camera:
        sx, sy = camera.world_to_screen(ox, oy)
        size = max(1, int(camera.scale(INTERSECTION_SIZE)))
        slw  = max(1, int(camera.scale(lw)))
        # Outer border.
        pygame.draw.rect(screen, LINE_COLOR, (sx, sy, size, size))
        # Inner fill.
        pygame.draw.rect(screen, GRAY,
                         (sx + slw, sy + slw,
                          size - slw * 2, size - slw * 2))
    else:
        # Outer border square.
        pygame.draw.rect(screen, LINE_COLOR,
                         (ox, oy, INTERSECTION_SIZE, INTERSECTION_SIZE))
        # Inner fill.
        pygame.draw.rect(screen, GRAY,
                         (ox + lw, oy + lw,
                          INTERSECTION_SIZE - lw * 2, INTERSECTION_SIZE - lw * 2))
