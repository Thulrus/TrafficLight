"""renderer.py — Draws the network, the traffic, and the congestion on it.

Three deliberate choices here, all aimed at making the dynamics legible
rather than merely visible:

1. **Cars are coloured by how they are moving, not by what is limiting them.**
   A car cruising at full speed behind a distant leader is still "constrained
   by a car", but it is not stuck, and painting it as though it were made
   every busy frame look like a catastrophe.  Colour follows ``motion``.

2. **The road itself carries a congestion heatmap.**  Counting dots to find a
   queue does not work past about thirty vehicles.  Colouring each stretch of
   road by the mean speed on it makes queues, spillback and green waves
   readable instantly, at any scale.

3. **Roads are drawn as roads.**  Casing, surface, lane markings, and real
   signal heads at the stop line.  A wireframe of thin lines and dots is
   readable but gives no sense of place, and that costs engagement for very
   little saved effort.
"""

from __future__ import annotations
import pygame

from network import LaneSegment, Network, ConflictZone
from intersection2 import LANE_W
from charts import congestion_color

# ── Surfaces ───────────────────────────────────────────────────────────────
BG_COLOR      = (22, 24, 26)
ROAD_CASING   = (38, 41, 44)
ROAD_SURFACE  = (52, 56, 60)
LANE_MARK     = (96, 100, 96)
CENTRE_MARK   = (120, 112, 70)

# Half-width of one lane's ribbon, derived from the lane spacing the
# geometry actually uses.  These were independent constants and had drifted:
# ribbons were drawn 26 px wide while lane centres sat 13 px apart, so every
# lane was painted over its neighbour and a two-way road looked like one
# wide smear.  Derive it so they cannot disagree again.
ROAD_HALF_W   = LANE_W / 2.0

# ── Signals ────────────────────────────────────────────────────────────────
SIGNAL_COLORS = {
    'RED':    (232,  62,  54),
    'YELLOW': (236, 188,  52),
    'GREEN':  ( 62, 206, 108),
}
SIGNAL_DARK = {
    'RED':    (70, 30, 30),
    'YELLOW': (70, 60, 28),
    'GREEN':  (28, 64, 42),
}

# ── Vehicles, coloured by MOTION ───────────────────────────────────────────
MOTION_COLORS = {
    'FREE':    (118, 208, 240),
    'SLOW':    (236, 188,  52),
    'STOPPED': (232,  86,  62),
}

INCIDENT_COLOR = (226, 62, 54)
DEBUG_COLOR    = (86, 86, 82)

CAR_LEN   = 11.0
CAR_WIDTH = 7.0
# Hit-test radius, kept for click-selection in ui2.
CAR_RADIUS = 6.0


def _to_screen(pos, camera):
    if camera:
        return camera.world_to_screen(*pos)
    return (int(pos[0]), int(pos[1]))


# ── Congestion measurement ─────────────────────────────────────────────────

# Length of one heatmap bin along a segment, in world px.  Small enough that
# a growing queue visibly extends back from the stop line, large enough that
# a road with a few cars on it does not turn into confetti.
HEAT_BIN_PX = 26.0


def segment_congestion(network: Network) -> dict[int, list[float]]:
    """Congestion (0 free .. 1 stopped) binned ALONG every occupied segment.

    Averaging over a whole segment would paint a 190 px approach solid red
    because eight cars are stopped at its far end — which reports the right
    fact in the wrong place.  Binning along the segment instead shows the
    queue's actual extent, so its growth and discharge are visible as
    movement rather than as a colour change.

    Bins with no vehicle are left at -1 and render as plain asphalt: an empty
    road is not a free-flowing one, and the two should not look alike.

    Grouped from ``network.cars`` rather than ``network.seg_index``.  The
    index is a within-tick structure: it is rebuilt at the start of a tick,
    so by the time a frame is drawn it still lists any car that finished its
    route during that tick.  ``network.cars`` is authoritative at every point
    between ticks, which is when rendering happens.
    """
    buckets: dict[int, tuple[LaneSegment, list]] = {}
    for car in network.cars:
        if car.route.finished:
            continue
        seg = car.route.current
        buckets.setdefault(id(seg), (seg, []))[1].append(car)

    out: dict[int, list[float]] = {}
    for key, (seg, cars) in buckets.items():
        n_bins = max(1, int(seg.length_px / HEAT_BIN_PX))
        sums = [0.0] * n_bins
        counts = [0] * n_bins
        for c in cars:
            desired = c.max_speed if c.max_speed > 0 else 1.0
            b = int(c.dist_along / max(1.0, seg.length_px) * n_bins)
            b = max(0, min(n_bins - 1, b))
            sums[b] += max(0.0, min(1.0, 1.0 - c.speed / desired))
            counts[b] += 1
        out[key] = [(sums[i] / counts[i]) if counts[i] else -1.0
                    for i in range(n_bins)]
    return out


