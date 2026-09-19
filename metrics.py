"""metrics.py — Time-series recording that turns the simulation into an instrument.

The simulation always contained interesting dynamics; what it lacked was any
way to *see* them.  A single instantaneous number ("avg wait: 7.1 s") cannot
show a queue building, a green wave forming, or a network tipping over.  A
series can.

Four recorders, each answering a different question:

``TimeSeries``          What is happening over time?  Rolling buffers of
                        throughput, delay and occupancy.

``FundamentalDiagram``  What regime is the network in?  Flow against density —
                        the central plot of traffic science.  A network driven
                        up and back down traces a *hysteresis loop*: it does
                        not recover along the path it broke down on, because
                        jams persist after the demand that caused them is gone.

``SpaceTimeRecorder``   How do disturbances travel?  Vehicle speed along one
                        corridor, sampled over time.  Stop-and-go waves appear
                        as stripes moving *backwards* against the traffic;
                        green waves appear as forward diagonals.

``IntersectionStats``   Which junction is the problem?  Per-intersection queue
                        and delay, which the simulation never tracked at all.

All recorders are sampled on a fixed interval rather than every tick: the
dynamics of interest live on scales of seconds to minutes, and sampling at
50 Hz would only buy noise and memory.
"""

from __future__ import annotations

import math
from collections import deque


class RollingSeries:
    """A fixed-capacity (time, value) buffer with cheap summary statistics."""

    def __init__(self, capacity: int = 600):
        self.capacity = capacity
        self.points: deque[tuple[float, float]] = deque(maxlen=capacity)

    def add(self, t: float, v: float) -> None:
        self.points.append((t, v))

    def clear(self) -> None:
        self.points.clear()

    @property
    def latest(self) -> float:
        return self.points[-1][1] if self.points else 0.0

    @property
    def values(self) -> list[float]:
        return [v for _, v in self.points]

    @property
    def times(self) -> list[float]:
        return [t for t, _ in self.points]

    def range(self) -> tuple[float, float]:
        """(min, max) over the buffer; (0, 1) when empty or flat."""
        if not self.points:
            return (0.0, 1.0)
        vals = self.values
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            return (lo, lo + 1.0)
        return (lo, hi)

    def mean(self) -> float:
        if not self.points:
            return 0.0
        return sum(self.values) / len(self.points)

    def __len__(self) -> int:
        return len(self.points)


class TimeSeries:
    """Rolling record of whole-network behaviour.

    Two sampling decisions matter here, and getting either wrong makes the
    chart useless:

    *Not* a run-average.  A run-average smears the moment a network tips over
    across the entire history and hides it; what is wanted is the rate *now*.

    But not a raw per-sample count either.  Roughly one car exits per second,
    so counting exits in each one-second bucket yields a square wave between
    0 and 120 cars/min that says nothing about the trend.  Instead every
    metric is a **trailing-window** rate: measured over the last
    ``rate_window`` seconds, sampled every ``sample_interval``.  That keeps
    the responsiveness of an instantaneous measure without the noise.
    """

    def __init__(self, sample_interval: float = 1.0, window_s: float = 300.0,
                 rate_window: float = 20.0):
        self.sample_interval = sample_interval
        self.rate_window = rate_window
        capacity = max(60, int(window_s / sample_interval))

        self.throughput = RollingSeries(capacity)   # cars/min leaving
        self.mean_delay = RollingSeries(capacity)   # s, completed trips
        self.occupancy  = RollingSeries(capacity)   # cars in network
        self.stopped_frac = RollingSeries(capacity) # 0-1, fraction halted
        self.demand     = RollingSeries(capacity)   # cars/min offered
        self.queued     = RollingSeries(capacity)   # cars waiting to enter

        self._acc = 0.0
        # (time, cumulative_exited, cumulative_wait) history, long enough to
        # look back one rate window.
        self._log: deque[tuple[float, int, float]] = deque(
            maxlen=max(4, int(rate_window / sample_interval) + 2))

    def reset(self) -> None:
        for s in (self.throughput, self.mean_delay, self.occupancy,
                  self.stopped_frac, self.demand, self.queued):
            s.clear()
        self._acc = 0.0
        self._log.clear()

    def update(self, dt: float, network) -> bool:
        """Accumulate time; sample when the interval elapses.

        Returns True on a sample tick, so callers can piggyback their own
        sampling without keeping a second timer.
        """
        self._acc += dt
        if self._acc < self.sample_interval:
            return False
        self._acc = 0.0
        t = network.sim_time

        self._log.append((t, network.total_exited, network.total_wait_time))
        t0, exit0, wait0 = self._log[0]
        span = t - t0
        d_exit = network.total_exited - exit0
        d_wait = network.total_wait_time - wait0

        live = len(network.cars)
        stopped = sum(1 for c in network.cars if c.motion == 'STOPPED')

        # Trailing-window rates. Before a full window has elapsed the series
        # simply reports over whatever span exists, which is honest and
        # settles within the first few samples.
        self.throughput.add(t, (d_exit / span * 60.0) if span > 0 else 0.0)
        # Mean delay of the cars that finished inside the window, which
        # tracks current conditions rather than the whole run.
        self.mean_delay.add(t, (d_wait / d_exit) if d_exit else
                            (self.mean_delay.latest if len(self.mean_delay)
                             else 0.0))
        self.occupancy.add(t, float(live))
        self.stopped_frac.add(t, (stopped / live) if live else 0.0)
        self.demand.add(t, network.offered_rate * 60.0)
        self.queued.add(t, float(network.pending_demand))
        return True


