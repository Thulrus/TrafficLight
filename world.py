import pygame
from const import DARK_GRAY, GRAY, WIDTH, HEIGHT, ROAD_WIDTH, LIGHT_RADIUS, INTERSECTION_SIZE, LINE_COLOR


INTERSECTION_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 20,
                               HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 20,
                               INTERSECTION_SIZE, INTERSECTION_SIZE)
ARRIVED_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 40,
                          HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 40,
                          INTERSECTION_SIZE - 40, INTERSECTION_SIZE - 40)
WORLD_BOX = pygame.Rect(0, 0, WIDTH, HEIGHT)

def draw_roads(screen):
    """Draw the roads and intersection."""
    screen.fill(DARK_GRAY)
    center_x = WIDTH // 2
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


def draw_traffic_lights(screen, traffic_lights):
    """Draw the traffic lights at their respective positions."""
    offset = 80
    center_x = WIDTH // 2
    center_y = HEIGHT // 2
    pygame.draw.circle(screen, traffic_lights["N_straight"],
                       (center_x - 70, center_y - offset), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["N_left"],
                       (center_x - 30, center_y - offset), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["S_straight"],
                       (center_x + 70, center_y + offset), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["S_left"],
                       (center_x + 30, center_y + offset), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["E_straight"],
                       (center_x + offset, center_y - 70), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["E_left"],
                       (center_x + offset, center_y - 30), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["W_straight"],
                       (center_x - offset, center_y + 70), LIGHT_RADIUS)
    pygame.draw.circle(screen, traffic_lights["W_left"],
                       (center_x - offset, center_y + 30), LIGHT_RADIUS)
