"""renderer.py — Dot-on-line renderer for the v2 simulation.

Cars are filled circles whose colour encodes their current state.
Lane segments are thin polylines.
Stop lines are short perpendicular ticks that change colour with the signal.
The camera from camera.py is used for pan/zoom.
"""

from __future__ import annotations
import pygame

from network import LaneSegment, Network, ConflictZone

# ── Visual settings ────────────────────────────────────────────────────────────

BG_COLOR = (25, 25, 25)

# Segment colours indexed by a user-supplied tag (default = 'default').
SEGMENT_COLORS: dict[str, tuple[int, int, int]] = {
    'default': (70, 110, 70),
    'NS':      (60, 140, 130),   # North–South roads
    'EW':      (160, 140, 50),   # East–West roads
    'turn':    (90, 90, 110),    # Turn paths inside intersection
}

STOP_LINE_COLORS = {
    'RED':    (220,  50,  50),
    'YELLOW': (220, 200,  50),
    'GREEN':  ( 50, 220,  50),
}

# Car fill colour by state.
CAR_COLORS: dict[str, tuple[int, int, int]] = {
    'MOVING':            (100, 210, 100),
    'WAITING_CAR':       (220, 200,  50),
    'WAITING_LIGHT':     (220, 110,  40),
    'WAITING_CONFLICT':  ( 80, 140, 220),
}

CAR_RADIUS  = 5    # world-space pixels (scaled by camera)
SEGMENT_WIDTH = 2  # screen pixels (not scaled — always thin)
STOP_TICK   = 12   # half-length of stop-line tick in world px
DEBUG_COLOR = (80, 80, 80)


# ── Segment drawing ────────────────────────────────────────────────────────────

def draw_segment(screen: pygame.Surface, seg: LaneSegment,
                 camera=None, color_tag: str = 'default') -> None:
    """Draw a LaneSegment as a polyline plus an optional stop-line tick."""
    if len(seg.waypoints) < 2:
        return

    color = SEGMENT_COLORS.get(color_tag, SEGMENT_COLORS['default'])

    pts = [_to_screen(wp, camera) for wp in seg.waypoints]
    pygame.draw.lines(screen, color, False, pts, SEGMENT_WIDTH)

    # Stop-line tick.
    if seg.stop_line_dist is not None:
        sx, sy   = seg.pos_at(seg.stop_line_dist)
        ddx, ddy = seg.direction_at(seg.stop_line_dist)
        # Perpendicular unit vector.
        px, py = -ddy, ddx

        tick = STOP_TICK * (camera.scale(1) if camera else 1)
        p1 = _to_screen((sx - px * STOP_TICK, sy - py * STOP_TICK), camera)
        p2 = _to_screen((sx + px * STOP_TICK, sy + py * STOP_TICK), camera)

        state = seg.signal_group.state if seg.signal_group else 'RED'
        pygame.draw.line(screen, STOP_LINE_COLORS.get(state, STOP_LINE_COLORS['RED']),
                         p1, p2, 2)

        # Small signal dot at the end of the tick.
        dot_r = max(2, int((camera.scale(4) if camera else 4)))
        pygame.draw.circle(screen, STOP_LINE_COLORS.get(state, STOP_LINE_COLORS['RED']),
                           p2, dot_r)


def draw_conflict_zone(screen: pygame.Surface, cz: ConflictZone,
                       camera=None) -> None:
    """Draw a conflict zone as a faint circle (debug overlay)."""
    cx, cy = _to_screen(cz.center, camera)
    r = max(2, int(camera.scale(cz.radius) if camera else cz.radius))
    pygame.draw.circle(screen, DEBUG_COLOR, (cx, cy), r, 1)


# ── Car drawing ────────────────────────────────────────────────────────────────

def draw_car(screen: pygame.Surface, car, camera=None) -> None:
    """Draw a car as a filled circle with a tiny direction nub."""
    wx, wy = car.world_pos
    sx, sy = _to_screen((wx, wy), camera)
    r = max(2, int(camera.scale(CAR_RADIUS) if camera else CAR_RADIUS))

    color = CAR_COLORS.get(car.state, (180, 180, 180))
    pygame.draw.circle(screen, color, (sx, sy), r)

    # Direction nub — a short line pointing forward.
    dx, dy = car.direction
    nub_len = r * 1.8
    tip = (int(sx + dx * nub_len), int(sy + dy * nub_len))
    pygame.draw.line(screen, (255, 255, 255), (sx, sy), tip, 1)


def draw_car_selection(screen: pygame.Surface, car, camera=None) -> None:
    """Draw a white ring around the selected car."""
    if car is None:
        return
    wx, wy = car.world_pos
    sx, sy = _to_screen((wx, wy), camera)
    r = max(2, int(camera.scale(CAR_RADIUS) if camera else CAR_RADIUS))
    pygame.draw.circle(screen, (255, 255, 255), (sx, sy), r + 4, 2)


# ── Lane separator drawing ─────────────────────────────────────────────────────

LANE_SEP_COLOR = (45, 55, 45)   # faint; visible against BG_COLOR (25,25,25)