class FundamentalDiagram:
    """Flow against density — the phase portrait of a traffic network.

    Density  = vehicles per 1000 px of road.
    Flow     = vehicles per minute completing trips.

    Points are retained as a trail so the *path* is visible, not just the
    current state.  Driving demand up and then back down traces a loop rather
    than retracing one curve: congestion, once established, clears more slowly
    than it formed.  That gap is the hysteresis, and it is the single clearest
    demonstration that this is a complex system and not a lookup table.
    """

    def __init__(self, capacity: int = 400, sample_interval: float = 2.0,
                 rate_window: float = 30.0):
        self.points: deque[tuple[float, float, float]] = deque(maxlen=capacity)
        self.sample_interval = sample_interval
        self._log: deque[tuple[float, int]] = deque(
            maxlen=max(4, int(rate_window / sample_interval) + 2))
        self._acc = 0.0
        self._total_road_px = 0.0

    def bind(self, network) -> None:
        """Cache total road length; call once per network build."""
        self._total_road_px = sum(s.length_px
                                  for s in network.segments.values()) or 1.0

    def reset(self) -> None:
        self.points.clear()
        self._acc = 0.0
        self._log.clear()

    def update(self, dt: float, network) -> None:
        self._acc += dt
        if self._acc < self.sample_interval:
            return
        self._acc = 0.0

        if self._total_road_px <= 1.0:
            self.bind(network)

        t = network.sim_time
        self._log.append((t, network.total_exited))
        t0, exit0 = self._log[0]
        span = t - t0

        density = len(network.cars) / self._total_road_px * 1000.0
        flow = ((network.total_exited - exit0) / span * 60.0) if span > 0 else 0.0
        self.points.append((density, flow, t))

    def ranges(self) -> tuple[float, float]:
        """(max_density, max_flow) for axis scaling, with sane minimums."""
        if not self.points:
            return (1.0, 1.0)
        return (max(1.0, max(p[0] for p in self.points) * 1.1),
                max(1.0, max(p[1] for p in self.points) * 1.1))


