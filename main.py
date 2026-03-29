"""main.py — 2×N grid of signalised intersections with interactive UI.

Viewport controls:
  Left-click (release, no drag)  → select intersection / spawner / deselect
  Left-click drag                → pan camera
  Middle-mouse drag              → pan camera (unambiguous)
  Right-click                    → select / deselect car
  Scroll wheel                   → zoom in/out (anchored to cursor)
  Arrow keys                     → pan camera
  R                              → reset zoom=1, re-centre on grid
  F / Home                       → fit view — zoom+pan to show full simulation
  D                              → toggle debug overlay
  SPACE                          → pause / resume
  +/-                            → sim speed

Panel controls are mouse-driven (sliders, spinners, cycle buttons).
The Rebuild button (or any grid-dimension change) restarts the simulation.
The Fit view button in the panel does the same as the F key.
"""

import sys
import pygame

from network import Network
from grid_builder import GridBuilder
from renderer import draw_network, draw_spawners, draw_car_selection
from camera import Camera
from ui2 import Panel, PANEL_W
from const import SIM_WIDTH, HEIGHT

FPS        = 50
WIN_WIDTH  = SIM_WIDTH + PANEL_W


def _build(cols: int, rows: int, spacing: float, scheme: str,
           spawn_rate: float, ns_lanes: int = 1, ew_lanes: int = 1) -> tuple:
    net = Network()
    builder = GridBuilder(
        cols=cols, rows=rows,
        spacing=spacing, box_half=35.0,
        green_time=18.0, yellow_time=3.0, clearance=1.5,
        scheme=scheme, min_green=5.0, max_green=30.0, gap_time=3.0,
        ns_lanes=ns_lanes, ew_lanes=ew_lanes,
    )
    grid, spawners = builder.build(net,
                                   origin_x=spacing / 2,
                                   origin_y=spacing / 2,
                                   spawn_rate=spawn_rate,
                                   wave_speed=80.0)
    return net, grid, spawners


def _fit_camera(camera: Camera, grid: list, spacing: float) -> None:
    """Zoom and pan so the whole simulation (including entry stubs) is visible."""
    cols = len(grid)
    rows = len(grid[0])
    al = spacing / 2.0   # arm_length == stub_length
    camera.fit_to_world_rect(-al, -al,
                              cols * spacing + al,
                              rows * spacing + al,
                              margin_px=40)


