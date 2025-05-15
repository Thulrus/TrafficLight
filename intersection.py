import pygame
import sys
import random
import math

# Constants
WIDTH, HEIGHT = 800, 800
ROAD_WIDTH = 200
LANE_WIDTH = ROAD_WIDTH // 2
LIGHT_RADIUS = 8
CAR_WIDTH = 20
CAR_HEIGHT = 40
SPAWN_INTERVAL = 60  # Roughly every 2 seconds at 30 FPS
ALL_RED_DURATION = 40  # frames of all red; adjust as needed

INTERSECTION_SIZE = 230
INTERSECTION_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 20,
                               HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 20,
                               INTERSECTION_SIZE, INTERSECTION_SIZE)
ARRIVED_BOX = pygame.Rect(WIDTH // 2 - (INTERSECTION_SIZE // 2) + 40,
                          HEIGHT // 2 - (INTERSECTION_SIZE // 2) + 40,
                          INTERSECTION_SIZE - 40, INTERSECTION_SIZE - 40)
WORLD_BOX = pygame.Rect(0, 0, WIDTH, HEIGHT)

LIGHT_CYCLE_DURATION = 300  # 10 seconds per phase at 30 FPS
LEFT_TURN_DURATION = 90  # 3 seconds for left turns

# Colors
BLACK = (0, 0, 0)
GRAY = (50, 50, 50)
GREEN = (0, 255, 0)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
WHITE = (255, 255, 255)
BLUE = (100, 100, 255)
DARK_GREEN = (0, 100, 0)
DARK_GRAY = (30, 30, 30)

PRINT_LABELS = False

light_timer = 0
phase = 0  # 0 = NS straight, 1 = NS left, 2 = EW straight, 3 = EW left
average_wait_time = 0
total_cars = 0
total_wait_time = 0

# Init
pygame.init()
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Intersection Simulation")
clock = pygame.time.Clock()
label_font = pygame.freetype.SysFont('FreeMono', 15)
stats_font = pygame.freetype.SysFont('Ubuntu Sans', 30)

# Traffic Light State
traffic_lights = {
    "N_straight": RED,
    "N_left": RED,
    "S_straight": RED,
    "S_left": RED,
    "E_straight": RED,
    "E_left": RED,
    "W_straight": RED,
    "W_left": RED,
}

spawn_settings = {
    "N_straight": {
        "interval": 60,
        "chance": 0.5
    },
    "N_left": {
        "interval": 120,
        "chance": 0.3
    },
    "S_straight": {
        "interval": 45,
        "chance": 0.6
    },
    "S_left": {
        "interval": 90,
        "chance": 0.25
    },
    "E_straight": {
        "interval": 50,
        "chance": 0.5
    },
    "E_left": {
        "interval": 80,
        "chance": 0.3
    },
    "W_straight": {
        "interval": 40,
        "chance": 0.7
    },
    "W_left": {
        "interval": 100,
        "chance": 0.2
    },
}


