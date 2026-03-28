"""main.py — 2×2 grid of signalised intersections (Stage 4+5).

Controls:
  SPACE      pause/resume
  +/-        speed up / down
  A          cycle signal scheme (fixed → adaptive → actuated → fixed)
  Arrows     pan camera
  Scroll     zoom
  R          reset camera
  D          toggle debug overlay
"""

import sys
import pygame

from network import Network
from grid_builder import GridBuilder
from renderer import draw_network, draw_hud
from camera import Camera
from const import SIM_WIDTH, HEIGHT, PANEL_WIDTH, WINDOW_WIDTH

FPS = 50
_SIG    = {'GREEN': (80, 220, 80), 'YELLOW': (220, 210, 50), 'RED': (220, 60, 60)}
_SCHEMES = ['fixed', 'adaptive', 'actuated']


def _rebuild(scheme: str) -> tuple:
    """Construct a fresh Network + 2×2 grid with the chosen scheme."""
    net = Network()
    builder = GridBuilder(
        cols=2, rows=2,
        spacing=380.0, box_half=35.0,
        green_time=18.0, yellow_time=3.0, clearance=1.5,
        scheme=scheme, min_green=5.0, max_green=30.0, gap_time=3.0,
    )
    grid, spawners = builder.build(net,
                                   origin_x=210.0, origin_y=270.0,
                                   spawn_rate=0.65, wave_speed=80.0)
    return net, grid, spawners


def draw_grid_status(screen, grid, panel_x, y0, font):
    y = y0
    screen.blit(font.render('── Intersections ──────', True, (140, 140, 140)),
                (panel_x + 10, y))
    y += 24
    for r in range(len(grid[0])):
        for c in range(len(grid)):
            inter = grid[c][r]
            pm = inter.phase_manager
            ns, ew = inter.ns_signal.state, inter.ew_signal.state
            screen.blit(font.render(inter.inter_id,              True, (120, 120, 120)), (panel_x + 10, y))
            screen.blit(font.render(f'NS:{ns[:1]}',              True, _SIG[ns]),        (panel_x + 68, y))
            screen.blit(font.render(f'EW:{ew[:1]}',              True, _SIG[ew]),        (panel_x + 110, y))
            screen.blit(font.render(f'{pm.time_remaining:.0f}s', True, (100, 100, 100)), (panel_x + 155, y))
            y += 22


def main():
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH, HEIGHT))
    clock  = pygame.time.Clock()
    font   = pygame.font.SysFont('Ubuntu Sans', 17)

    scheme_idx = 0
    network, grid, spawners = _rebuild(_SCHEMES[scheme_idx])
    pygame.display.set_caption(f'Traffic Sim v2 — scheme: {_SCHEMES[scheme_idx]}')

    camera = Camera(SIM_WIDTH, HEIGHT)
    camera.center_on(SIM_WIDTH // 2, HEIGHT // 2)

    paused, speed, show_debug = False, 1.0, False

    while True:
        clock.tick(FPS)

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    paused = not paused
                elif event.key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
                    speed = min(8.0, speed * 1.5)
                elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    speed = max(0.25, speed / 1.5)
                elif event.key == pygame.K_d:
                    show_debug = not show_debug
                elif event.key == pygame.K_a:
                    scheme_idx = (scheme_idx + 1) % len(_SCHEMES)
                    network, grid, spawners = _rebuild(_SCHEMES[scheme_idx])
                    pygame.display.set_caption(
                        f'Traffic Sim v2 — scheme: {_SCHEMES[scheme_idx]}')
            camera.handle_event(event, SIM_WIDTH // 2, HEIGHT // 2)

        if not paused:
            for _ in range(max(1, round(speed))):
                network.update(1.0 / FPS)

        draw_network(screen, network, camera, SIM_WIDTH, HEIGHT, show_debug)

        # Box outlines
        for col in grid:
            for inter in col:
                b = inter.box_half
                sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
                size = max(4, int(camera.scale(b * 2)))
                pygame.draw.rect(screen, (55, 55, 55), (sx, sy, size, size), 1)

        pygame.draw.rect(screen, (35, 35, 35), (SIM_WIDTH, 0, PANEL_WIDTH, HEIGHT))
        # Show current scheme in panel header
        scheme_lbl = font.render(f'scheme: {_SCHEMES[scheme_idx]}  (A=cycle)',
                                 True, (180, 180, 80))
        screen.blit(scheme_lbl, (SIM_WIDTH + 10, 10))
        draw_hud(screen, network, speed, paused, SIM_WIDTH, font)
        draw_grid_status(screen, grid, SIM_WIDTH, 390, font)
        pygame.display.flip()


if __name__ == '__main__':
    main()
