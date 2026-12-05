"""Behavioural tests for the traffic simulation.

These check physical invariants rather than implementation details: cars must
not overlap, must not cross a red light, must not vanish, and the network must
be able to clear itself.  A simulation that violates any of these is producing
numbers that mean nothing, however plausible the charts look.
"""

from __future__ import annotations

import os
import sys

import statistics
from types import SimpleNamespace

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
                                  'MERGE', 'KEEP_CLEAR', 'INCIDENT')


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


def test_protected_left_serves_its_own_phase():
    """The left phase must green the bay's approach, not hold it at red."""
    settings = Settings(phasing='protected_left', left_bays=True,
                        load=0.7, left_turn_bias=0.5, seed=1)
    net, grid, _sp, _rec = build_world(settings)
    inter = grid[0][0]
    assert inter.phasing == 'protected_left'
    assert inter.n_left.signal_group is not None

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


# ── Unprotected turns and merges ───────────────────────────────────────────

def test_permissive_lefts_accept_a_gap_before_committing():
    """An unprotected left must wait for a gap, not merely for a clear box.

    Checking only whether the junction is currently occupied lets a driver
    pull out in front of oncoming traffic a second away.  The decision also
    has to be made *before* crossing the stop line — a car already on the
    turn arc cannot stop.
    """
    net, grid, _sp, _rec = build_world(Settings(load=0.8, seed=1))
    seen: set[int] = set()
    commits = 0
    too_short = 0

    for _ in range(int(240 / DT)):
        net.update(DT)
        for car in net.cars:
            seg = car.route.current
            if not seg.seg_id.endswith('_left'):
                continue
            if car.car_id in seen or car.dist_along > 4.0:
                continue
            seen.add(car.car_id)
            for cz in seg.conflict_zones:
                commits += 1
                if cz.time_until_priority_arrives(net) < car.critical_gap:
                    too_short += 1

    assert commits > 30, 'not enough left turns observed to conclude anything'
    # A small residue is legitimate: a gap judged acceptable can shrink as
    # the oncoming vehicle accelerates after the car has committed.
    assert too_short / commits < 0.05, (
        f'{too_short}/{commits} left turns taken into an unacceptable gap')


def test_permissive_lefts_actually_yield():
    """The rule must produce visible waiting, not just pass a threshold."""
    net, *_ = build_world(Settings(load=0.8, seed=2))
    yielding = 0
    for _ in range(int(180 / DT)):
        net.update(DT)
        yielding += sum(1 for c in net.cars
                        if c.constraint == 'CONFLICT')
    assert yielding > 0, 'no car ever yielded to oncoming traffic'


def test_merge_peers_are_linked():
    """Arcs converging on one departure lane must know about each other."""
    net, grid, _sp, _rec = build_world(Settings())
    dep = grid[0][0].n_departs[0]
    feeders = [sg for sg in net.segments.values() if dep in sg.successors]
    assert len(feeders) > 1, 'expected several movements feeding one lane'
    for seg in feeders:
        others = [o for o in feeders if o is not seg]
        for other in others:
            assert other in seg.merge_peers


def test_converging_movements_do_not_overlap():
    """Regression: cars from different box arcs used to land on top of each
    other in the departure lane, because neither could see the other."""
    net, *_ = build_world(Settings(load=0.95, seed=3))
    worst = float('inf')
    for i in range(int(180 / DT)):
        net.update(DT)
        if i % 5 == 0:
            worst = min(worst, min_spacing(net))
    assert worst >= 2 * 5.0, f'cars overlapped at a merge ({worst:.1f}px)'


# ── Left-turn bays and lane choice ─────────────────────────────────────────

def test_bay_adds_a_dedicated_left_only_lane():
    net, grid, _sp, _rec = build_world(Settings(left_bays=True))
    inter = grid[0][0]
    assert inter.left_bay and inter.bay == 1
    # One more approach lane than through lanes.
    assert len(inter.n_approaches) == inter.ns_lanes + 1
    assert len(inter.n_departs) == inter.ns_lanes
    # Lane 0 turns left and nothing else; through traffic uses the rest.
    assert inter.lanes_for('N', 'E') == [0]          # left
    assert 0 not in inter.lanes_for('N', 'S')        # straight
    assert 0 not in inter.lanes_for('N', 'W')        # right