def main():
    pygame.init()
    screen = pygame.display.set_mode((WIN_WIDTH, HEIGHT))
    pygame.display.set_caption('Traffic Sim v2')
    clock  = pygame.time.Clock()

    init = dict(cols=2, rows=2, spacing=380.0, scheme='fixed',
                ns_lanes=1, ew_lanes=1,
                global_rate=0.65, speed=1.0, paused=False, debug=False)
    panel = Panel(panel_x=SIM_WIDTH, height=HEIGHT, init=init)
    panel.init_font()

    network, grid, spawners = _build(
        init['cols'], init['rows'], init['spacing'], init['scheme'],
        init['global_rate'],
        ns_lanes=init['ns_lanes'], ew_lanes=init['ew_lanes'])

    camera = Camera(SIM_WIDTH, HEIGHT)
    _fit_camera(camera, grid, init['spacing'])

    paused     = False
    speed      = 1.0
    show_debug = False

    # ── Left-mouse-button click/drag state ──────────────────────────
    _lmb_down       = False
    _lmb_start      = (0, 0)
    _drag_last      = (0, 0)
    _is_dragging    = False
    _DRAG_THRESH_SQ = 25      # commit to drag after 5 px of movement
    _cursor         = pygame.SYSTEM_CURSOR_ARROW

    while True:
        clock.tick(FPS)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()

            # ── Panel events ────────────────────────────────────────
            changes = panel.handle_event(event)
            for ch in changes:
                if ch.target == 'global':
                    if ch.param == 'paused':
                        paused = ch.value
                    elif ch.param == 'speed':
                        speed = ch.value
                    elif ch.param == 'debug':
                        show_debug = ch.value
                    elif ch.param == 'global_rate':
                        for sp in spawners:
                            sp.spawns_per_second = ch.value
                    elif ch.param == 'set_scheme':
                        # Live-push scheme to every intersection — no rebuild needed.
                        for icol in grid:
                            for inter in icol:
                                inter.phase_manager.scheme = ch.value
                    elif ch.param == 'fit_view':
                        _fit_camera(camera, grid, panel.globals.spacing)
                    elif ch.param == 'rebuild':
                        network, grid, spawners = _build(
                            panel.globals.cols, panel.globals.rows,
                            panel.globals.spacing, panel.globals.scheme,
                            panel.globals._rate.value,
                            ns_lanes=panel.globals.ns_lanes,
                            ew_lanes=panel.globals.ew_lanes)
                        panel.deselect()
                        _fit_camera(camera, grid, panel.globals.spacing)
                elif ch.param == 'apply_to_all' and panel.selected_inter is not None:
                    # Copy all timing settings from the selected intersection to every other.
                    src = panel.selected_inter.phase_manager
                    for icol in grid:
                        for inter in icol:
                            pm = inter.phase_manager
                            pm.scheme     = src.scheme
                            pm.green_time = src.green_time
                            pm.min_green  = src.min_green
                            pm.max_green  = src.max_green
                            pm.gap_time   = src.gap_time
                            pm.kappa      = src.kappa
                            pm.saturation = src.saturation

            # ── Viewport keyboard ───────────────────────────────────
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    paused = not paused
                    panel.globals._pause.state = paused
                elif event.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                    speed = min(8.0, speed * 1.5)
                    panel.globals._speed.value = speed
                elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    speed = max(0.25, speed / 1.5)
                    panel.globals._speed.value = speed
                elif event.key == pygame.K_d:
                    show_debug = not show_debug
                    panel.globals._debug.state = show_debug
                elif event.key == pygame.K_ESCAPE:
                    panel.deselect()
                elif event.key == pygame.K_r:
                    # Reset zoom=1, re-centre on grid centre
                    _sp = panel.globals.spacing
                    _nc, _nr = len(grid), len(grid[0])
                    camera.zoom = 1.0
                    camera.center_on(_sp / 2 + (_nc - 1) * _sp / 2,
                                     _sp / 2 + (_nr - 1) * _sp / 2)
                elif event.key in (pygame.K_f, pygame.K_HOME):
                    _fit_camera(camera, grid, panel.globals.spacing)

            # ── Left-click: start drag or deferred selection ────────
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mx, my = event.pos
                if mx < SIM_WIDTH:
                    _lmb_down    = True
                    _lmb_start   = (mx, my)
                    _drag_last   = (mx, my)
                    _is_dragging = False

            if event.type == pygame.MOUSEMOTION and _lmb_down:
                mx, my = event.pos
                if not _is_dragging:
                    ddx = mx - _lmb_start[0]
                    ddy = my - _lmb_start[1]
                    if ddx * ddx + ddy * ddy > _DRAG_THRESH_SQ:
                        _is_dragging = True
                if _is_dragging:
                    camera.pan_by_screen_delta(mx - _drag_last[0],
                                               my - _drag_last[1])
                _drag_last = (mx, my)

            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if not _is_dragging and _lmb_down:
                    mx, my = event.pos
                    if mx < SIM_WIDTH:
                        inter = Panel.inter_at(grid, (mx, my), camera)
                        sp    = Panel.spawner_at(spawners, (mx, my), camera)
                        if inter:
                            panel.select_intersection(inter)
                        elif sp:
                            panel.select_spawner(sp)
                        else:
                            panel.deselect()
                _lmb_down    = False
                _is_dragging = False

            # Right-click → select / deselect car
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                mx, my = event.pos
                if mx < SIM_WIDTH:
                    car = Panel.car_at(network, event.pos, camera)
                    if car:
                        panel.select_car(car)
                    else:
                        panel.deselect()

            # Zoom, arrow-pan, MMB drag — viewport only
            if not (hasattr(event, 'pos') and event.pos[0] >= SIM_WIDTH):
                camera.handle_event(event)

        # ── Cursor: reflect hover / drag state ──────────────────────
        if _is_dragging or camera._mmb_down:
            _new_cursor = pygame.SYSTEM_CURSOR_SIZEALL
        else:
            _mx, _my = pygame.mouse.get_pos()
            if _mx < SIM_WIDTH and (
                    Panel.inter_at(grid, (_mx, _my), camera)
                    or Panel.spawner_at(spawners, (_mx, _my), camera)):
                _new_cursor = pygame.SYSTEM_CURSOR_HAND
            else:
                _new_cursor = pygame.SYSTEM_CURSOR_ARROW
        if _new_cursor != _cursor:
            pygame.mouse.set_cursor(_new_cursor)
            _cursor = _new_cursor

        if not paused:
            for _ in range(max(1, round(speed))):
                network.update(1.0 / FPS)

        # ── Draw ────────────────────────────────────────────────────
        draw_network(screen, network, camera, SIM_WIDTH, HEIGHT, show_debug)
        draw_spawners(screen, spawners, camera, panel.selected_spawner)
        draw_car_selection(screen, panel.selected_car, camera)

        # Box outlines (highlight selected) + scheme override badge
        for col in grid:
            for inter in col:
                b  = inter.box_half
                sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
                size   = max(4, int(camera.scale(b * 2)))
                border_col = (120, 180, 220) if inter is panel.selected_inter else (55, 55, 55)
                pygame.draw.rect(screen, border_col, (sx, sy, size, size), 1)
                # Amber badge when this intersection uses a different scheme
                # from the global default set in GlobalControls.
                if inter.phase_manager.scheme != panel.globals.scheme:
                    badge = 8
                    pygame.draw.rect(screen, (220, 160, 50),
                                     (sx + size - badge - 1, sy + 1, badge, badge))

        panel.draw(screen, network, fps=clock.get_fps())
        pygame.display.flip()


if __name__ == '__main__':
    main()
