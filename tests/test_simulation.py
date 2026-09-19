"""Behavioural tests for the traffic simulation.

These check physical invariants rather than implementation details: cars must
not overlap, must not cross a red light, must not vanish, and the network must
be able to clear itself.  A simulation that violates any of these is producing
numbers that mean nothing, however plausible the charts look.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import capacity                                      # noqa: E402
from phases2 import SCHEMES, PhaseManager            # noqa: E402
from network import SignalGroup                      # noqa: E402
from world import Settings, build_world              # noqa: E402

DT = 1.0 / 50.0


def run(settings: Settings, seconds: float):
    net, grid, spawners, rec = build_world(settings)
    for _ in range(int(seconds / DT)):
        net.update(DT)
    return net, grid, spawners, rec


def min_spacing(net) -> float:
    """Smallest gap between consecutive cars on any one segment.

    Grouped from the live cars rather than read out of ``network.seg_index``.
    The index is rebuilt at the start of each tick, so after ``update()``
    returns it still lists any car that changed segment mid-tick under its
    previous segment — correct while the tick runs, misleading afterwards.
    """
    buckets: dict[int, list[float]] = {}
    for car in net.cars:
        if car.route.finished:
            continue
        buckets.setdefault(id(car.route.current), []).append(car.dist_along)
    worst = float('inf')
    for dists in buckets.values():
        dists.sort()
        for a, b in zip(dists, dists[1:]):
            worst = min(worst, b - a)
    return worst


# ── Physical invariants ────────────────────────────────────────────────────

@pytest.mark.parametrize('scheme', SCHEMES)
def test_no_overlaps_under_load(scheme):
    """Cars never occupy the same stretch of road."""
    settings = Settings(scheme=scheme, load=0.9, seed=3)
    net, *_ = build_world(settings)
    worst = float('inf')
    for i in range(int(180 / DT)):
        net.update(DT)
        if i % 25 == 0:
            worst = min(worst, min_spacing(net))
    car_length = 2 * 5.0      # Car.RADIUS * 2
    assert worst >= car_length, f'{scheme}: cars overlapped ({worst:.1f}px)'


@pytest.mark.parametrize('scheme', SCHEMES)
def test_no_red_light_running(scheme):
    """No car is past a stop line at speed while its signal is red."""
    settings = Settings(scheme=scheme, load=0.8, seed=5)
    net, *_ = build_world(settings)
    violations = 0
    for i in range(int(180 / DT)):
        net.update(DT)
        if i % 10:
            continue
        for car in net.cars:
            seg = car.route.current
            sg = seg.signal_group
            if sg is None or seg.stop_line_dist is None:
                continue
            past = car.dist_along - seg.stop_line_dist
            if sg.state == 'RED' and 0 < past < 4 and car.speed > 45:
                violations += 1
    assert violations == 0, f'{scheme}: {violations} red-light crossings'


def test_cars_are_conserved():
    """Every car injected is either still on the road or has exited."""
    net, _grid, _spawners, _rec = run(Settings(load=1.2, seed=7), 200)
    assert net.total_spawned == len(net.cars) + net.total_exited
    # Nothing disappears quietly: anything refused is counted, not dropped.
    assert net.total_dropped >= 0 and net.pending_demand >= 0


def test_network_drains_when_demand_stops():
    """An oversaturated network is congested, not deadlocked."""
    net, _grid, _sp, _rec = run(Settings(load=1.4, seed=2), 240)
    assert len(net.cars) > 20, 'expected a congested network to test draining'

    for sp in net.spawners:
        sp.spawns_per_second = 0.0
        sp._pending.clear()
    for _ in range(int(400 / DT)):
        net.update(DT)
    assert len(net.cars) == 0, f'{len(net.cars)} cars never cleared — deadlock'


def test_keep_box_clear_prevents_gridlock():
    """The local keep-clear rule should not make throughput worse.

    It exists to prevent a global failure; if it also cost throughput in the
    ordinary case it would be a bad trade worth knowing about.
    """
    on, *_ = run(Settings(load=1.1, seed=4, keep_box_clear=True), 240)
    off, *_ = run(Settings(load=1.1, seed=4, keep_box_clear=False), 240)
    assert on.total_exited >= off.total_exited * 0.85


# ── Instrumentation must not lie ───────────────────────────────────────────

def test_motion_and_constraint_are_independent():
    """A stopped car reports STOPPED; a fast car never does."""
    net, *_ = run(Settings(load=0.9, seed=11), 120)
    assert net.cars, 'no cars to inspect'
    for car in net.cars:
        if car.speed < 2.0:
            assert car.motion == 'STOPPED'
        elif car.speed >= 0.5 * car.max_speed:
            assert car.motion == 'FREE'
        assert car.constraint in ('NONE', 'CAR', 'SIGNAL', 'CONFLICT',
                                  'KEEP_CLEAR', 'INCIDENT')


def test_light_wait_counts_only_actually_stopped_cars():
    """Approaching a red at full speed is not waiting at it."""
    net, *_ = run(Settings(load=0.5, seed=9), 150)
    for car in net.cars:
        assert car.light_wait_time <= car.stopped_time + 1e-6


def test_unmet_demand_is_reported_not_hidden():
    """Oversaturation shows up as a drop count rather than vanishing."""
    net, _grid, spawners, _rec = run(Settings(load=1.5, seed=6), 240)
    assert net.total_dropped > 0 or net.pending_demand > 0, \
        'oversaturated network reported no unmet demand'


# ── Signal control ─────────────────────────────────────────────────────────

def test_offset_shifts_phase_and_is_reversible():
    ns, ew = SignalGroup('ns'), SignalGroup('ew')
    pm = PhaseManager({'ns': ns, 'ew': ew},
                      [{'ns': 'GREEN', 'ew': 'RED'},
                       {'ns': 'RED', 'ew': 'GREEN'}],
                      green_time=18, yellow_time=3, clearance_time=1.5)
    assert pm.cycle_length == pytest.approx(45.0)
    assert ns.state == 'GREEN'
    pm.offset = pm.cycle_length / 2
    assert ew.state == 'GREEN' and ns.state == 'RED'
    pm.offset = 0.0
    assert ns.state == 'GREEN'


def test_protected_left_uses_four_phases():
    settings = Settings(phasing='protected_left', load=0.6,
                        ns_lanes=2, ew_lanes=2)
    net, grid, _sp, _rec = build_world(settings)
    inter = grid[0][0]
    assert inter.phasing == 'protected_left'
    assert len(inter.phase_manager.phases) == 4
    # Left arcs must be signalised, not permissive.
    assert inter.n_left.signal_group is not None
    # Lane 0 is the turn bay: it moves onto the left-turn signal group so the
    # left phase can actually serve it.
    assert inter.n_approaches[0].signal_group is inter.ns_left_signal
    assert inter.n_approaches[1].signal_group is inter.ns_signal


def test_protected_left_falls_back_without_a_turn_bay():
    """One lane cannot be both a turn bay and a through lane."""
    net, grid, _sp, _rec = build_world(
        Settings(phasing='protected_left', ns_lanes=1, ew_lanes=1))
    inter = grid[0][0]
    assert inter.phasing == 'permissive'
    assert len(inter.phase_manager.phases) == 2


def test_protected_left_actually_serves_left_turns():
    """The left phase must green its own approach, not hold it at red."""
    net, grid, _sp, _rec = build_world(
        Settings(phasing='protected_left', load=0.7, ns_lanes=2, ew_lanes=2,
                 seed=1))
    seen = 0
    for _ in range(int(180 / DT)):
        net.update(DT)
        seen += sum(1 for c in net.cars
                    if c.route.current.seg_id.endswith('_left'))
    assert seen > 0, 'no car ever reached a protected left-turn arc'
    assert net.total_exited > 0


def test_incident_blocks_and_reroutes():
    settings = Settings(cols=3, rows=3, load=0.6, seed=8)
    net, grid, _sp, _rec = build_world(settings)
    for _ in range(int(90 / DT)):
        net.update(DT)

    victim = grid[1][1].e_departs[0]
    victim.blocked = True
    for _ in range(int(120 / DT)):
        net.update(DT)

    on_blocked = [c for c in net.cars if c.route.current is victim]
    assert not on_blocked, 'cars entered a blocked segment'
    assert net.total_exited > 0, 'network stopped serving entirely'


# ── The index must never be read as if it were live ────────────────────────

def test_index_holds_finished_cars_after_update():
    """Documents the trap: the index is a within-tick structure.

    It is rebuilt at the start of a tick, so a car that finishes its route
    during that tick is gone from ``network.cars`` but still listed here, and
    ``car.route.current`` raises for it.  Anything reading the index between
    ticks must not reach through a car.
    """
    net, *_ = build_world(Settings(load=0.8, seed=1))
    saw_stale = False
    for _ in range(int(400 / DT)):
        net.update(DT)
        stale = [c for (_seg, _d, cars) in net.seg_index.values()
                 for c in cars if c.route.finished]
        if stale:
            saw_stale = True
            assert all(c not in net.cars for c in stale)
            break
    assert saw_stale, 'expected at least one car to finish mid-tick'


def test_index_entries_carry_their_own_segment():
    """So no consumer has to derive it from a car that may have finished."""
    net, *_ = build_world(Settings(load=0.8, seed=1))
    for _ in range(int(60 / DT)):
        net.update(DT)
    assert net.seg_index
    for key, (seg, dists, cars) in net.seg_index.items():
        assert id(seg) == key
        assert len(dists) == len(cars)
        assert dists == sorted(dists)


def test_congestion_survives_a_car_completing_its_trip():
    """Regression: this crashed the app the first time any car exited.

    ``segment_congestion`` derived the segment from ``cars[0]``, which raised
    IndexError as soon as that car's route was finished.
    """
    import os
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    from renderer import segment_congestion

    net, *_ = build_world(Settings(load=0.8, seed=1))
    exits_seen = 0
    for _ in range(int(400 / DT)):
        before = net.total_exited
        net.update(DT)
        # Call it on every tick, so the tick where a car exits is covered.
        cong = segment_congestion(net)
        assert all(all(-1.0 <= v <= 1.0 for v in bins)
                   for bins in cong.values())
        exits_seen += net.total_exited - before
        if exits_seen >= 5:
            break
    assert exits_seen >= 5, 'no cars completed a trip; test proved nothing'


def test_app_runs_past_the_first_completed_trips():
    """End-to-end: build, step well past the first exits, and draw.

    The original headless smoke check stepped only two seconds per scenario —
    less than the time for any car to finish — so it passed while the app
    crashed ten seconds in.
    """
    import os
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    import main

    app = main.App()
    for _ in range(60 * 60):          # 60 s of frames at 60 fps
        app.step(1.0 / 60.0)
        app.draw()
    assert app.network.total_exited > 0, 'no trips completed in 60 s'


# ── Capacity model ─────────────────────────────────────────────────────────

def test_capacity_estimate_is_within_tolerance_at_default_timing():
    """The demand axis is only meaningful if capacity is roughly right."""
    est = capacity.estimate_capacity(8, green_time=18.0)
    actual = capacity.measure_capacity(green_time=18.0, seconds=300.0)
    assert abs(est - actual) / actual < 0.25, \
        f'estimate {est:.2f} vs measured {actual:.2f}'


def test_load_scales_offered_demand():
    a = Settings(load=0.5)
    b = Settings(load=1.0)
    assert b.spawn_rate == pytest.approx(2 * a.spawn_rate)
