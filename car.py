import pygame

CAR_WIDTH = 20
CAR_HEIGHT = 40

class Car:
    """Class representing a car in the simulation."""

    def __init__(self, direction, lane, world_box, intersection_box, arrived_box):
        self.direction = direction  # 'N', 'S', 'E', 'W'
        self.lane = lane  # 'left' or 'straight'
        self.state = "approaching"  # 'approaching', 'waiting', 'moving', 'exiting'
        self.speed = 4  # pixels per frame
        self.has_stopped = False
        self.reached_intersection = False
        self.turning = True if lane == 'left' else False
        self.turn_progress = 0  # from 0 to N
        self.angle = 0
        self.time_waiting = 0
        self.world_box = world_box
        self.intersection_box = intersection_box
        self.arrived_box = arrived_box
        self.rect = self.calculate_initial_position()

    def calculate_initial_position(self):
        """Calculate the initial position of the car based on its direction and lane."""
        center_x = self.world_box.width // 2
        center_y = self.world_box.height // 2
        if self.direction == 'N':
            x = center_x - 70 if self.lane == 'straight' else center_x - 30
            y = -CAR_HEIGHT
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'S':
            x = center_x + 70 if self.lane == 'straight' else center_x + 30
            y = self.world_box.height
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'E':
            x = self.world_box.width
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
        if not self.rect.colliderect(
                self.world_box) and self.reached_intersection:
            return True  # Remove the car

        # Check if the car has reached the intersection
        if self.rect.colliderect(self.arrived_box):
            self.reached_intersection = True
            self.state = 'exiting'

        # Stop if the car is in the intersection and the light is red
        if self.rect.colliderect(self.intersection_box):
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