class Car:
    """Class representing a car in the simulation."""

    def __init__(self, direction, lane):
        self.direction = direction  # 'N', 'S', 'E', 'W'
        self.lane = lane  # 'left' or 'straight'
        self.rect = self.calculate_initial_position()
        self.state = "approaching"  # 'approaching', 'waiting', 'moving', 'exiting'
        self.speed = 4  # pixels per frame
        self.has_stopped = False
        self.reached_intersection = False
        self.turning = True if lane == 'left' else False
        self.turn_progress = 0  # from 0 to N
        self.angle = 0
        self.time_waiting = 0

    def calculate_initial_position(self):
        """Calculate the initial position of the car based on its direction and lane."""
        center_x = WIDTH // 2
        center_y = HEIGHT // 2
        if self.direction == 'N':
            x = center_x - 70 if self.lane == 'straight' else center_x - 30
            y = -CAR_HEIGHT
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'S':
            x = center_x + 70 if self.lane == 'straight' else center_x + 30
            y = HEIGHT
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'E':
            x = WIDTH
            y = center_y - 70 if self.lane == 'straight' else center_y - 30
            return pygame.Rect(x, y, CAR_HEIGHT, CAR_WIDTH)
        elif self.direction == 'W':
            x = -CAR_HEIGHT
            y = center_y + 70 if self.lane == 'straight' else center_y + 30
            return pygame.Rect(x, y, CAR_HEIGHT, CAR_WIDTH)

    def update_position(self, green_light, car_in_front):
        """Update the car's position based on its state and the traffic light."""
        buffer = 10  # Min spacing
        should_stop = False

        # Check if the car has exited the world
        if not self.rect.colliderect(WORLD_BOX) and self.reached_intersection:
            return True  # Remove the car

        # Check if the car has reached the intersection
        if self.rect.colliderect(ARRIVED_BOX):
            self.reached_intersection = True
            self.state = 'exiting'

        # Stop if the car is in the intersection and the light is red
        if self.rect.colliderect(INTERSECTION_BOX):
            if not green_light:
                should_stop = True

        # Check distance to car in front
        if car_in_front:
            if self.direction == 'N' and self.rect.bottom + buffer >= car_in_front.rect.top:
                should_stop = True
            elif self.direction == 'S' and self.rect.top - buffer <= car_in_front.rect.bottom:
                should_stop = True
            elif self.direction == 'E' and self.rect.left - buffer <= car_in_front.rect.right:
                should_stop = True
            elif self.direction == 'W' and self.rect.right + buffer >= car_in_front.rect.left:
                should_stop = True

        # If approaching or moving, and it hasn't stopped yet
        # stop it.
        if self.state in ['approaching', 'moving']:
            if should_stop:
                self.state = 'waiting'
        elif self.state == 'waiting':
            if green_light:
                self.state = 'moving'

        if self.state in ['approaching', 'moving', 'exiting']:
            if self.turning and self.reached_intersection:
                self.move_along_turn()
            else:
                self.move()

        if self.state == 'waiting':
            self.time_waiting += 1

        return False

    def move(self):
        """Move the car in the direction it is facing."""
        if self.direction == 'N':
            self.rect.y += self.speed
        elif self.direction == 'S':
            self.rect.y -= self.speed
        elif self.direction == 'E':
            self.rect.x -= self.speed
        elif self.direction == 'W':
            self.rect.x += self.speed

    def move_along_turn(self):
        total_steps = 70  # the length of the turning arc
        self.turn_progress += 1

        # Example for N → W left turn using simple arc math
        if self.direction == 'N' and self.turning:
            self.angle = 45
            self.rect.x += self.speed
            self.rect.y += self.speed
            if self.turn_progress >= total_steps / 2:
                self.angle = 0
                self.rect = pygame.Rect(self.rect.x, self.rect.y, CAR_HEIGHT,
                                        CAR_WIDTH)
                self.direction = 'W'
                self.turning = False
        if self.direction == 'E' and self.turning:
            self.angle = 45
            self.rect.x -= self.speed
            self.rect.y += self.speed
            if self.turn_progress >= total_steps / 2:
                self.angle = 0
                self.rect = pygame.Rect(self.rect.x, self.rect.y, CAR_WIDTH,
                                        CAR_HEIGHT)
                self.direction = 'N'
                self.turning = False
        if self.direction == 'S' and self.turning:
            self.angle = 45
            self.rect.x -= self.speed
            self.rect.y -= self.speed
            if self.turn_progress >= total_steps / 2:
                self.angle = 0
                self.rect = pygame.Rect(self.rect.x, self.rect.y, CAR_HEIGHT,
                                        CAR_WIDTH)
                self.direction = 'E'
                self.turning = False
        if self.direction == 'W' and self.turning:
            self.angle = 45
            self.rect.x += self.speed
            self.rect.y -= self.speed
            if self.turn_progress >= total_steps / 2:
                self.angle = 0
                self.rect = pygame.Rect(self.rect.x, self.rect.y, CAR_WIDTH,
                                        CAR_HEIGHT)
                self.direction = 'S'
                self.turning = False