def _draw_lane_sep_pair(screen: pygame.Surface,
                        seg_a: LaneSegment, seg_b: LaneSegment,
                        camera=None) -> None:
    """Draw a faint dashed midpoint line between two adjacent lane segments."""
    n = max(len(seg_a.waypoints), len(seg_b.waypoints))
    # Sample midpoints along both polylines at equal distance intervals.
    samples = max(4, n * 4)
    pts = []
    for k in range(samples + 1):
        frac = k / samples
        d_a = frac * seg_a.length_px
        d_b = frac * seg_b.length_px
        ax, ay = seg_a.pos_at(d_a)
        bx, by = seg_b.pos_at(d_b)
        pts.append(_to_screen(((ax + bx) / 2, (ay + by) / 2), camera))
    # Draw as dashes (every other segment of 4 pts).
    seg_size = 4
    for i in range(0, len(pts) - 1, seg_size * 2):
        for j in range(seg_size):
            if i + j + 1 < len(pts):
                pygame.draw.line(screen, LANE_SEP_COLOR, pts[i + j], pts[i + j + 1], 1)


def draw_intersection_lanes(screen: pygame.Surface, inter, camera=None) -> None:
    """Draw faint lane separators for all multi-lane arms of an intersection."""
    for lane_list in (inter.n_approaches, inter.s_approaches,
                      inter.e_approaches, inter.w_approaches,
                      inter.n_straights,  inter.s_straights,
                      inter.e_straights,  inter.w_straights):
        for i in range(len(lane_list) - 1):
            _draw_lane_sep_pair(screen, lane_list[i], lane_list[i + 1], camera)


# ── Full network draw ──────────────────────────────────────────────────────────

def draw_network(screen: pygame.Surface, network: Network,
                 camera=None,
                 sim_width: int = 800, height: int = 920,
                 show_conflict_zones: bool = False) -> None:
    """Draw background, all segments, conflict zones (optional), then all cars."""
    pygame.draw.rect(screen, BG_COLOR, (0, 0, sim_width, height))

    for seg in network.segments.values():
        tag = getattr(seg, 'color_tag', 'default')
        draw_segment(screen, seg, camera, tag)

    # Lane separators for multi-lane intersections.
    for inter in network.intersections.values():
        draw_intersection_lanes(screen, inter, camera)

    if show_conflict_zones:
        for cz in network.conflict_zones.values():
            draw_conflict_zone(screen, cz, camera)

    for car in network.cars:
        draw_car(screen, car, camera)


_badge_font: pygame.font.Font | None = None


def _get_badge_font() -> pygame.font.Font:
    global _badge_font
    if _badge_font is None:
        _badge_font = pygame.font.SysFont('monospace', 11, bold=True)
    return _badge_font


def draw_spawners(screen: pygame.Surface, spawners: list,
                  camera=None, selected=None) -> None:
    """Draw a dot at each spawner's entry point.

    Colour encodes load (green < 50%, yellow < 80%, red ≥ 80% based on
    effective_rate vs a nominal max of 2 cars/s).  A small badge in the
    corner shows the pending-queue depth when it is non-zero.
    """
    for sp in spawners:
        wx, wy = sp.entry.waypoints[0]
        sx, sy = _to_screen((wx, wy), camera)
        load = sp.effective_rate / 2.0
        if load < 0.5:
            col = (80, 200, 80)
        elif load < 0.8:
            col = (220, 200, 50)
        else:
            col = (220, 60, 60)
        r = 7 if sp is not selected else 9
        pygame.draw.circle(screen, col, (sx, sy), r)
        pygame.draw.circle(screen, (200, 200, 200), (sx, sy), r, 1)
        if sp is selected:
            pygame.draw.circle(screen, (255, 255, 255), (sx, sy), r + 3, 2)

        # Queue-depth badge
        q = sp.queue_depth
        if q > 0:
            badge_col = (255, 120, 0) if q < 10 else (220, 40, 40)
            lbl  = _get_badge_font().render(str(q), True, badge_col)
            bx   = sx + r - 1
            by   = sy - r - lbl.get_height() + 2
            screen.blit(lbl, (bx, by))


# ── HUD ───────────────────────────────────────────────────────────────────────

def draw_hud(screen: pygame.Surface, network: Network,
             speed: float, paused: bool,
             panel_x: int, font: pygame.font.Font) -> None:
    """Draw a minimal stats block in the right-hand panel."""
    live  = len(network.cars)
    exited = network.total_exited
    avg_w  = network.average_wait_time

    moving   = sum(1 for c in network.cars if c.state == 'MOVING')
    at_light = sum(1 for c in network.cars if c.state == 'WAITING_LIGHT')
    behind   = sum(1 for c in network.cars if c.state == 'WAITING_CAR')

    lines = [
        f'Cars on road : {live}',
        f'Exited       : {exited}',
        f'  Moving     : {moving}',
        f'  At signal  : {at_light}',
        f'  Behind car : {behind}',
        '',
        f'Avg wait     : {avg_w:.1f} s',
        '',
        f'Speed        : {speed:.1f}x',
        'PAUSED' if paused else 'RUNNING',
        '',
        'SPACE  pause/resume',
        '+/-    sim speed',
        'Arrows pan',
        'Scroll zoom',
        'R      reset view',
        'D      debug overlay',
    ]

    for i, line in enumerate(lines):
        surf = font.render(line, True, (200, 200, 200))
        screen.blit(surf, (panel_x + 10, 10 + i * 22))


# ── Helpers ────────────────────────────────────────────────────────────────────

def _to_screen(pos: tuple[float, float], camera) -> tuple[int, int]:
    if camera:
        return camera.world_to_screen(*pos)
    return (int(pos[0]), int(pos[1]))
