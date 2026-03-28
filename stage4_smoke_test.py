"""stage4_smoke_test.py — Headless tests for Stage 4 (2×2 grid routing)."""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'
import pygame
pygame.display.init(); pygame.display.set_mode((1, 1))

from collections import defaultdict
from network import Network
from car2 import Car
from grid_builder import GridBuilder

print("=== Stage 4 Smoke Test ===\n")
failures = []

network = Network()
builder = GridBuilder(cols=2, rows=2, spacing=380.0, box_half=35.0,
                      green_time=5.0, yellow_time=1.0, clearance=0.5)
grid, spawners = builder.build(network, 210.0, 270.0, spawn_rate=1.2)

FPS, dt, sim_secs = 50, 1.0 / 50, 60
violation_count = 0
pre_snap: dict = {}

for tick in range(sim_secs * FPS):
    new_snap: dict = {}
    for car in network.cars:
        if car.route.finished:
            continue
        seg = car.route.current
        if seg.stop_line_dist is None or seg.signal_group is None:
            continue
        new_snap[car.car_id] = (seg.seg_id, seg.stop_line_dist,
                                 seg.signal_group.state, car.dist_along)
    network.update(dt)
    car_map = {c.car_id: c for c in network.cars}
    for cid, (sid, sld, pre_state, pre_dist) in pre_snap.items():
        if cid not in car_map:
            continue
        car = car_map[cid]
        if car.route.finished or car.route.current.seg_id != sid:
            continue
        if pre_dist < sld and car.dist_along > sld + 3 * Car.RADIUS:
            if pre_state in ('RED', 'YELLOW'):
                violation_count += 1
    pre_snap = new_snap

live    = len(network.cars)
exited  = network.total_exited
spawned = sum(sp.total_spawned for sp in spawners)

# ── 1. Conservation ──
ok = (live + exited) == spawned
print(f"1. Conservation : {live}+{exited}={live+exited} == {spawned}  " + ("✓" if ok else "✗"))
if not ok:
    failures.append("conservation violated")

# ── 2. No same-segment overlaps ──
by_seg: dict = defaultdict(list)
for car in network.cars:
    if not car.route.finished:
        by_seg[car.route.current.seg_id].append(car)
overlaps = 0
for cars in by_seg.values():
    sc = sorted(cars, key=lambda c: c.dist_along)
    for i in range(len(sc) - 1):
        if sc[i + 1].dist_along - sc[i].dist_along - 2 * Car.RADIUS < Car.MIN_GAP - 1:
            overlaps += 1
ok = overlaps == 0
print(f"2. No overlaps  : {overlaps}  " + ("✓" if ok else "✗"))
if not ok:
    failures.append(f"{overlaps} overlaps")

# ── 3. Stop-line compliance ──
ok = violation_count <= 10
print(f"3. Stop-line    : {violation_count} violations  " + ("✓" if ok else "✗"))
if not ok:
    failures.append(f"{violation_count} red-light crossings")

# ── 4. Cars exited ──
ok = exited > 0
print(f"4. Exited       : {exited}  " + ("✓" if ok else "✗"))
if not ok:
    failures.append("no exits")

# ── 5. Multi-hop routes present ──
multi_hop = sum(1 for c in network.cars if len(c.route.segments) >= 6)
ok = multi_hop > 0 or exited > 10
print(f"5. Multi-hop    : {multi_hop} live w/ 6+ segs  " + ("✓" if ok else "✗"))
if not ok:
    failures.append("no multi-hop routes seen")

# ── 6. Average wait (signals had effect) ──
ok = network.average_wait_time > 0.5
print(f"6. Avg wait     : {network.average_wait_time:.2f} s  " + ("✓" if ok else "✗"))
if not ok:
    failures.append("no stopping observed")

print()
print(f"Spawned/spawner: { {sp.spawner_id: sp.total_spawned for sp in spawners} }")
print(f"Total exited: {exited}  avg wait: {network.average_wait_time:.1f}s")
print()
if failures:
    print("=== FAIL ===")
    for f in failures:
        print(f"  - {f}")
else:
    print("=== PASS ===")