car_queues = {
    "N_straight": [],
    "N_left": [],
    "S_straight": [],
    "S_left": [],
    "E_straight": [],
    "E_left": [],
    "W_straight": [],
    "W_left": [],
}

spawn_counters = {key: 0 for key in car_queues}


def draw_rectangle(color, rect, rotation=0):
    """Draw a rectangle, centered at x, y."""
    points = []

    # The distance from the center of the rectangle to
    # one of the corners is the same for each corner.
    radius = math.sqrt((rect.height / 2)**2 + (rect.width / 2)**2)

    # Get the angle to one of the corners with respect
    # to the x-axis.
    angle = math.atan2(rect.height / 2, rect.width / 2)

    # Transform that angle to reach each corner of the rectangle.
    angles = [angle, -angle + math.pi, angle + math.pi, -angle]

    # Convert rotation from degrees to radians.
    rot_radians = (math.pi / 180) * rotation

    # Calculate the coordinates of each point.
    for angle in angles:
        y_offset = -1 * radius * math.sin(angle + rot_radians)
        x_offset = radius * math.cos(angle + rot_radians)
        points.append((rect.x + x_offset, rect.y + y_offset))

    pygame.draw.polygon(screen, color, points)


def draw_label(text, pos):
    """Draw labels on the screen."""
    if PRINT_LABELS:
        label_font.render_to(screen, pos, text, WHITE)


