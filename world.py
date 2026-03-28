import pygame
from const import DARK_GRAY, GRAY, WIDTH, HEIGHT, SIM_WIDTH, ROAD_WIDTH, LIGHT_RADIUS, INTERSECTION_SIZE, LINE_COLOR


INTERSECTION_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 20,
                               HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 20,
                               INTERSECTION_SIZE, INTERSECTION_SIZE)
ARRIVED_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 40,
                          HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 40,
                          INTERSECTION_SIZE - 40, INTERSECTION_SIZE - 40)
WORLD_BOX = pygame.Rect(0, 0, WIDTH, HEIGHT)

def draw_roads(screen, center_x=None, center_y=None):
    """Draw the roads and intersection."""
    # Fill only the simulation viewport so the control panel area is untouched.
    pygame.draw.rect(screen, DARK_GRAY, (0, 0, SIM_WIDTH, HEIGHT))
    if center_x is None:
        center_x = WIDTH // 2
    if center_y is None:
        center_y = HEIGHT // 2
    pygame.draw.rect(screen, GRAY,
                     (center_x - ROAD_WIDTH // 2, 0, ROAD_WIDTH, HEIGHT))
    pygame.draw.rect(screen, GRAY,
                     (0, center_y - ROAD_WIDTH // 2, WIDTH, ROAD_WIDTH))
    line_width = 3
    # Draw lines on the road
    pygame.draw.rect(screen, LINE_COLOR,
                     (center_x - line_width // 2, 0, line_width, HEIGHT))
    pygame.draw.rect(screen, LINE_COLOR,
                     (0, center_y - line_width // 2, WIDTH, line_width))

    pygame.draw.rect(screen, LINE_COLOR,
                     (center_x - ROAD_WIDTH // 2, center_y - ROAD_WIDTH // 2,
                      ROAD_WIDTH, ROAD_WIDTH))
    pygame.draw.rect(
        screen, GRAY,
        (center_x - ROAD_WIDTH // 2 + line_width, center_y - ROAD_WIDTH // 2 +
         line_width, ROAD_WIDTH - line_width * 2, ROAD_WIDTH - line_width * 2))


def draw_traffic_lights(screen, traffic_lights, center_x=None, center_y=None, camera=None):
    """Draw the traffic lights at their respective positions."""
    offset = 80
    if center_x is None:
        center_x = WIDTH // 2
    if center_y is None:
        center_y = HEIGHT // 2

    # Build light positions in world space, then optionally transform.
    light_positions = {
        "N_straight": (center_x - 70, center_y - offset),
        "N_left":     (center_x - 30, center_y - offset),
        "S_straight": (center_x + 70, center_y + offset),
        "S_left":     (center_x + 30, center_y + offset),
        "E_straight": (center_x + offset, center_y - 70),
        "E_left":     (center_x + offset, center_y - 30),
        "W_straight": (center_x - offset, center_y + 70),
        "W_left":     (center_x - offset, center_y + 30),
    }

    radius = max(1, int(camera.scale(LIGHT_RADIUS))) if camera else LIGHT_RADIUS

    for key, (wx, wy) in light_positions.items():
        if camera:
            sx, sy = camera.world_to_screen(wx, wy)
        else:
            sx, sy = wx, wy
        pygame.draw.circle(screen, traffic_lights[key], (sx, sy), radius)