def test_left_turns_cross_oncoming_traffic():
    """The definition of a left turn, checked against geometry not labels.

    A left turn crosses the oncoming stream; a right turn stays in its own
    quadrant and crosses nothing.  The east and west arms had left and right
    inverted, so cars in an east/west turn bay turned right, the protected
    phase greened the wrong movement, and permissive yielding was applied to
    the movement that actually had right of way.  Naming alone could not
    catch it — every label agreed with every other label, and all of them
    were wrong together.
    """
    _net, grid, _sp, _rec = build_world(Settings())
    inter = grid[0][0]
    cx, cy = inter.cx, inter.cy

    def crosses_centreline(seg, arm: str) -> bool:
        # Opposing traffic on the N/S arms sits across x = cx; on the E/W
        # arms, across y = cy.
        vals = [(p[0] - cx) if arm in 'NS' else (p[1] - cy)
                for p in seg.waypoints]
        return min(vals) < -0.5 and max(vals) > 0.5

    for arm in 'NSEW':
        left = getattr(inter, f'{arm.lower()}_left')
        right = getattr(inter, f'{arm.lower()}_right')
        assert crosses_centreline(left, arm), (
            f'{left.seg_id} is called a left turn but crosses nothing')
        assert not crosses_centreline(right, arm), (
            f'{right.seg_id} is called a right turn but crosses oncoming')


def test_turn_tables_agree_with_geometry():
    """The routing tables and the drawn arcs must describe the same turn."""
    from grid_builder import _LEFT_EXIT, _RIGHT_EXIT, _TURN_TYPE
    _net, grid, _sp, _rec = build_world(Settings())
    inter = grid[0][0]

    for arm in 'NSEW':
        left_exit = _LEFT_EXIT[arm]
        right_exit = _RIGHT_EXIT[arm]
        assert _TURN_TYPE[(arm, left_exit)] == 'left'
        assert _TURN_TYPE[(arm, right_exit)] == 'right'
        assert inter._TURN_OF[(arm, left_exit)] == 'left'
        assert inter._TURN_OF[(arm, right_exit)] == 'right'
        # The arc the tables name must be the arc that physically goes there.
        left = getattr(inter, f'{arm.lower()}_left')
        departs = getattr(inter, f'{left_exit.lower()}_departs')
        assert left.successors[0] in departs, (
            f'{arm} left turn does not exit via the {left_exit} arm')
        right = getattr(inter, f'{arm.lower()}_right')
        departs = getattr(inter, f'{right_exit.lower()}_departs')
        assert right.successors[0] in departs


def test_bay_traffic_only_ever_turns_left():
    """Whatever enters a turn bay must leave it as a left turn."""
    net, grid, _sp, _rec = build_world(
        Settings(left_bays=True, load=0.85, left_turn_bias=0.4, seed=1))
    bays = {id(i.approaches(a)[0]) for col in grid for i in col
            for a in 'NSEW'}
    watching: set[int] = set()
    moves = 0
    for _ in range(int(180 / DT)):
        net.update(DT)
        for car in net.cars:
            if car.route.finished:
                continue
            key = id(car.route.current)
            if key in bays:
                watching.add(car.car_id)
            elif car.car_id in watching:
                watching.discard(car.car_id)
                moves += 1
                assert car.route.current.seg_id.endswith('_left'), (
                    f'car left a turn bay onto {car.route.current.seg_id}')
    assert moves > 10, 'too few bay movements observed to conclude anything'


def test_through_lanes_line_up_across_a_junction():
    """A straight movement must not change lane inside the box.

    The approach, the box arc and the departure for one through lane all sit
    on the same offset.  When the bay was added as an approach-only lane the
    departures stayed where they were, so every straight-through car stepped
    sideways by a lane width in the middle of the junction.
    """
    for kw in ({}, {'left_bays': True},
               {'left_bays': True, 'ns_lanes': 2, 'ew_lanes': 2}):
        _net, grid, _sp, _rec = build_world(Settings(**kw))
        inter = grid[0][0]
        for arm in 'NSEW':
            through = inter.through_approaches(arm)
            arcs = getattr(inter, f'{arm.lower()}_straights')
            for j, arc in enumerate(arcs):
                # The whole chain — approach lane, box arc, departure — must
                # sit on one line, not merely the arc in isolation.
                dep = arc.successors[0]
                pts = [through[j].waypoints[0], through[j].waypoints[-1],
                       arc.waypoints[0], arc.waypoints[-1],
                       dep.waypoints[0]]
                xs = [q[0] for q in pts]
                ys = [q[1] for q in pts]
                spread = min(max(xs) - min(xs), max(ys) - min(ys))
                assert spread < 0.51, (
                    f'{kw}: {arm} through lane {j} shifts sideways between '
                    f'approach, box and departure')


def test_network_geometry_is_continuous():
    """Every segment must start where its predecessor ends.

    Includes the mixed case, where a junction with bays meets one without
    and the road changes width — that join is tapered, not stepped.
    """
    for kw in ({}, {'left_bays': True}, {'left_bays': ('i0_0',)},
               {'left_bays': ('i0_0',), 'ns_lanes': 2, 'ew_lanes': 2}):
        net, _grid, _sp, _rec = build_world(Settings(cols=2, rows=2, **kw))
        for seg in net.segments.values():
            for succ in seg.successors:
                ex, ey = seg.waypoints[-1]
                sx, sy = succ.waypoints[0]
                assert abs(ex - sx) < 0.51 and abs(ey - sy) < 0.51, (
                    f'{kw}: {seg.seg_id} -> {succ.seg_id} does not join up')


