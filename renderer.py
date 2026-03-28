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

    if show_conflict_zones:
        for cz in network.conflict_zones.values():
            draw_conflict_zone(screen, cz, camera)

    for car in network.cars:
        draw_car(screen, car, camera)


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
