import pygame

CAR_WIDTH = 20
CAR_HEIGHT = 40

class Car:
    """Class representing a car in the simulation."""

    def __init__(self, direction, lane, center_x, center_y, world_rect,
                 intersection_box, arrived_box):
        self.direction = direction  # 'N', 'S', 'E', 'W'
        self.lane = lane  # 'left' or 'straight'
        self.state = "approaching"  # 'approaching', 'waiting', 'exiting'
        self.speed = 4  # pixels per frame
        self.has_stopped = False
        self.reached_intersection = False
        self.turning = True if lane == 'left' else False
        self.turn_progress = 0  # from 0 to N
        self.angle = 0
        self.time_waiting = 10
        self.center_x = center_x
        self.center_y = center_y
        self.world_rect = world_rect
        self.intersection_box = intersection_box
        self.arrived_box = arrived_box
        self.rect = self.calculate_initial_position()

    def calculate_initial_position(self):
        """Calculate the initial position of the car based on its direction and lane."""
        center_x = self.center_x
        center_y = self.center_y
        if self.direction == 'N':
            x = center_x - 70 if self.lane == 'straight' else center_x - 30
            y = self.world_rect.top - CAR_HEIGHT   # just above territory top
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'S':
            x = center_x + 70 if self.lane == 'straight' else center_x + 30
            y = self.world_rect.bottom             # just below territory bottom
            return pygame.Rect(x, y, CAR_WIDTH, CAR_HEIGHT)
        elif self.direction == 'E':
            x = self.world_rect.right              # just right of territory
            y = center_y - 70 if self.lane == 'straight' else center_y - 30
            return pygame.Rect(x, y, CAR_HEIGHT, CAR_WIDTH)
        elif self.direction == 'W':
            x = self.world_rect.left - CAR_HEIGHT  # just left of territory
            y = center_y + 70 if self.lane == 'straight' else center_y + 30
            return pygame.Rect(x, y, CAR_HEIGHT, CAR_WIDTH)

    def update_position(self, green_light, car_in_front):
        """Update the car's position based on its state and the traffic light."""
        buffer = 10  # Min pixel gap to maintain behind the car in front

        # Check if the car has exited the world
        if not self.rect.colliderect(self.world_rect) and self.reached_intersection:
            return True

        # Check if the car has entered the core intersection box — once here
        # the car is committed and must clear regardless of light colour.
        if self.rect.colliderect(self.arrived_box):
            self.reached_intersection = True
            self.state = 'exiting'

        # --- Decide whether to stop ---

        should_stop = False

        # Red light: only hold at the stop line if not yet committed to the cross.
        if (not self.reached_intersection
                and self.rect.colliderect(self.intersection_box)
                and not green_light):
            should_stop = True

        # Following distance: enforced in every state so exiting cars also
        # yield when congestion backs up behind the intersection.
        if car_in_front:
            if self.direction == 'N' and self.rect.bottom + buffer >= car_in_front.rect.top:
                should_stop = True
            elif self.direction == 'S' and self.rect.top - buffer <= car_in_front.rect.bottom:
                should_stop = True
            elif self.direction == 'E' and self.rect.left - buffer <= car_in_front.rect.right:
                should_stop = True
            elif self.direction == 'W' and self.rect.right + buffer >= car_in_front.rect.left:
                should_stop = True

        # --- State transitions ---
        if self.state == 'approaching' and should_stop:
            self.state = 'waiting'
        elif self.state == 'waiting' and not should_stop and green_light:
            # Only resume when the path is both green AND clear ahead.
            self.state = 'approaching'

        # --- Movement — gated by should_stop so exiting cars also pause ---
        if not should_stop and self.state in ('approaching', 'exiting'):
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
