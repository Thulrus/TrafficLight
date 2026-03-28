"""stage3_sim.py — Stage 3: turns + conflict zones (left-turn yields to oncoming).

Run:
    .venv/bin/python3 stage3_sim.py

Controls: SPACE pause, +/- speed, arrows pan, scroll zoom, R reset, D debug
"""

import sys
import pygame

from network import Network
from intersection2 import Intersection2
from spawner import Spawner
from renderer import draw_network, draw_hud
from camera import Camera
from const import SIM_WIDTH, HEIGHT, PANEL_WIDTH, WINDOW_WIDTH

FPS = 50

_SIG_COLORS = {'GREEN': (80, 220, 80), 'YELLOW': (220, 210, 50), 'RED': (220, 60, 60)}


def build_world(network: Network, straight: float, left: float):
    cx, cy = float(SIM_WIDTH // 2), float(HEIGHT // 2)
    inter = Intersection2('main', cx, cy, arm_length=330.0, box_half=40.0,
                          green_time=20.0, yellow_time=3.0, clearance_time=1.5)
    inter.register_in(network)

    for sp_id, approach, templates in inter.iter_spawner_templates(straight, left):
        sp = Spawner(sp_id, approach, spawns_per_second=0.9)
        sp.route_templates = templates
        network.spawners.append(sp)

    return inter


def draw_signal_hud(screen, inter, panel_x, y0, font):
    pm = inter.phase_manager
    lines = [
        ('─── Intersection ───', (180, 180, 180)),
        (pm.phase_label,         (180, 180, 180)),
        (f'  {pm.time_remaining:.1f} s',  (140, 140, 140)),
        ('',                     (0, 0, 0)),
        (f'NS: {inter.ns_signal.state}', _SIG_COLORS[inter.ns_signal.state]),
        (f'EW: {inter.ew_signal.state}', _SIG_COLORS[inter.ew_signal.state]),
    ]
    for i, (text, color) in enumerate(lines):
        screen.blit(font.render(text, True, color), (panel_x + 10, y0 + i * 22))


def main():
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH, HEIGHT))
    pygame.display.set_caption('Traffic Sim v2 — Stage 3: Turns + Conflict Zones')
    clock = pygame.time.Clock()
    font  = pygame.font.SysFont('Ubuntu Sans', 17)

    camera = Camera(SIM_WIDTH, HEIGHT)
    camera.center_on(SIM_WIDTH // 2, HEIGHT // 2)

    straight_frac, left_frac = 0.60, 0.20
    network = Network()
    inter   = build_world(network, straight_frac, left_frac)

    paused     = False
    speed      = 1.0
    show_debug = False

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
            camera.handle_event(event, SIM_WIDTH // 2, HEIGHT // 2)

        if not paused:
            steps = max(1, round(speed))
            for _ in range(steps):
                network.update(1.0 / FPS)

        draw_network(screen, network, camera, SIM_WIDTH, HEIGHT, show_debug)

        # Box outline
        b = inter.box_half
        sx, sy = camera.world_to_screen(inter.cx - b, inter.cy - b)
        size = max(4, int(camera.scale(b * 2)))
        pygame.draw.rect(screen, (55, 55, 55), (sx, sy, size, size), 1)

        pygame.draw.rect(screen, (35, 35, 35), (SIM_WIDTH, 0, PANEL_WIDTH, HEIGHT))
        draw_hud(screen, network, speed, paused, SIM_WIDTH, font)
        draw_signal_hud(screen, inter, SIM_WIDTH, 420, font)

        right_frac = round(1.0 - straight_frac - left_frac, 2)
        frac_text = font.render(
            f'S {straight_frac:.0%}  L {left_frac:.0%}  R {right_frac:.0%}',
            True, (140, 140, 200))
        screen.blit(frac_text, (SIM_WIDTH + 10, HEIGHT - 30))

        pygame.display.flip()


if __name__ == '__main__':
    main()