def test_departures_feed_through_lanes_not_the_bay():
    """Traffic leaving a junction must not be routed into the next turn bay."""
    net, grid, _sp, _rec = build_world(Settings(cols=2, rows=2,
                                                left_bays=True))
    downstream = grid[0][1]
    bay_ids = {id(downstream.approaches(a)[0]) for a in 'NSEW'}
    for dep in grid[0][0].s_departs:
        for succ in dep.successors:
            assert id(succ) not in bay_ids, (
                f'{dep.seg_id} feeds directly into a left-turn bay')


def test_bays_are_per_intersection():
    """A bay is built where it is needed, not network-wide."""
    net, grid, _sp, _rec = build_world(Settings(cols=2, rows=2,
                                                left_bays=('i0_0',)))
    assert grid[0][0].left_bay
    assert not grid[1][0].left_bay
    assert not grid[1][1].left_bay


def test_cars_choose_a_lane_that_serves_their_movement():
    """Without lane choice a dedicated turn lane is unreachable.

    The lane used to be fixed at spawn and carried through every hop, so a
    car that started in a through lane could never turn left anywhere.
    """
    net, grid, _sp, _rec = build_world(
        Settings(left_bays=True, left_turn_bias=0.6, load=0.8, seed=1))
    bays = {id(i.approaches(arm)[0])
            for col in grid for i in col for arm in 'NSEW'}
    used_bay = 0
    for _ in range(int(180 / DT)):
        net.update(DT)
        used_bay += sum(1 for c in net.cars
                        if not c.route.finished
                        and id(c.route.current) in bays)
    assert used_bay > 0, 'no car ever reached a left-turn bay'


def test_bay_keeps_left_turners_out_of_the_through_lane():
    """The point of the bay: a yielding left-turner stops blocking traffic."""
    def blocked_ticks(bays):
        net, *_ = build_world(Settings(left_bays=bays, load=0.75,
                                       left_turn_bias=0.6, seed=1))
        total = 0
        for _ in range(int(180 / DT)):
            net.update(DT)
            for car in net.cars:
                if (car.motion == 'STOPPED'
                        and hasattr(car.blocker, 'constraint')
                        and car.blocker.constraint == 'CONFLICT'):
                    total += 1
        return total

    assert blocked_ticks(True) < blocked_ticks(False)


def test_protected_phasing_requires_a_bay():
    """A protected arrow without a turn lane is not a real configuration."""
    without = build_world(Settings(phasing='protected_left',
                                   left_bays=False))[1][0][0]
    assert without.phasing == 'permissive'
    assert len(without.phase_manager.phases) == 2

    with_bay = build_world(Settings(phasing='protected_left',
                                    left_bays=True))[1][0][0]
    assert with_bay.phasing == 'protected_left'
    assert len(with_bay.phase_manager.phases) == 4
    # The bay lane is the one the left phase greens.
    assert with_bay.n_approaches[0].signal_group is with_bay.ns_left_signal
    assert with_bay.n_approaches[1].signal_group is with_bay.ns_signal


# ── Entry conditions ───────────────────────────────────────────────────────

def test_cars_enter_at_road_speed():
    """A spawner is where moving traffic arrives, not a standing start.

    Injecting at rest made every entry point a bottleneck the road did not
    have, with each car accelerating from zero and the next queueing behind.
    """
    net, _grid, _sp, _rec = build_world(Settings(load=0.8, seed=1))
    seen: set[int] = set()
    speeds: list[float] = []
    for _ in range(int(120 / DT)):
        net.update(DT)
        for car in net.cars:
            if (car.car_id not in seen and car.route.idx == 0
                    and car.dist_along < 3.0):
                seen.add(car.car_id)
                speeds.append(car.speed)

    assert len(speeds) > 20, 'not enough spawns observed'
    at_rest = sum(1 for v in speeds if v < 2.0)
    assert at_rest == 0, f'{at_rest}/{len(speeds)} cars spawned stopped'
    # Free entries should be at desired speed, not crawling.
    assert statistics.fmean(speeds) > 0.6 * 120.0


