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
        self.time_in_phase = 0.0

    def update(self, dt, traffic_queues):
        self.time_in_phase += dt

        if self.current_phase is None or self.time_in_phase >= self.current_phase.duration:
            self.current_phase = self.choose_next_phase(traffic_queues)
            self.time_in_phase = 0.0

    def choose_next_phase(self, traffic_queues):
        # Basic logic: choose the phase with most cars waiting
        best_phase = max(self.phases,
                         key=lambda phase: sum(
                             traffic_queues.get((d, m), 0)
                             for d, m in phase.active_lights))
        return best_phase