# ── Road drawing ───────────────────────────────────────────────────────────

def _tint(congestion: float):
    """Blend the congestion ramp over asphalt; free-flow stays recessive."""
    ramp = congestion_color(congestion)
    f = 0.25 + 0.75 * congestion
    return tuple(int(ROAD_SURFACE[i] + (ramp[i] - ROAD_SURFACE[i]) * f)
                 for i in range(3))


def draw_road_body(screen, seg: LaneSegment, camera, bins=None):
    """Draw one lane segment as a road ribbon, heat-tinted bin by bin."""
    if len(seg.waypoints) < 2:
        return
    pts = [_to_screen(wp, camera) for wp in seg.waypoints]
    scale = camera.scale(1.0) if camera else 1.0

    casing_w = max(3, int(ROAD_HALF_W * 2 * scale) + 2)
    surf_w   = max(2, int(ROAD_HALF_W * 2 * scale))

    pygame.draw.lines(screen, ROAD_CASING, False, pts, casing_w)

    if seg.blocked:
        pygame.draw.lines(screen, INCIDENT_COLOR, False, pts, surf_w)
    elif not bins:
        pygame.draw.lines(screen, ROAD_SURFACE, False, pts, surf_w)
    else:
        # Base asphalt first, then paint only the bins that hold vehicles.
        pygame.draw.lines(screen, ROAD_SURFACE, False, pts, surf_w)
        n = len(bins)
        step = seg.length_px / n
        for i, c in enumerate(bins):
            if c < 0.0:
                continue
            a = _to_screen(seg.pos_at(i * step), camera)
            b = _to_screen(seg.pos_at(min(seg.length_px, (i + 1) * step)),
                           camera)
            if a != b:
                pygame.draw.line(screen, _tint(c), a, b, surf_w)

    if seg.blocked:
        # Hatch the closed stretch so it reads as deliberate, not as a jam.
        mid = seg.pos_at(seg.length_px * 0.5)
        mx, my = _to_screen(mid, camera)
        r = max(4, int(9 * scale))
        pygame.draw.line(screen, (255, 235, 235),
                         (mx - r, my - r), (mx + r, my + r), 2)
        pygame.draw.line(screen, (255, 235, 235),
                         (mx - r, my + r), (mx + r, my - r), 2)


def draw_stop_line(screen, seg: LaneSegment, camera):
    """Stop bar plus a signal head, drawn only where a signal exists."""
    if seg.stop_line_dist is None or seg.signal_group is None:
        return
    scale = camera.scale(1.0) if camera else 1.0
    state = seg.signal_group.state

    d = max(0.0, seg.stop_line_dist)
    sx, sy = seg.pos_at(d)
    ddx, ddy = seg.direction_at(d)
    px, py = -ddy, ddx     # perpendicular

    half = ROAD_HALF_W
    p1 = _to_screen((sx - px * half, sy - py * half), camera)
    p2 = _to_screen((sx + px * half, sy + py * half), camera)
    pygame.draw.line(screen, (216, 216, 210), p1, p2, max(1, int(2 * scale)))

    # Signal head sits beside the road on the driver's right.
    hx = sx + px * (half + 7) - ddx * 4
    hy = sy + py * (half + 7) - ddy * 4
    cx, cy = _to_screen((hx, hy), camera)
    r = max(2, int(4.5 * scale))
    if r >= 3:
        pygame.draw.circle(screen, (18, 18, 18), (cx, cy), r + 2)
    pygame.draw.circle(screen, SIGNAL_COLORS.get(state, (200, 60, 60)),
                       (cx, cy), r)
    # A soft halo makes the state readable when zoomed out.
    if r >= 3:
        pygame.draw.circle(screen, SIGNAL_DARK.get(state, (60, 30, 30)),
                           (cx, cy), r + 3, 1)


def draw_conflict_zone(screen, cz: ConflictZone, camera):
    cx, cy = _to_screen(cz.center, camera)
    r = max(2, int(camera.scale(cz.radius) if camera else cz.radius))
    pygame.draw.circle(screen, DEBUG_COLOR, (cx, cy), r, 1)


# ── Vehicles ───────────────────────────────────────────────────────────────