class SpaceTimeRecorder:
    """Speed along one corridor, sampled over time.

    Produces the classic space-time (Edie) diagram.  Each column is one
    instant; each row is a position along the corridor; colour is mean speed.
    Backward-propagating stop-and-go waves — jams that travel upstream at
    roughly 15-20 km/h regardless of how fast the cars move — show up as
    diagonal stripes leaning against the direction of travel.
    """

    def __init__(self, n_bins: int = 60, capacity: int = 300,
                 sample_interval: float = 1.0):
        self.n_bins = n_bins
        self.columns: deque[list[float]] = deque(maxlen=capacity)
        self.sample_interval = sample_interval
        self._acc = 0.0
        self.segments: list = []          # ordered corridor segments
        self._offsets: list[float] = []   # cumulative start distance of each
        self.total_len: float = 0.0
        self.label: str = ''

    def bind(self, segments: list, label: str = '') -> None:
        """Define the corridor as an ordered list of LaneSegments."""
        self.segments = list(segments)
        self._offsets = []
        acc = 0.0
        for s in self.segments:
            self._offsets.append(acc)
            acc += s.length_px
        self.total_len = acc or 1.0
        self.label = label
        self.columns.clear()

    def reset(self) -> None:
        self.columns.clear()
        self._acc = 0.0

    def update(self, dt: float, network) -> None:
        if not self.segments:
            return
        self._acc += dt
        if self._acc < self.sample_interval:
            return
        self._acc = 0.0

        # -1 marks "no vehicle in this bin", which renders as background
        # rather than as a stopped car.  Those are different facts.
        sums = [0.0] * self.n_bins
        counts = [0] * self.n_bins
        index = {id(s): i for i, s in enumerate(self.segments)}

        for car in network.cars:
            if car.route.finished:
                continue
            i = index.get(id(car.route.current))
            if i is None:
                continue
            pos = self._offsets[i] + car.dist_along
            b = int(pos / self.total_len * self.n_bins)
            b = max(0, min(self.n_bins - 1, b))
            sums[b] += car.speed
            counts[b] += 1

        self.columns.append([
            (sums[i] / counts[i]) if counts[i] else -1.0
            for i in range(self.n_bins)
        ])


class IntersectionStats:
    """Per-intersection queue and delay, which the simulation never tracked.

    "The network is congested" is not actionable.  "Intersection i1_0 is
    holding a 14-car queue on its east approach" is.
    """

    def __init__(self, inter, history: int = 120):
        self.inter = inter
        self.queue_ns = 0
        self.queue_ew = 0
        self.stopped_total = 0
        self.throughput = 0          # cars that cleared since last sample
        self.queue_series = RollingSeries(history)
        self._passed = 0

    def sample(self, t: float, network) -> None:
        ns = self.inter.ns_signal
        ew = self.inter.ew_signal
        q_ns = q_ew = 0
        for car in network.cars:
            if car.route.finished or car.motion != 'STOPPED':
                continue
            sg = car.route.current.signal_group
            if sg is ns:
                q_ns += 1
            elif sg is ew:
                q_ew += 1
        self.queue_ns = q_ns
        self.queue_ew = q_ew
        self.stopped_total = q_ns + q_ew
        self.queue_series.add(t, float(q_ns + q_ew))

    @property
    def worst_queue(self) -> int:
        return max(self.queue_ns, self.queue_ew)


class Recorder:
    """Bundles every recorder and drives them from one update call."""

    def __init__(self, network=None):
        self.series = TimeSeries()
        self.fd = FundamentalDiagram()
        self.space_time = SpaceTimeRecorder()
        self.inter_stats: dict[str, IntersectionStats] = {}
        self._inter_acc = 0.0
        if network is not None:
            self.bind(network)

    def bind(self, network, corridor: list | None = None,
             corridor_label: str = '') -> None:
        self.fd.bind(network)
        self.inter_stats = {
            iid: IntersectionStats(inter)
            for iid, inter in network.intersections.items()
        }
        if corridor:
            self.space_time.bind(corridor, corridor_label)

    def reset(self) -> None:
        self.series.reset()
        self.fd.reset()
        self.space_time.reset()
        for st in self.inter_stats.values():
            st.queue_series.clear()

    def update(self, dt: float, network) -> None:
        self.series.update(dt, network)
        self.fd.update(dt, network)
        self.space_time.update(dt, network)

        self._inter_acc += dt
        if self._inter_acc >= 1.0:
            self._inter_acc = 0.0
            for st in self.inter_stats.values():
                st.sample(network.sim_time, network)

    def summary(self, network) -> dict:
        """Flat dict of end-of-run statistics, for run history and CSV export."""
        return {
            'sim_time':      round(network.sim_time, 1),
            'exited':        network.total_exited,
            'spawned':       network.total_spawned,
            'dropped':       network.total_dropped,
            'throughput_pm': round(network.served_rate * 60.0, 2),
            'offered_pm':    round(network.offered_rate * 60.0, 2),
            'avg_delay':     round(network.average_wait_time, 2),
            'avg_trip':      round(network.average_trip_time, 2),
            'avg_stop':      round(network.average_stop_time, 2),
            'avg_light_wait': round(network.avg_light_wait, 2),
            'max_light_wait': round(network.light_wait_range[1], 2),
            'live':          len(network.cars),
        }
