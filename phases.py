class Phase:

    def __init__(self, name, active_lights, duration=5.0):
        """
        :param name: Unique identifier for the phase
        :param active_lights: List of (Direction, Movement) tuples that are green
        :param duration: Default duration for the phase in seconds
        """
        self.name = name
        self.active_lights = active_lights  # E.g., [('N', 'straight'), ('N', 'left')]
        self.duration = duration


class PhaseManager:

    def __init__(self, phases):
        self.phases = phases
        self.current_phase = None
        self.last_phase = None
        self.time_in_phase = 0.0
        self.scheme = 'adaptive'   # 'adaptive', 'fixed_time', or 'green_wave'
        self._fixed_index = -1     # cycles through self.phases in fixed mode
        self._cumulative_time = 0.0  # total elapsed time; used by green_wave
        self.phase_offset_s = 0.0    # set by World for green_wave offset per intersection

    def update(self, dt, traffic_queues):
        self.time_in_phase += dt
        self._cumulative_time += dt

        # Green wave overrides the phase every frame from a shared clock + offset.
        if self.scheme == 'green_wave':
            self.current_phase = self._choose_green_wave()
            self.time_in_phase = 0.0
            return self.current_phase

        if self.current_phase is None or self.time_in_phase >= self.current_phase.duration:
            self.current_phase = self.choose_next_phase(traffic_queues)
            self.time_in_phase = 0.0

        return self.current_phase

    def choose_next_phase(self, traffic_queues):
        if self.scheme == 'fixed_time':
            return self._choose_fixed()
        return self._choose_adaptive(traffic_queues)

    def _choose_fixed(self):
        """Cycle through phases in definition order."""
        self._fixed_index = (self._fixed_index + 1) % len(self.phases)
        return self.phases[self._fixed_index]

    def _choose_green_wave(self):
        """Select the active phase based on a global clock + per-intersection offset.

        All intersections in a row share the same phase cycle length; each column
        shifts by phase_offset_s so cars clearing one intersection hit green at the next.
        All-Red phases are included in the cycle to provide a realistic clearance gap.
        """
        if not self.phases:
            return None
        total = sum(p.duration for p in self.phases)
        if total <= 0:
            return self.phases[0]
        t = (self._cumulative_time + self.phase_offset_s) % total
        elapsed = 0.0
        for phase in self.phases:
            elapsed += phase.duration
            if t < elapsed:
                return phase
        return self.phases[-1]

    def _choose_adaptive(self, traffic_queues):
        # Basic logic: choose the phase with most cars waiting
        total_waits = []
        waiting_cars = []

        if self.current_phase is not self.phases[0]:
            self.last_phase = self.current_phase
            return self.phases[0]  # All Red phase

        for phase in self.phases:
            total_traffic = 0
            total_cars = 0
            for light in phase.active_lights:
                # Get the number of cars waiting for this light
                if light in traffic_queues:
                    for car in traffic_queues[light]:
                        # Tally the number of cars in the queue
                        if car.state in ['waiting']:
                            total_traffic += car.time_waiting
                            total_cars += 1
            waiting_cars.append(total_cars)
            total_waits.append(total_traffic)

        # Find the index of the traffic with the most cars
        waiting = max(total_waits)
        max_wait_idx = total_waits.index(waiting)

        if waiting == 0:
            # If no cars are waiting, return the All Red phase
            return self.phases[0]

        if self.phases[max_wait_idx] == self.last_phase:
            # If the current phase is already the one with the most traffic,
            # find the next phase with the most traffic
            total_waits[max_wait_idx] = 0  # Mark this phase as already chosen
            waiting = max(total_waits)
            max_wait_idx = total_waits.index(waiting)

        self.phases[max_wait_idx].duration = waiting_cars[
            max_wait_idx] * 0.5  # Adjust duration based on traffic

        self.last_phase = self.current_phase
        return self.phases[max_wait_idx]


phases = [
    Phase("All_Red", [], duration=1.0),
    Phase("North_Straight_Left", [('N_straight'), ('N_left')], duration=7.0),
    Phase("East_Straight_Left", [('E_straight'), ('E_left')], duration=7.0),
    Phase("South_Straight_Left", [('S_straight'), ('S_left')], duration=7.0),
    Phase("West_Straight_Left", [('W_straight'), ('W_left')], duration=7.0),
    Phase("North_South_Straight", [('N_straight'), ('S_straight')],
          duration=5.0),
    Phase("East_West_Straight", [('E_straight'), ('W_straight')],
          duration=5.0),
    Phase("North_South_Left", [('N_left'), ('S_left')], duration=4.0),
    Phase("East_West_Left", [('E_left'), ('W_left')], duration=4.0),
]
