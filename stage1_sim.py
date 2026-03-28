"""stage1_sim.py — Stage 1 demo: single road, IDM-lite car following.

Run with:
    .venv/bin/python3 stage1_sim.py

Controls
--------
SPACE       pause / resume
+ / =       increase sim speed
-           decrease sim speed
Arrow keys  pan camera
Scroll      zoom
R           reset camera
D           toggle debug overlay (conflict zones)
"""

import os
import sys

import pygame

from network import LaneSegment, Network
from car2 import Car, Route
from spawner import Spawner
from renderer import draw_network, draw_hud
from camera import Camera
from const import SIM_WIDTH, HEIGHT, PANEL_WIDTH, WINDOW_WIDTH

FPS = 50


# ── Road builder ───────────────────────────────────────────────────────────────

def build_demo_road(network: Network) -> list[Spawner]:
    """Three parallel horizontal lanes at different y positions.

    Each lane has its own Spawner with a different spawn rate so you can
    see one busy lane and two quieter ones side-by-side.
    """
    lanes = [
        ('lane_top',    HEIGHT // 2 - 60, 0.8),
        ('lane_mid',    HEIGHT // 2,       1.6),   # busiest
        ('lane_bot',    HEIGHT // 2 + 60, 0.5),
    ]

    spawners = []
    for seg_id, y, rate in lanes:
        seg = LaneSegment(seg_id,
                          waypoints=[(0.0, float(y)), (float(SIM_WIDTH), float(y))])
        seg.color_tag = 'EW'
        network.add_segment(seg)

        sp = Spawner(f'spawn_{seg_id}', seg, spawns_per_second=rate)
        network.spawners.append(sp)
        spawners.append(sp)

    return spawners


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH, HEIGHT))
    pygame.display.set_caption('Traffic Sim v2 — Stage 1')
    clock = pygame.time.Clock()
    font  = pygame.font.SysFont('Ubuntu Sans', 17)

    camera = Camera(SIM_WIDTH, HEIGHT)
    camera.center_on(SIM_WIDTH // 2, HEIGHT // 2)

    network  = Network()
    spawners = build_demo_road(network)

    paused        = False
    speed         = 1.0
    show_debug    = False

    while True:
        time_delta = clock.tick(FPS) / 1000.0

        # ── Events ──
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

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

        # ── Simulation ──
        if not paused:
            steps   = max(1, round(speed))
            base_dt = (1.0 / FPS) / steps
            for _ in range(steps):
                network.update(base_dt * speed)

        # ── Draw ──
        draw_network(screen, network, camera,
                     SIM_WIDTH, HEIGHT, show_debug)
        pygame.draw.rect(screen, (35, 35, 35), (SIM_WIDTH, 0, PANEL_WIDTH, HEIGHT))
        draw_hud(screen, network, speed, paused, SIM_WIDTH, font)

        # Lane labels
        for sp in spawners:
            seg = sp.entry
            wx, wy = seg.pos_at(10)
            sx, sy = camera.world_to_screen(wx, wy)
            label  = font.render(
                f'{sp.spawner_id}  {sp.effective_rate:.1f}/s', True, (160, 160, 160))
            screen.blit(label, (sx + 4, sy - 18))

        pygame.display.flip()


if __name__ == '__main__':
    main()
