"""capacity.py — Estimate how much traffic a network can actually carry.

Why this exists
---------------
Offered demand was previously set as a raw "cars per second per spawner"
number.  That is impossible to reason about: the useful question is not
"how many cars per second?" but "what fraction of what this network can
handle?".  Those are different questions, and only the second one lets a
user find the interesting regime — the knee where free flow tips into
congestion.

Model
-----
For a signalised network the binding constraint is the *entry approach*: a
lane can only discharge vehicles while its signal is green.

    saturation_flow  — vehicles/second a standing queue discharges through a
                       stop line during green, per lane.  Derived from the
                       car-following steady state: at speed v, consecutive
                       cars settle at a spacing of

                           2·RADIUS + MIN_GAP + v·time_gap

                       so flow = v / spacing.  The relevant v is the speed a
                       queue actually discharges at while still accelerating
                       away from the stop line, not free-flow cruise speed.

    effective green  — green_time minus STARTUP_LOST.  The first seconds of
                       every green are spent with the queue accelerating from
                       rest, discharging below saturation flow.

    green_fraction   — effective green / cycle, where
                       cycle = n_phases × (green + yellow + clearance)

    capacity         = Σ over entry lanes of  saturation_flow × green_fraction

The two empirical constants below were calibrated against
``measure_capacity`` (see tests/test_capacity.py), which drives a grid far
past saturation and measures what actually comes out the far side.

Accuracy and its limits
-----------------------
Against measurement (3 seeds, 2x2 grid) the estimate lands within ~5% at
green times of 18 s and 30 s.  At 12 s it reads ~25% low, because once a
network is driven deep into saturation the binding constraint stops being the
entry signal and becomes the interior network — measured throughput there is
nearly flat (~1.95 cars/s) regardless of green time, while this model keeps
tracking the entry green fraction.

That divergence does not matter for what this is used for.  The slider needs
to be accurate around the *knee* — the demand at which free flow tips into
congestion — and the knee is exactly where entry capacity governs.  Deep in
the oversaturated regime the user is no longer reading the number, they are
watching the queues.
"""

from __future__ import annotations

from car2 import Car

# Seconds at the head of each green lost to the queue accelerating from rest.
STARTUP_LOST: float = 2.5

# Queues discharge while still accelerating, not at free-flow cruise speed.
DISCHARGE_SPEED_FRACTION: float = 0.75


def saturation_flow(mean_time_gap: float | None = None,
                    discharge_speed: float | None = None) -> float:
    """Vehicles per second one lane discharges through a green stop line."""
    # Per-car randomisation means the fleet mean, not the class default, is
    # what governs aggregate flow.
    if mean_time_gap is None:
        mean_time_gap = Car.TIME_GAP * 1.075     # mean of uniform(0.65, 1.50)
    if discharge_speed is None:
        discharge_speed = Car.MAX_SPEED * DISCHARGE_SPEED_FRACTION

    spacing = 2 * Car.RADIUS + Car.MIN_GAP + discharge_speed * mean_time_gap
    return discharge_speed / spacing


def green_fraction(green_time: float, yellow_time: float,
                   clearance: float, n_phases: int = 2) -> float:
    """Share of each signal cycle that one phase discharges at saturation."""
    cycle = n_phases * (green_time + yellow_time + clearance)
    if cycle <= 0.0:
        return 0.0
    effective_green = max(0.0, green_time - STARTUP_LOST)
    return effective_green / cycle


# Capacity lost per unit of permissive left-turn share.  A left-turner
# waiting for a gap does not merely delay itself: it blocks the lane behind
# it, so the cost is larger than its share of traffic.  Calibrated against a
# demand sweep — see `permissive_left_factor`.
LEFT_TURN_BLOCKING: float = 1.6


def permissive_left_factor(left_share: float, protected: bool = False) -> float:
    """Capacity multiplier for unprotected left turns sharing a lane.

    Unprotected left-turners must wait for a gap in oncoming traffic, and
    while they wait nothing behind them moves either.  Ignoring this put the
    estimate ~33% high: the measured knee sat at a load of 0.75 rather than
    near 1.0, which is exactly the kind of quiet miscalibration that makes a
    "fraction of capacity" axis meaningless.

    Protected phasing removes the conflict, so no penalty applies — its cost
    shows up instead as a longer cycle, via ``n_phases``.
    """
    if protected:
        return 1.0
    return 1.0 - min(0.5, LEFT_TURN_BLOCKING * max(0.0, left_share))


def estimate_capacity(n_spawners: int,
                      green_time: float = 18.0,
                      yellow_time: float = 3.0,
                      clearance: float = 1.5,
                      n_phases: int = 2,
                      left_share: float = 0.16,
                      protected_left: bool = False) -> float:
    """Total cars/second the network can accept across all entry points."""
    gf = green_fraction(green_time, yellow_time, clearance, n_phases)
    lf = permissive_left_factor(left_share, protected_left)
    return n_spawners * saturation_flow() * gf * lf


def per_spawner_rate(load: float, n_spawners: int, **kw) -> float:
    """Convert a 0–1.5 load fraction into cars/second for ONE spawner.

    ``load`` is the fraction of estimated network capacity to offer.  Values
    above 1.0 are allowed and useful: that is how a user deliberately pushes
    the network past its knee and watches it break down.
    """
    if n_spawners <= 0:
        return 0.0
    return load * estimate_capacity(n_spawners, **kw) / n_spawners


def measure_capacity(cols: int = 2, rows: int = 2, spacing: float = 380.0,
                     green_time: float = 18.0, seconds: float = 400.0,
                     seed: int = 1) -> float:
    """Empirically measure served throughput under heavily oversaturated demand.

    Used to validate ``estimate_capacity``.  Slow (runs a full simulation), so
    it is a calibration/test tool, not something the UI calls.
    """
    import random
    from network import Network
    from grid_builder import GridBuilder

    random.seed(seed)
    net = Network()
    builder = GridBuilder(cols=cols, rows=rows, spacing=spacing, box_half=35.0,
                          green_time=green_time, yellow_time=3.0, clearance=1.5,
                          scheme='fixed', min_green=5.0, max_green=30.0,
                          gap_time=3.0)
    builder.build(net, origin_x=spacing / 2, origin_y=spacing / 2,
                  spawn_rate=5.0, wave_speed=80.0)   # far past capacity

    dt = 1.0 / 50.0
    warmup = int(120.0 / dt)
    for _ in range(warmup):
        net.update(dt)

    exited_at_warmup = net.total_exited
    t0 = net.sim_time
    for _ in range(int(seconds / dt)):
        net.update(dt)
    return (net.total_exited - exited_at_warmup) / (net.sim_time - t0)
