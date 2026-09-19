"""charts.py — Chart widgets drawn straight onto the pygame surface.

These exist so the simulation can be *read* rather than merely watched.  Each
form is chosen for the job its data does:

  strip chart          change over time      -> thin 2px lines, recessive grid
  fundamental diagram  regime / phase state  -> scatter with an ageing trail
  space-time diagram   propagation of waves  -> sequential congestion heatmap
  queue bars           magnitude comparison  -> bars anchored to a zero line

Colour rules followed here (they are not stylistic preferences — they decide
whether the chart is readable at all):

  * Series identity uses a fixed categorical order, never cycled, validated
    for colour-vision deficiency against this dark surface.
  * Congestion uses a *sequential* ramp that is monotonic in lightness, so the
    ordering survives any form of colour blindness and greyscale printing.
  * Text never wears a series colour; a colour swatch beside the label carries
    identity instead.
  * Every multi-series chart carries a legend.
  * One y-axis per chart.  Two measures on different scales get two charts.
"""

from __future__ import annotations

import pygame

# ── Surface & ink ──────────────────────────────────────────────────────────
SURFACE      = (26, 26, 25)
PANEL_BG     = (32, 32, 31)
GRID         = (56, 56, 54)
AXIS         = (86, 86, 82)
TEXT_PRIMARY = (255, 255, 255)
TEXT_SECOND  = (195, 194, 183)
TEXT_MUTED   = (138, 137, 130)

# ── Categorical series colours ─────────────────────────────────────────────
# Fixed order, stepped for a dark surface.  Verified with the palette
# validator: lightness band, chroma floor, CVD separation, and contrast all
# pass against surface #1a1a19.  Assign by slot, never by rank.
SERIES = [
    (0x39, 0x87, 0xe5),   # 1 blue
    (0xd9, 0x59, 0x26),   # 2 orange
    (0x19, 0x9e, 0x70),   # 3 aqua
    (0xc9, 0x85, 0x00),   # 4 yellow
    (0xd5, 0x51, 0x81),   # 5 magenta
    (0x90, 0x85, 0xe9),   # 6 violet
]

# ── Congestion ramp (sequential, lightness-monotonic) ──────────────────────
# Indexed by congestion = 1 - speed/desired_speed, so free flow is recessive
# and jams are loud.  A jam should grab the eye; an empty road should not.
_CONGESTION_STOPS = [
    (0.00, (40, 70, 55)),      # free flow — dim, stays in the background
    (0.35, (120, 130, 40)),    # easing off
    (0.60, (200, 140, 30)),    # slowing
    (0.80, (232, 100, 25)),    # heavy
    (1.00, (250, 60, 45)),     # stopped — loud
]


def congestion_color(congestion: float) -> tuple[int, int, int]:
    """Map 0 (free) .. 1 (stopped) onto the sequential congestion ramp."""
    c = max(0.0, min(1.0, congestion))
    for i in range(len(_CONGESTION_STOPS) - 1):
        t0, c0 = _CONGESTION_STOPS[i]
        t1, c1 = _CONGESTION_STOPS[i + 1]
        if c <= t1:
            f = (c - t0) / (t1 - t0) if t1 > t0 else 0.0
            return (int(c0[0] + f * (c1[0] - c0[0])),
                    int(c0[1] + f * (c1[1] - c0[1])),
                    int(c0[2] + f * (c1[2] - c0[2])))
    return _CONGESTION_STOPS[-1][1]


def speed_color(speed: float, desired: float) -> tuple[int, int, int]:
    """Congestion colour for a vehicle travelling at *speed*."""
    if desired <= 0:
        return congestion_color(1.0)
    return congestion_color(1.0 - speed / desired)


# ── Shared chart furniture ─────────────────────────────────────────────────

def _frame(surf, rect, title, font, subtitle=''):
    """Panel background, title and plot area.  Returns the inner plot rect."""
    pygame.draw.rect(surf, PANEL_BG, rect, border_radius=4)
    y = rect.y + 4
    if title:
        surf.blit(font.render(title, True, TEXT_SECOND), (rect.x + 7, y))
        y += font.get_height() + 1
    if subtitle:
        surf.blit(font.render(subtitle, True, TEXT_MUTED), (rect.x + 7, y))
        y += font.get_height() + 1
    return pygame.Rect(rect.x + 34, y + 2,
                       rect.width - 42, rect.bottom - y - 16)


def _grid(surf, plot, n=3):
    """Recessive horizontal gridlines — present, never competing with data."""
    for i in range(n + 1):
        gy = plot.y + int(i * plot.height / n)
        pygame.draw.line(surf, GRID, (plot.x, gy), (plot.right, gy), 1)