def draw_car(screen, car, camera):
    """Oriented vehicle body, coloured by how it is actually moving."""
    wx, wy = car.world_pos
    sx, sy = _to_screen((wx, wy), camera)
    scale = camera.scale(1.0) if camera else 1.0
    color = MOTION_COLORS.get(car.motion, (170, 170, 170))

    half_l = CAR_LEN * 0.5 * scale
    half_w = CAR_WIDTH * 0.5 * scale

    if half_l < 2.0:
        pygame.draw.circle(screen, color, (sx, sy), max(1, int(half_l + 1)))
        return

    dx, dy = car.direction
    pxv, pyv = -dy, dx
    corners = [
        (sx + dx * half_l + pxv * half_w, sy + dy * half_l + pyv * half_w),
        (sx + dx * half_l - pxv * half_w, sy + dy * half_l - pyv * half_w),
        (sx - dx * half_l - pxv * half_w, sy - dy * half_l - pyv * half_w),
        (sx - dx * half_l + pxv * half_w, sy - dy * half_l + pyv * half_w),
    ]
    pygame.draw.polygon(screen, color, corners)
    # Windscreen nub: shows heading without a separate line sticking out.
    if half_l > 3.5:
        pygame.draw.line(screen, (24, 26, 28),
                         (sx + dx * half_l * 0.15, sy + dy * half_l * 0.15),
                         (sx + dx * half_l * 0.75, sy + dy * half_l * 0.75),
                         max(1, int(scale)))


def draw_car_selection(screen, car, camera):
    if car is None:
        return
    sx, sy = _to_screen(car.world_pos, camera)
    scale = camera.scale(1.0) if camera else 1.0
    r = max(6, int(CAR_LEN * scale))
    pygame.draw.circle(screen, (255, 255, 255), (sx, sy), r, 2)
    # Highlight the rest of this car's planned route.
    rem = car.route.segments[car.route.idx:]
    for seg in rem[:8]:
        pts = [_to_screen(wp, camera) for wp in seg.waypoints]
        if len(pts) > 1:
            pygame.draw.lines(screen, (255, 255, 255, 90), False, pts, 1)


# ── Whole-network draw ─────────────────────────────────────────────────────

def draw_network(screen, network: Network, camera=None,
                 sim_width: int = 800, height: int = 920,
                 show_conflict_zones: bool = False,
                 heatmap: bool = True) -> None:
    pygame.draw.rect(screen, BG_COLOR, (0, 0, sim_width, height))

    cong = segment_congestion(network) if heatmap else {}

    for seg in network.segments.values():
        draw_road_body(screen, seg, camera, cong.get(id(seg)))

    for seg in network.segments.values():
        draw_stop_line(screen, seg, camera)

    if show_conflict_zones:
        for cz in network.conflict_zones.values():
            draw_conflict_zone(screen, cz, camera)

    for car in network.cars:
        draw_car(screen, car, camera)


_badge_font = None


def _get_badge_font():
    global _badge_font
    if _badge_font is None:
        _badge_font = pygame.font.SysFont('monospace', 11, bold=True)
    return _badge_font


def draw_spawners(screen, spawners, camera=None, selected=None) -> None:
    """Entry points, coloured by how much of their demand they are absorbing.

    A spawner turns amber then red when its pending queue grows — that is
    demand the network is refusing to accept, and it should be visible on the
    map rather than buried in a statistic.
    """
    for sp in spawners:
        wx, wy = sp.entry.waypoints[0]
        sx, sy = _to_screen((wx, wy), camera)
        q = sp.queue_depth
        if q == 0:
            col = (92, 196, 120)
        elif q < sp.max_queue * 0.5:
            col = (236, 188, 52)
        else:
            col = (232, 62, 54)
        r = 6 if sp is not selected else 8
        pygame.draw.circle(screen, (18, 20, 22), (sx, sy), r + 2)
        pygame.draw.circle(screen, col, (sx, sy), r)
        if sp is selected:
            pygame.draw.circle(screen, (255, 255, 255), (sx, sy), r + 4, 2)
        if q > 0:
            lbl = _get_badge_font().render(str(q), True, col)
            screen.blit(lbl, (sx + r, sy - r - lbl.get_height() + 2))


def draw_intersection_boxes(screen, grid, camera, selected=None,
                            stats=None) -> None:
    """Junction outlines, plus a queue-pressure tint when stats are supplied."""
    for col in grid:
        for inter in col:
            b = inter.box_half
            sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
            size = max(4, int(camera.scale(b * 2)))
            if stats is not None:
                st = stats.get(inter.inter_id)
                if st is not None and st.stopped_total > 0:
                    # Saturates at 20 queued vehicles.
                    tint = congestion_color(min(1.0, st.stopped_total / 20.0))
                    s = pygame.Surface((size, size), pygame.SRCALPHA)
                    s.fill((*tint, 60))
                    screen.blit(s, (sx, sy))
            border = (150, 200, 235) if inter is selected else (72, 76, 80)
            pygame.draw.rect(screen, border, (sx, sy, size, size), 1)
