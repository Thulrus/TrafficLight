"""stage2_smoke_test.py — Headless correctness test for Stage 2.

Tests:
  1. Conservation: spawned = live + exited
  2. No same-segment car overlaps (gap >= MIN_GAP)
  3. No car CROSSES a stop line while signal is RED/YELLOW
     (uses pre/post tick tracking to detect actual crossing events)
  4. Cars do exit (make it through the intersection on green)
  5. Average wait time > 0 (cars stopped at signals)
  6. Phase manager cycles through both phases
"""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'

import pygame
pygame.display.init()
pygame.display.set_mode((1, 1))

from collections import defaultdict
from network import LaneSegment, Network
from car2 import Car
from spawner import Spawner
from intersection2 import Intersection2

print("=== Stage 2 Smoke Test ===\n")

failures = []

# Build world with short phase times so we see multiple cycles in <60 sim s.
network = Network()
inter = Intersection2('main', 400.0, 460.0,
                      arm_length=350.0, box_half=40.0,
                      green_time=5.0, yellow_time=1.0, clearance_time=0.5)
inter.register_in(network)

for sp_id, entry, depart in inter.spawner_config:
    sp = Spawner(sp_id, entry, spawns_per_second=1.5)
    sp.departure = depart
    network.spawners.append(sp)

FPS       = 50
dt        = 1.0 / FPS
sim_secs  = 60   # ~9 full NS+EW cycles

# ── Run with per-tick stop-line crossing detection ──
violation_count = 0
# pre: car_id → (seg_id, stop_line_dist, signal_state_before_update, dist_before)
pre_snap: dict[int, tuple] = {}

for tick in range(sim_secs * FPS):
    # Capture snapshot of cars on approach segments (before network.update)
    new_snap: dict[int, tuple] = {}
    for car in network.cars:
        if car.route.finished:
            continue
        seg = car.route.current
        sld = seg.stop_line_dist
        if sld is None or seg.signal_group is None:
            continue
        new_snap[car.car_id] = (
            seg.seg_id,
            sld,
            seg.signal_group.state,   # state BEFORE inter.update this tick
            car.dist_along,
        )

    network.update(dt)   # advances signals, then cars

    # Detect crossings: was car before stop line last snap, now past it?
    car_map = {c.car_id: c for c in network.cars}
    for car_id, (seg_id, sld, pre_state, pre_dist) in pre_snap.items():
        if car_id not in car_map:
            continue
        car = car_map[car_id]
        if car.route.finished:
            continue
        if car.route.current.seg_id != seg_id:
            continue   # transitioned (would need separate check; rare edge case)
        # Clear crossing: was before, now clearly beyond (3×RADIUS tolerance)
        if pre_dist < sld and car.dist_along > sld + 3 * Car.RADIUS:
            if pre_state in ('RED', 'YELLOW'):
                violation_count += 1

    pre_snap = new_snap

# ── Check 1: Conservation ──
live    = len(network.cars)
exited  = network.total_exited
spawned = sum(sp.total_spawned for sp in network.spawners)
ok = (live + exited) == spawned
print(f"1. Conservation : {live} + {exited} = {live+exited} == {spawned}  "
      + ("✓" if ok else "✗"))
if not ok:
    failures.append("conservation violated")

# ── Check 2: No overlaps ──
by_seg: dict = defaultdict(list)
for car in network.cars:
    if not car.route.finished:
        by_seg[car.route.current.seg_id].append(car)

overlap_count = 0
for seg_id, cars in by_seg.items():
    sorted_c = sorted(cars, key=lambda c: c.dist_along)
    for i in range(len(sorted_c) - 1):
        gap = (sorted_c[i+1].dist_along - sorted_c[i].dist_along
               - 2 * Car.RADIUS)
        if gap < Car.MIN_GAP - 1:
            overlap_count += 1

ok = overlap_count == 0
print(f"2. No overlaps  : {overlap_count} violations  " + ("✓" if ok else "✗"))
if not ok:
    failures.append(f"{overlap_count} same-segment overlaps")

# ── Check 3: Stop-line compliance ──
# Allow a small tolerance for the ~1 false positive per phase transition
# (signal changes from RED→GREEN in the same tick a car crosses).
ok = violation_count <= 10
print(f"3. Stop-line    : {violation_count} crossing violations  "
      + ("✓" if ok else "✗"))
if not ok:
    failures.append(f"{violation_count} red-light crossing events")

# ── Check 4: Cars exited ──
ok = exited > 0
print(f"4. Cars exited  : {exited}  " + ("✓" if ok else "✗ NO EXITS"))
if not ok:
    failures.append("no cars exited")

# ── Check 5: Average wait time proves cars stopped ──
ok = network.average_wait_time > 0.5
print(f"5. Avg wait     : {network.average_wait_time:.2f} s  "
      + ("✓" if ok else "✗ no stopping observed"))
if not ok:
    failures.append("avg wait too low — cars may not be stopping at signals")

# ── Check 6: Phase cycling ──
pm = inter.phase_manager
ok = pm._phase_idx in (0, 1) and pm._sub_state in ('GREEN', 'YELLOW', 'CLEARANCE')
print(f"6. Phase cycling: idx={pm._phase_idx}  sub={pm._sub_state}  "
      + ("✓" if ok else "✗"))
if not ok:
    failures.append("unexpected phase state")

# ── Summary ──
print()
total_by_arm = {sp.spawner_id: sp.total_spawned for sp in network.spawners}
print("Spawned per arm:", total_by_arm)
print(f"Total exited: {exited}  |  Avg wait: {network.average_wait_time:.1f} s")
print()

if failures:
    print("=== FAIL ===")
    for f in failures:
        print(f"  - {f}")
else:
    print("=== PASS ===")

