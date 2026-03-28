import pygame
import sys
import math

import pygame_gui

from world_grid import World
from camera import Camera
from ui import SimUI, SCHEME_MAP
from const import WHITE, CAR_COLOR, HEIGHT, SIM_WIDTH, PANEL_WIDTH, WINDOW_WIDTH

PRINT_LABELS = False

# Init
pygame.init()
screen = pygame.display.set_mode((WINDOW_WIDTH, HEIGHT))
pygame.display.set_caption("Intersection Simulation")
clock = pygame.time.Clock()
label_font = pygame.freetype.SysFont('FreeMono', 15)
stats_font = pygame.freetype.SysFont('Ubuntu Sans', 30)

manager = pygame_gui.UIManager((WINDOW_WIDTH, HEIGHT))
world = World(1, 1, 300, 300, SIM_WIDTH // 2, HEIGHT // 2)
ui = SimUI(manager)
camera = Camera(SIM_WIDTH, HEIGHT)
camera.center_on(SIM_WIDTH // 2, HEIGHT // 2)


def draw_rectangle(color, rect, rotation=0, cam=None):
    """Draw a rotated rectangle visually centred on the rect's centre point."""
    if cam:
        cx, cy = cam.world_to_screen(rect.centerx, rect.centery)
        w = max(1, cam.scale(rect.width))
        h = max(1, cam.scale(rect.height))
    else:
        cx, cy, w, h = rect.centerx, rect.centery, rect.width, rect.height

    radius = math.sqrt((h / 2)**2 + (w / 2)**2)
    angle  = math.atan2(h / 2, w / 2)
    angles = [angle, -angle + math.pi, angle + math.pi, -angle]
    rot_radians = (math.pi / 180) * rotation
    points = []
    for a in angles:
        points.append((
            cx + radius * math.cos(a + rot_radians),
            cy - radius * math.sin(a + rot_radians),
        ))
    pygame.draw.polygon(screen, color, points)


def draw_label(text, pos):
    """Draw labels on the screen."""
    if PRINT_LABELS:
        label_font.render_to(screen, pos, text, WHITE)


def main_loop():
    """Main loop for the simulation."""
    global world
    _prev_params = (1, 1, 300)
    world_cx = SIM_WIDTH // 2
    world_cy = HEIGHT // 2

    while True:
        time_delta = clock.tick(50) / 1000.0

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

            # Camera consumes arrow keys, scroll wheel, and 'R'.
            if camera.handle_event(event, world_cx, world_cy):
                pass
            elif ui.should_reset(event):
                world = World(ui.grid_rows, ui.grid_cols,
                              ui.grid_spacing, ui.grid_spacing,
                              SIM_WIDTH // 2, HEIGHT // 2)
                camera.reset(world_cx, world_cy)
            else:
                ui.process_event(event)

            manager.process_events(event)

        # Rebuild grid if layout params changed, re-centre camera.
        cur_params = (ui.grid_rows, ui.grid_cols, ui.grid_spacing)
        if cur_params != _prev_params:
            world.rebuild(cur_params[0], cur_params[1],
                          cur_params[2], cur_params[2])
            _prev_params = cur_params
            camera.reset(world_cx, world_cy)

        # Tick the world — run multiple sub-steps for speed > 1x
        # so car movement AND light cycling both scale with the multiplier.
        spawn_mults = {d: ui.get_spawn_multiplier(d) for d in ('N', 'S', 'E', 'W')}
        if not ui.paused:
            steps = max(1, round(ui.speed))
            base_dt = (1 / 50) / steps
            for _ in range(steps):
                world.update(base_dt * ui.speed, spawn_mults,
                             SCHEME_MAP.get(ui.scheme, 'adaptive'))

        # Draw.
        world.draw(screen,
                   lambda car, cam: draw_rectangle(CAR_COLOR, car.rect, car.angle, cam),
                   camera)
        pygame.draw.rect(screen, (35, 35, 35), (SIM_WIDTH, 0, PANEL_WIDTH, HEIGHT))
        ui.update_stats(world)
        manager.update(time_delta)
        manager.draw_ui(screen)

        pygame.display.flip()


if __name__ == "__main__":
    main_loop()