def draw_roads():
    """Draw the roads and intersection."""
    screen.fill(DARK_GRAY)
    center_x = WIDTH // 2
    center_y = HEIGHT // 2
    pygame.draw.rect(screen, GRAY,
                     (center_x - ROAD_WIDTH // 2, 0, ROAD_WIDTH, HEIGHT))
    pygame.draw.rect(screen, GRAY,
                     (0, center_y - ROAD_WIDTH // 2, WIDTH, ROAD_WIDTH))
    line_width = 3
    # Draw white lines on the road
    pygame.draw.rect(screen, WHITE,
                     (center_x - line_width // 2, 0, line_width, HEIGHT))
    pygame.draw.rect(screen, WHITE,
                     (0, center_y - line_width // 2, WIDTH, line_width))

    pygame.draw.rect(screen, WHITE,
                     (center_x - ROAD_WIDTH // 2, center_y - ROAD_WIDTH // 2,
                      ROAD_WIDTH, ROAD_WIDTH))
    pygame.draw.rect(
        screen, GRAY,
        (center_x - ROAD_WIDTH // 2 + line_width, center_y - ROAD_WIDTH // 2 +
         line_width, ROAD_WIDTH - line_width * 2, ROAD_WIDTH - line_width * 2))


def draw_traffic_lights():
    """Draw the traffic lights at their respective positions."""
    offset = 80
    center_x = WIDTH // 2
    center_y = HEIGHT // 2
    pygame.draw.circle(screen, traffic_lights["N_straight"],
                       (center_x - 70, center_y - offset), LIGHT_RADIUS)
    draw_label("N_S", (center_x - 70, center_y - offset))
    pygame.draw.circle(screen, traffic_lights["N_left"],
                       (center_x - 30, center_y - offset), LIGHT_RADIUS)
    draw_label("N_L", (center_x - 30, center_y - offset))
    pygame.draw.circle(screen, traffic_lights["S_straight"],
                       (center_x + 70, center_y + offset), LIGHT_RADIUS)
    draw_label("S_S", (center_x + 70, center_y + offset))
    pygame.draw.circle(screen, traffic_lights["S_left"],
                       (center_x + 30, center_y + offset), LIGHT_RADIUS)
    draw_label("S_L", (center_x + 30, center_y + offset))
    pygame.draw.circle(screen, traffic_lights["E_straight"],
                       (center_x + offset, center_y - 70), LIGHT_RADIUS)
    draw_label("E_S", (center_x + offset, center_y - 70))
    pygame.draw.circle(screen, traffic_lights["E_left"],
                       (center_x + offset, center_y - 30), LIGHT_RADIUS)
    draw_label("E_L", (center_x + offset, center_y - 30))
    pygame.draw.circle(screen, traffic_lights["W_straight"],
                       (center_x - offset, center_y + 70), LIGHT_RADIUS)
    draw_label("W_S", (center_x - offset, center_y + 70))
    pygame.draw.circle(screen, traffic_lights["W_left"],
                       (center_x - offset, center_y + 30), LIGHT_RADIUS)
    draw_label("W_L", (center_x - offset, center_y + 30))


def draw_cars():
    """Draw the cars in their respective queues."""
    for queue in car_queues.values():
        for car in queue:
            draw_rectangle(BLUE, car.rect, car.angle)
            draw_label(f"{car.direction}_{car.lane}", (car.rect.x, car.rect.y))
            draw_label(f"{car.rect.x}, {car.rect.y}",
                       (car.rect.x, car.rect.y + 15))


def spawn_cars():
    """Spawn cars into the queues based on individual spawn settings and randomness."""
    for key, queue in car_queues.items():
        spawn_counters[key] += 1
        interval = spawn_settings[key]["interval"]
        chance = spawn_settings[key]["chance"]

        if spawn_counters[key] >= interval:
            # Introduce jitter: small randomized offset around the spawn interval
            jitter = random.randint(-5, 5)
            spawn_counters[key] = jitter if jitter > 0 else 0

            if random.random() < chance:
                direction, lane = key.split("_")
                car_queues[key].append(Car(direction, lane))


def update_queues():
    """Update the position of cars in the queues and remove those that have exited."""
    global total_wait_time, total_cars, average_wait_time

    for key, queue in car_queues.items():
        light_color = traffic_lights[key]
        green_light = (light_color == GREEN)

        to_remove = []
        for i in range(len(queue)):
            car = queue[i]
            car_in_front = queue[i - 1] if i > 0 else None
            if car.update_position(green_light, car_in_front):
                to_remove.append(car)

        for car in to_remove:
            total_wait_time += car.time_waiting
            total_cars += 1
            average_wait_time = total_wait_time / total_cars if total_cars > 0 else 0
            queue.remove(car)


def update_lights():
    """Update the traffic light states based on the current phase and timer."""
    global light_timer, phase
    light_timer += 1

    # Determine duration for current phase
    if phase % 2 == 0:
        duration = LIGHT_CYCLE_DURATION if (phase //
                                            2) % 2 == 0 else LEFT_TURN_DURATION
    else:
        duration = ALL_RED_DURATION

    # Transition to next phase if time exceeded
    if light_timer >= duration:
        phase = (phase + 1) % 8
        light_timer = 0

    # Reset all to RED
    for key in traffic_lights:
        traffic_lights[key] = RED

    # Set lights based on current phase
    if phase == 0:  # NS straight
        traffic_lights["N_straight"] = GREEN
        traffic_lights["S_straight"] = GREEN
    elif phase == 2:  # NS left
        traffic_lights["N_left"] = GREEN
        traffic_lights["S_left"] = GREEN
    elif phase == 4:  # EW straight
        traffic_lights["E_straight"] = GREEN
        traffic_lights["W_straight"] = GREEN
    elif phase == 6:  # EW left
        traffic_lights["E_left"] = GREEN
        traffic_lights["W_left"] = GREEN
    # phases 1, 3, 5, 7 are all-red — do nothing


def main_loop():
    """Main loop for the simulation."""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

        update_lights()
        spawn_cars()
        update_queues()
        draw_roads()
        draw_cars()
        draw_traffic_lights()

        stats_font.render_to(screen, (20, 20),
                          f"Average wait: {average_wait_time:.2f}", WHITE)
        stats_font.render_to(screen, (20, 60),
                          f"Total cars: {total_cars}", WHITE)

        pygame.display.flip()
        clock.tick(50)


if __name__ == "__main__":
    main_loop()
