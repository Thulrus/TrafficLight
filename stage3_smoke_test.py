"""stage3_smoke_test.py — Headless tests for Stage 3 (turns + conflict zones)."""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'
import pygame
pygame.display.init(); pygame.display.set_mode((1, 1))

from collections import defaultdict
from network import Network
from car2 import Car
from spawner import Spawner
from intersection2 import Intersection2

print("=== Stage 3 Smoke Test ===\n")
failures = []

network = Network()
inter = Intersection2('main', 400.0, 460.0,
                      arm_length=330.0, box_half=40.0,
                      green_time=5.0, yellow_time=1.0, clearance_time=0.5)
inter.register_in(network)

for sp_id, approach, templates in inter.iter_spawner_templates(straight_frac=0.6, left_frac=0.2):
    sp = Spawner(sp_id, approach, spawns_per_second=1.5)
    sp.route_templates = templates
    network.spawners.append(sp)

FPS, dt, sim_secs = 50, 1.0/50, 60
violation_count = 0
pre_snap = {}

for tick in range(sim_secs * FPS):
    new_snap = {}
    for car in network.cars:
        if car.route.finished: continue
        seg = car.route.current
        if seg.stop_line_dist is None or seg.signal_group is None: continue
        new_snap[car.car_id] = (seg.seg_id, seg.stop_line_dist,
                                 seg.signal_group.state, car.dist_along)

    network.update(dt)

    car_map = {c.car_id: c for c in network.cars}
    for cid, (sid, sld, pre_state, pre_dist) in pre_snap.items():
        if cid not in car_map: continue
        car = car_map[cid]
        if car.route.finished or car.route.current.seg_id != sid: continue
        if pre_dist < sld and car.dist_along > sld + 3*Car.RADIUS:
            if pre_state in ('RED', 'YELLOW'):
                violation_count += 1
    pre_snap = new_snap

live   = len(network.cars)
exited = network.total_exited
spawned = sum(sp.total_spawned for sp in network.spawners)

# ── 1. Conservation ──
ok = (live + exited) == spawned
print(f"1. Conservation : {live}+{exited}={live+exited} == {spawned}  " + ("✓" if ok else "✗"))
if not ok: failures.append("conservation violated")

# ── 2. No same-segment overlaps ──
by_seg = defaultdict(list)
for car in network.cars:
    if not car.route.finished:
        by_seg[car.route.current.seg_id].append(car)
overlaps = 0
for cars in by_seg.values():
    sc = sorted(cars, key=lambda c: c.dist_along)
    for i in range(len(sc)-1):
        gap = sc[i+1].dist_along - sc[i].dist_along - 2*Car.RADIUS
        if gap < Car.MIN_GAP - 1:
            overlaps += 1
ok = overlaps == 0
print(f"2. No overlaps  : {overlaps}  " + ("✓" if ok else "✗"))
if not ok: failures.append(f"{overlaps} overlaps")

# ── 3. Stop-line compliance ──
ok = violation_count <= 10
print(f"3. Stop-line    : {violation_count} violations  " + ("✓" if ok else "✗"))
if not ok: failures.append(f"{violation_count} red-light crossings")

# ── 4. Cars exited ──
ok = exited > 0
print(f"4. Exited       : {exited}  " + ("✓" if ok else "✗"))
if not ok: failures.append("no exits")

# ── 5. Route diversity (all 3 route types used) ──
# Check live cars' routes for segment diversity
route_segs = set()
for car in network.cars:
    for seg in car.route.segments:
        route_segs.add(seg.seg_id)
has_straight = any('straight' in s for s in route_segs)
has_left     = any('_left' in s for s in route_segs)
has_right    = any('_right' in s for s in route_segs)
ok = has_straight and has_left and has_right
print(f"5. Route diversity: straight={has_straight} left={has_left} right={has_right}  "
      + ("✓" if ok else "✗"))
if not ok: failures.append("some turn directions not used")

# ── 6. Avg wait proves stopping ──
ok = network.average_wait_time > 0.5
print(f"6. Avg wait     : {network.average_wait_time:.2f} s  " + ("✓" if ok else "✗"))
if not ok: failures.append("no stopping observed")

print()
print(f"Spawned/arm: { {sp.spawner_id: sp.total_spawned for sp in network.spawners} }")
print(f"Total exited: {exited}  avg wait: {network.average_wait_time:.1f}s")
print()
if failures:
    print("=== FAIL ===")
    for f in failures: print(f"  - {f}")
else:
    print("=== PASS ===")