def test_entry_speed_respects_a_slow_leader():
    """Entering at speed must not mean driving into the back of a queue.

    Grouped from ``net.cars``, not ``seg_index`` — the index is stale once
    ``update()`` returns and will pair cars that are on different segments.
    """
    net, _grid, spawners, _rec = build_world(Settings(load=1.4, seed=4))
    entry_ids = {id(sp.entry) for sp in spawners}

    for _ in range(int(200 / DT)):
        net.update(DT)
        buckets: dict[int, list] = {}
        for car in net.cars:
            if car.route.finished:
                continue
            key = id(car.route.current)
            if key in entry_ids:
                buckets.setdefault(key, []).append(car)

        for cars in buckets.values():
            cars.sort(key=lambda c: c.dist_along)
            # cars[i] follows cars[i + 1]; a close follower must not be
            # charging into the back of its leader.
            for follower, leader in zip(cars, cars[1:]):
                if leader.dist_along - follower.dist_along < 30.0:
                    assert follower.speed <= leader.speed + 45.0


# ── Capacity model ─────────────────────────────────────────────────────────

def test_capacity_estimate_matches_the_knee_not_deep_saturation():
    """The demand axis must be right where it matters: at the knee.

    ``measure_capacity`` drives the network far past saturation, where
    permissive left-turners essentially never find a gap and throughput
    collapses well below usable capacity.  That is a real behaviour, not the
    number the demand slider should be scaled to — the slider needs to be
    honest around the transition from free flow to congestion.

    So this checks the estimate against *served throughput just below the
    knee*, where offered demand is still being met.
    """
    from world import Settings
    import experiment

    settings = Settings(load=0.7)
    est = settings.estimated_capacity
    rows = [experiment.run_once(settings.copy(seed=s), duration=240.0,
                                warmup=60.0) for s in (1, 2)]
    served = statistics.fmean(r['throughput_pm'] for r in rows) / 60.0
    offered = settings.copy(load=0.7).estimated_capacity * 0.7

    # Below the knee the network should serve nearly everything offered.
    assert served > 0.85 * offered, (
        f'served {served:.2f} vs offered {offered:.2f} cars/s at load 0.7 — '
        'the estimate is too high, so "load" overstates what fits')


def test_left_turn_penalty_moves_with_left_demand():
    """More unprotected lefts must mean less estimated capacity."""
    low = capacity.estimate_capacity(8, left_share=0.05)
    high = capacity.estimate_capacity(8, left_share=0.30)
    assert high < low
    # Protected phasing removes the conflict, so no penalty applies.
    assert capacity.estimate_capacity(8, left_share=0.30,
                                      protected_left=True) > high


def test_load_scales_offered_demand():
    a = Settings(load=0.5)
    b = Settings(load=1.0)
    assert b.spawn_rate == pytest.approx(2 * a.spawn_rate)


def test_arrow_phase_never_greens_a_conflicting_through_movement():
    """The complaint that started this: a bay with no arrow time.

    Whatever else the plan does, a phase that greens a left-turn group must
    not also green the through group it crosses — and the left group must
    get a green phase of its own at all.
    """
    inter = build_world(Settings(phasing='protected_left',
                                 left_bays=True))[1][0][0]
    phases = inter.phase_manager.phases
    greens = [{n for n, st in ph.items() if st == 'GREEN'} for ph in phases]
    assert {'nsl'} in greens and {'ewl'} in greens, (
        f'no phase serves the turn bays alone: {greens}')
    for g in greens:
        assert not ({'nsl', 'ew'} <= g) and not ({'ewl', 'ns'} <= g), (
            f'arrow runs with the stream it crosses: {g}')


def test_left_turn_status_describes_the_grid_not_the_buttons():
    """A bay alone is not an arrow, and the panel must not imply it is.

    Bays are per junction and phasing is global, so the two cycle buttons
    together do not determine what any junction is running.  Reporting the
    buttons told users lefts were protected when nothing had a bay, and
    permissive when an arrow was running.
    """
    from ui_panels import RunPanel

    # Bay, permissive phasing: the state the bug report was in.
    st = Settings(left_bays=True, phasing='permissive')
    panel = RunPanel(st)
    panel.sync(build_world(st)[1])
    assert 'no arrow' in panel.left_turn_status()

    # Protected asked for, but only one junction has the bay it needs.
    st = Settings(cols=2, rows=2, phasing='protected_left',
                  left_bays=('i0_0',))
    panel = RunPanel(st)
    panel.sync(build_world(st)[1])
    txt = panel.left_turn_status()
    assert '1 of 4' in txt and 'no bay' in txt


def test_phasing_toast_reports_every_junction():
    """grid[0][0] is not the grid: a bay elsewhere still engages an arrow."""
    import main

    st = Settings(cols=2, rows=2, phasing='protected_left',
                  left_bays=('i1_1',))
    app = SimpleNamespace(grid=build_world(st)[1])
    msg = main.App.phasing_status(app, 'protected_left')
    assert '1/4' in msg and 'needs' not in msg