def _y_labels(surf, plot, lo, hi, font, fmt='{:.0f}', n=3):
    for i in range(n + 1):
        val = hi - (hi - lo) * i / n
        gy = plot.y + int(i * plot.height / n)
        lbl = font.render(fmt.format(val), True, TEXT_MUTED)
        surf.blit(lbl, (plot.x - lbl.get_width() - 4, gy - lbl.get_height() // 2))


def draw_strip_chart(surf, rect, series_list, font, title='',
                     subtitle='', y_fmt='{:.0f}', y_min=None, y_max=None):
    """Line chart of one or more RollingSeries against simulation time.

    ``series_list`` is [(label, RollingSeries, slot_index), ...].  A single
    series needs no legend — the title names it.  Two or more always get one,
    plus a direct value label at the right-hand end, so identity never rests
    on colour alone.
    """
    plot = _frame(surf, rect, title, font, subtitle)
    if plot.height < 12:
        return

    populated = [(lbl, s, i) for lbl, s, i in series_list if len(s) > 1]
    if not populated:
        _grid(surf, plot)
        msg = font.render('collecting…', True, TEXT_MUTED)
        surf.blit(msg, (plot.centerx - msg.get_width() // 2,
                        plot.centery - msg.get_height() // 2))
        return

    # One shared y-scale. Never a second axis: two scales on one frame make
    # any crossing point meaningless.
    lo = y_min if y_min is not None else 0.0
    hi = y_max if y_max is not None else max(s.range()[1] for _, s, _ in populated)
    if hi - lo < 1e-9:
        hi = lo + 1.0
    hi *= 1.08

    t_lo = min(s.points[0][0] for _, s, _ in populated)
    t_hi = max(s.points[-1][0] for _, s, _ in populated)
    if t_hi - t_lo < 1e-6:
        t_hi = t_lo + 1.0

    _grid(surf, plot)
    _y_labels(surf, plot, lo, hi, font, y_fmt)

    for label, s, slot in populated:
        col = SERIES[slot % len(SERIES)]
        pts = []
        for t, v in s.points:
            px = plot.x + int((t - t_lo) / (t_hi - t_lo) * plot.width)
            py = plot.bottom - int((v - lo) / (hi - lo) * plot.height)
            pts.append((px, max(plot.y, min(plot.bottom, py))))
        if len(pts) > 1:
            pygame.draw.lines(surf, col, False, pts, 2)

    # Legend: swatch carries identity, text stays in ink.
    if len(populated) > 1:
        lx = plot.x + 2
        ly = rect.bottom - font.get_height() - 1
        for label, s, slot in populated:
            col = SERIES[slot % len(SERIES)]
            pygame.draw.rect(surf, col, (lx, ly + 4, 7, 7), border_radius=2)
            txt = font.render(f'{label} {y_fmt.format(s.latest)}',
                              True, TEXT_MUTED)
            surf.blit(txt, (lx + 10, ly))
            lx += 10 + txt.get_width() + 10
    else:
        label, s, _ = populated[0]
        txt = font.render(y_fmt.format(s.latest), True, TEXT_PRIMARY)
        surf.blit(txt, (plot.right - txt.get_width(), rect.bottom -
                        font.get_height() - 1))


def draw_fundamental_diagram(surf, rect, fd, font, title='Fundamental diagram'):
    """Flow vs density, with an ageing trail showing the path taken.

    The trail is the point of this chart.  A single dot says what the network
    is doing; the trail says how it got there — and whether it is retracing
    its own path or looping, which is what hysteresis looks like.
    """
    subtitle = 'flow vs density — trail shows hysteresis'
    plot = _frame(surf, rect, title, font, subtitle)
    if plot.height < 12:
        return

    _grid(surf, plot)
    pygame.draw.line(surf, AXIS, (plot.x, plot.bottom),
                     (plot.right, plot.bottom), 1)
    pygame.draw.line(surf, AXIS, (plot.x, plot.y), (plot.x, plot.bottom), 1)

    pts = list(fd.points)
    if len(pts) < 2:
        msg = font.render('collecting…', True, TEXT_MUTED)
        surf.blit(msg, (plot.centerx - msg.get_width() // 2,
                        plot.centery - msg.get_height() // 2))
        return

    d_max, f_max = fd.ranges()
    _y_labels(surf, plot, 0, f_max, font, '{:.0f}')

    n = len(pts)
    screen_pts = []
    for (d, f, _t) in pts:
        px = plot.x + int(min(1.0, d / d_max) * plot.width)
        py = plot.bottom - int(min(1.0, f / f_max) * plot.height)
        screen_pts.append((px, py))

    # Older points fade toward the surface; the present is brightest.
    for i in range(n - 1):
        age = i / max(1, n - 1)
        base = SERIES[0]
        col = tuple(int(SURFACE[k] + (base[k] - SURFACE[k]) * (0.15 + 0.85 * age))
                    for k in range(3))
        pygame.draw.line(surf, col, screen_pts[i], screen_pts[i + 1], 2)

    cx, cy = screen_pts[-1]
    pygame.draw.circle(surf, SURFACE, (cx, cy), 6)       # 2px surface ring
    pygame.draw.circle(surf, SERIES[1], (cx, cy), 4)

    d, f, _ = pts[-1]
    lbl = font.render(f'{d:.1f} veh/kpx · {f:.0f}/min', True, TEXT_PRIMARY)
    surf.blit(lbl, (plot.right - lbl.get_width(), rect.bottom -
                    font.get_height() - 1))
    ax = font.render('density →', True, TEXT_MUTED)
    surf.blit(ax, (plot.x + 2, rect.bottom - font.get_height() - 1))


def draw_space_time(surf, rect, rec, font, title='Space-time'):
    """Corridor position (y) against time (x), coloured by congestion.

    Jams travelling upstream against the flow appear as stripes leaning one
    way; a working green wave appears as clean diagonal bands of free flow.
    """
    subtitle = rec.label or 'select a corridor'
    plot = _frame(surf, rect, title, font, subtitle)
    if plot.height < 12:
        return

    cols = list(rec.columns)
    if not cols:
        pygame.draw.rect(surf, SURFACE, plot)
        msg = font.render('collecting…', True, TEXT_MUTED)
        surf.blit(msg, (plot.centerx - msg.get_width() // 2,
                        plot.centery - msg.get_height() // 2))
        return

    pygame.draw.rect(surf, SURFACE, plot)
    n_cols = len(cols)
    n_bins = rec.n_bins
    # Stretch the history across the full plot width so short runs do not
    # leave the chart mostly empty, and long ones stay comparable.
    cw_f = plot.width / max(1, n_cols)
    bh_f = plot.height / max(1, n_bins)
    cw = max(1, int(cw_f + 0.999))
    bh = max(1, int(bh_f + 0.999))

    for ci, col in enumerate(cols):
        px = plot.x + int(ci * cw_f)
        for bi, v in enumerate(col):
            if v < 0.0:
                continue     # empty bin: show the surface, not a fake jam
            py = plot.y + int(bi * bh_f)
            pygame.draw.rect(surf, speed_color(v, 120.0), (px, py, cw, bh))

    lbl = font.render('time →', True, TEXT_MUTED)
    surf.blit(lbl, (plot.x + 2, rect.bottom - font.get_height() - 1))
    key = font.render('bright = stopped', True, TEXT_MUTED)
    surf.blit(key, (plot.right - key.get_width(),
                    rect.bottom - font.get_height() - 1))


def draw_queue_bars(surf, rect, entries, font, title='Queues by intersection'):
    """Horizontal bars of stopped vehicles per intersection.

    ``entries`` is [(label, ns_count, ew_count), ...].
    """
    plot = _frame(surf, rect, title, font, 'stopped vehicles')
    if not entries or plot.height < 10:
        return

    # Legend: two swatches, so the pair of bars is never colour-only.
    # Right-aligned on the title row, where there is always free space.
    ly = rect.y + 4
    lx = rect.right - 4
    for j, name in reversed(list(enumerate(('NS', 'EW')))):
        t = font.render(name, True, TEXT_MUTED)
        lx -= t.get_width()
        surf.blit(t, (lx, ly))
        lx -= 10
        pygame.draw.rect(surf, SERIES[j], (lx, ly + 4, 7, 7), border_radius=2)
        lx -= 8

    # Floor the scale so a handful of queued cars does not render as a
    # maxed-out bar. Bars should say "how big", not just "biggest here".
    peak = max(10, max(max(ns, ew) for _, ns, ew in entries))
    row_h = max(7, min(16, plot.height // max(1, len(entries))))
    label_w = 46

    for i, (label, ns, ew) in enumerate(entries):
        y = plot.y + i * row_h
        if y + row_h > plot.bottom:
            break
        surf.blit(font.render(label, True, TEXT_MUTED), (rect.x + 4, y))
        bar_x = plot.x + label_w
        bar_w = plot.right - bar_x
        half = max(2, (row_h - 3) // 2)
        for j, val in enumerate((ns, ew)):
            w = int(val / peak * bar_w)
            col = SERIES[j]
            # 2px surface gap keeps adjacent fills from reading as one bar.
            pygame.draw.rect(surf, col, (bar_x, y + j * (half + 1), w, half),
                             border_radius=2)
        val_txt = font.render(f'{ns}/{ew}', True, TEXT_MUTED)
        surf.blit(val_txt, (plot.right - val_txt.get_width(), y))
