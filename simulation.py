import pygame
import sys
import random
import math
from car import Car
from world import WIDTH, HEIGHT, draw_roads, draw_traffic_lights, WORLD_BOX, INTERSECTION_BOX, ARRIVED_BOX
from phases import PhaseManager, Phase, phases
from const import BLACK, WHITE, GRAY, GREEN, RED, CAR_COLOR

SPAWN_INTERVAL = 60  # Roughly every 2 seconds at 30 FPS
ALL_RED_DURATION = 40  # frames of all red; adjust as needed

LIGHT_CYCLE_DURATION = 300  # 10 seconds per phase at 30 FPS
LEFT_TURN_DURATION = 90  # 3 seconds for left turns

PRINT_LABELS = False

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

phase_manager = PhaseManager(phases)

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


def draw_cars():
    """Draw the cars in their respective queues."""
    for queue in car_queues.values():
        for car in queue:
            draw_rectangle(CAR_COLOR, car.rect, car.angle)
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
                car_queues[key].append(
                    Car(direction, lane, WORLD_BOX, INTERSECTION_BOX,
                        ARRIVED_BOX))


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


light_timer = 0
phase = 0  # 0 = NS straight, 1 = NS left, 2 = EW straight, 3 = EW left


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


def apply_phase(phase):
    # Reset all to RED
    for key in traffic_lights:
        traffic_lights[key] = RED

    for light in phase.active_lights:
        traffic_lights[light] = GREEN


def main_loop():
    """Main loop for the simulation."""
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

        # update_lights()
        apply_phase(phase_manager.update(1 / 30, car_queues))
        spawn_cars()
        update_queues()
        draw_roads(screen=screen)
        draw_cars()
        draw_traffic_lights(screen=screen, traffic_lights=traffic_lights)

        stats_font.render_to(screen, (20, 20),
                             f"Average wait: {average_wait_time:.2f}", WHITE)
        stats_font.render_to(screen, (20, 60), f"Total cars: {total_cars}",
                             WHITE)

        pygame.display.flip()
        clock.tick(50)


if __name__ == "__main__":
    main_loop()
