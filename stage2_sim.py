"""stage2_sim.py — Stage 2: single signalised intersection, straight traffic.

Run:
    .venv/bin/python3 stage2_sim.py

Controls
--------
SPACE       pause / resume
+ / =       increase sim speed
-           decrease sim speed
Arrow keys  pan camera
Scroll      zoom
R           reset camera
D           debug overlay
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

_STATE_COLORS = {
    'GREEN':  ( 80, 220,  80),
    'YELLOW': (220, 210,  50),
    'RED':    (220,  60,  60),
}


# ── World builder ──────────────────────────────────────────────────────────────

def build_world(network: Network) -> tuple[Intersection2, list[Spawner]]:
    cx = float(SIM_WIDTH // 2)
    cy = float(HEIGHT // 2)

    inter = Intersection2(
        'main', cx, cy,
        arm_length=350.0, box_half=40.0,
        green_time=20.0, yellow_time=3.0, clearance_time=1.5,
    )
    inter.register_in(network)

    spawners: list[Spawner] = []
    for sp_id, entry, depart in inter.spawner_config:
        sp = Spawner(sp_id, entry, spawns_per_second=0.8)
        sp.departure = depart
        network.spawners.append(sp)
        spawners.append(sp)

    return inter, spawners


# ── HUD helpers ────────────────────────────────────────────────────────────────

def _draw_signal_row(screen, font, x, y, label, state):
    color = _STATE_COLORS.get(state, (160, 160, 160))
    surf  = font.render(f'{label}: {state}', True, color)
    screen.blit(surf, (x, y))


def draw_intersection_hud(screen: pygame.Surface, inter: Intersection2,
                          panel_x: int, y0: int, font: pygame.font.Font) -> None:
    pm = inter.phase_manager
    lines_plain = [
        '─── Intersection ───',
        pm.phase_label,
        f'  {pm.time_remaining:.1f} s remaining',
        '',
    ]
    for i, text in enumerate(lines_plain):
        surf = font.render(text, True, (180, 180, 180))
        screen.blit(surf, (panel_x + 10, y0 + i * 22))
    y = y0 + len(lines_plain) * 22
    _draw_signal_row(screen, font, panel_x + 10, y,      'NS', inter.ns_signal.state)
    _draw_signal_row(screen, font, panel_x + 10, y + 22, 'EW', inter.ew_signal.state)


def draw_intersection_box(screen: pygame.Surface, inter: Intersection2,
                          camera) -> None:
    """Draw a faint bounding box around the crossing zone."""
    b  = inter.box_half
    cx, cy = inter.cx, inter.cy
    sx, sy = camera.world_to_screen(cx - b, cy - b)
    size   = max(4, int(camera.scale(b * 2)))
    pygame.draw.rect(screen, (55, 55, 55), (sx, sy, size, size), 1)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((WINDOW_WIDTH, HEIGHT))
    pygame.display.set_caption('Traffic Sim v2 — Stage 2: Signalised Intersection')
    clock  = pygame.time.Clock()
    font   = pygame.font.SysFont('Ubuntu Sans', 17)

    camera = Camera(SIM_WIDTH, HEIGHT)
    camera.center_on(SIM_WIDTH // 2, HEIGHT // 2)

    network = Network()
    inter, spawners = build_world(network)

    paused     = False
    speed      = 1.0
    show_debug = False
    step_dt    = 1.0 / FPS   # fixed simulation time per step

    while True:
        clock.tick(FPS)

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

        if not paused:
            steps = max(1, round(speed))
            for _ in range(steps):
                network.update(step_dt)   # ticks intersections + spawners + cars

        # ── Draw ──
        draw_network(screen, network, camera, SIM_WIDTH, HEIGHT, show_debug)
        draw_intersection_box(screen, inter, camera)
        pygame.draw.rect(screen, (35, 35, 35), (SIM_WIDTH, 0, PANEL_WIDTH, HEIGHT))
        draw_hud(screen, network, speed, paused, SIM_WIDTH, font)
        draw_intersection_hud(screen, inter, SIM_WIDTH, 430, font)

        pygame.display.flip()


if __name__ == '__main__':
    main()
