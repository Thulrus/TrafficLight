"""main.py — 2×N grid of signalised intersections with interactive UI.

Viewport controls:
  Left-click intersection box  → select intersection (detail panel)
  Left-click spawner dot       → select spawner (detail panel)
  Left-click empty space       → deselect
  Arrows / drag                → pan camera
  Scroll (viewport)            → zoom
  R                            → reset camera
  D                            → toggle debug overlay
  SPACE                        → pause / resume
  +/-                          → sim speed

Panel controls are mouse-driven (sliders, spinners, cycle buttons).
The Rebuild button (or any grid-dimension change) restarts the simulation.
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
    """Centre camera so the whole grid is visible."""
    cols = len(grid)
    rows = len(grid[0])
    cx = spacing / 2 + (cols - 1) * spacing / 2
    cy = spacing / 2 + (rows - 1) * spacing / 2
    camera.zoom = 1.0
    camera.center_on(cx, cy)


def main():
    pygame.init()
    screen = pygame.display.set_mode((WIN_WIDTH, HEIGHT))
    pygame.display.set_caption('Traffic Sim v2')
    clock  = pygame.time.Clock()

    init = dict(cols=2, rows=2, spacing=380.0, scheme='fixed',
                ns_lanes=1, ew_lanes=1,
                global_rate=1.0, speed=1.0, paused=False, debug=False)
    panel = Panel(panel_x=SIM_WIDTH, height=HEIGHT, init=init)
    panel.init_font()

    spawn_rate = 0.65
    network, grid, spawners = _build(
        init['cols'], init['rows'], init['spacing'], init['scheme'], spawn_rate,
        ns_lanes=init['ns_lanes'], ew_lanes=init['ew_lanes'])

    camera = Camera(SIM_WIDTH, HEIGHT)
    _fit_camera(camera, grid, init['spacing'])

    # Apply initial global_rate to all spawners
    for sp in spawners:
        sp.global_multiplier = init['global_rate']

    paused     = False
    speed      = 1.0
    show_debug = False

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
                            sp.global_multiplier = ch.value
                    elif ch.param == 'rebuild':
                        network, grid, spawners = _build(
                            panel.globals.cols, panel.globals.rows,
                            panel.globals.spacing, panel.globals.scheme,
                            spawn_rate,
                            ns_lanes=panel.globals.ns_lanes,
                            ew_lanes=panel.globals.ew_lanes)
                        for sp in spawners:
                            sp.global_multiplier = panel.globals._rate.value
                        panel.deselect()
                        _fit_camera(camera, grid, panel.globals.spacing)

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

            # ── Viewport click → selection ──────────────────────────
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mx, my = event.pos
                if mx < SIM_WIDTH:
                    inter = Panel.inter_at(grid, event.pos, camera)
                    sp    = Panel.spawner_at(spawners, event.pos, camera)
                    if inter:
                        panel.select_intersection(inter)
                    elif sp:
                        panel.select_spawner(sp)
                    else:
                        panel.deselect()

            # Right-click → select / deselect car
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                mx, my = event.pos
                if mx < SIM_WIDTH:
                    car = Panel.car_at(network, event.pos, camera)
                    if car:
                        panel.select_car(car)
                    else:
                        panel.deselect()

            # Pan / zoom only in viewport half
            if not (hasattr(event, 'pos') and event.pos[0] >= SIM_WIDTH):
                camera.handle_event(event, SIM_WIDTH // 2, HEIGHT // 2)

        if not paused:
            for _ in range(max(1, round(speed))):
                network.update(1.0 / FPS)

        # ── Draw ────────────────────────────────────────────────────
        draw_network(screen, network, camera, SIM_WIDTH, HEIGHT, show_debug)
        draw_spawners(screen, spawners, camera, panel.selected_spawner)
        draw_car_selection(screen, panel.selected_car, camera)

        # Box outlines (highlight selected)
        for col in grid:
            for inter in col:
                b  = inter.box_half
                sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
                size   = max(4, int(camera.scale(b * 2)))
                border_col = (120, 180, 220) if inter is panel.selected_inter else (55, 55, 55)
                pygame.draw.rect(screen, border_col, (sx, sy, size, size), 1)

        panel.draw(screen, network, fps=clock.get_fps())
        pygame.display.flip()


if __name__ == '__main__':
    main()
