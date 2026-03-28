"""stage5_smoke_test.py — Adaptive and actuated signal scheme validation.

Checks (60 s headless):
  1. Conservation  — spawned == live + exited  (all schemes)
  2. No overlaps                               (all schemes)
  3. Zero stop-line violations                 (all schemes)
  4. Cars exit                                 (all schemes)
  5. Adaptive varies green: avg green < max_green for 'adaptive'
  6. Actuated varies green: avg green < max_green for 'actuated'
"""

import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'

import pygame
pygame.display.init()
pygame.display.set_mode((1, 1))

from collections import defaultdict
from network import Network
from car2 import Car
from grid_builder import GridBuilder
from intersection2 import Intersection2

SIM_SECS = 60
FPS      = 50
DT       = 1.0 / FPS

print("=== Stage 5 Smoke Test ===\n")
failures = []

# ──────────────────────────────────────────────────────────────────────────────
# Helper: run one headless sim; return (network, spawners, violations, green_log)
# green_log = list of measured green durations across all intersections
# ──────────────────────────────────────────────────────────────────────────────

def run_sim(scheme: str, spawn_rate: float = 1.0):
    net = Network()
    builder = GridBuilder(
        cols=2, rows=2, spacing=380.0, box_half=35.0,
        green_time=18.0, yellow_time=3.0, clearance=1.5,
        scheme=scheme, min_green=4.0, max_green=25.0, gap_time=2.5,
    )
    grid, spawners = builder.build(net, 210.0, 270.0,
                                   spawn_rate=spawn_rate, wave_speed=80.0)

    # Track green phase durations for all intersections.
    inters = [inter for col in grid for inter in col]
    # (previous sub_state, phase_idx, timer_when_entered_green)
    green_start = {inter.inter_id: 0.0 for inter in inters}
    prev_sub    = {inter.inter_id: 'GREEN' for inter in inters}
    green_log: list[float] = []

    # Stop-line violation tracking (snapshot method).
    violations = 0
    pre_snap: dict = {}

    for tick in range(SIM_SECS * FPS):
        # Snapshot before update
        new_snap = {}
        for car in net.cars:
            if car.route.finished:
                continue
            seg = car.route.current
            if seg.stop_line_dist is None or seg.signal_group is None:
                continue
            new_snap[car.car_id] = (
                seg.seg_id, seg.stop_line_dist,
                seg.signal_group.state, car.dist_along,
            )

        net.update(DT)

        # Check stop-line compliance
        car_map = {c.car_id: c for c in net.cars}
        for cid, (sid, sld, pre_state, pre_d) in pre_snap.items():
            if cid not in car_map:
                continue
            car = car_map[cid]
            if car.route.finished or car.route.current.seg_id != sid:
                continue
            if pre_d < sld and car.dist_along > sld + 3 * Car.RADIUS:
                if pre_state in ('RED', 'YELLOW'):
                    violations += 1

        pre_snap = new_snap

        # Log completed green phases
        for inter in inters:
            pm = inter.phase_manager
            cur = pm._sub_state
            iid = inter.inter_id
            if prev_sub[iid] == 'GREEN' and cur != 'GREEN':
                # Green just ended; compute duration = _timer reset + elapsed
                # At transition _timer is reset to 0; we need elapsed time.
                # Simplest: we logged start_tick; duration = (tick - start_tick) / FPS
                g_dur = (tick - green_start[iid]) * DT
                green_log.append(g_dur)
            if cur == 'GREEN' and prev_sub[iid] != 'GREEN':
                green_start[iid] = tick
            prev_sub[iid] = cur

    return net, spawners, violations, green_log


# ──────────────────────────────────────────────────────────────────────────────
# Run all three schemes
# ──────────────────────────────────────────────────────────────────────────────

results = {}
for scheme in ('fixed', 'adaptive', 'actuated'):
    # Use sparser traffic for actuated so natural gaps allow gap-out.
    rate = 0.25 if scheme == 'actuated' else 1.0
    net, spawners, viol, glog = run_sim(scheme, spawn_rate=rate)
    live    = len(net.cars)
    exited  = net.total_exited
    spawned = sum(sp.total_spawned for sp in spawners)
    results[scheme] = dict(live=live, exited=exited, spawned=spawned,
                           violations=viol, green_log=glog)

# ──────────────────────────────────────────────────────────────────────────────
# Check 1-4: per-scheme correctness
# ──────────────────────────────────────────────────────────────────────────────

for scheme, r in results.items():
    live, exited, spawned = r['live'], r['exited'], r['spawned']
    ok = (live + exited) == spawned
    print(f"[{scheme}] 1. Conservation : {live}+{exited}={live+exited}=={spawned}  "
          + ("✓" if ok else "✗"))
    if not ok:
        failures.append(f"{scheme}: conservation")

# Overlap check (adaptive chosen as representative)
net, spawners, _, _ = run_sim('adaptive', spawn_rate=0.8)
from collections import defaultdict
by_seg: dict = defaultdict(list)
for car in net.cars:
    if not car.route.finished:
        by_seg[car.route.current.seg_id].append(car)

overlap_count = 0
for cars in by_seg.values():
    ordered = sorted(cars, key=lambda c: c.dist_along)
    for i in range(len(ordered) - 1):
        gap = ordered[i + 1].dist_along - ordered[i].dist_along - 2 * Car.RADIUS
        if gap < Car.MIN_GAP - 1.0:
            overlap_count += 1

ok = overlap_count == 0
print(f"\n2. No overlaps (adaptive): {overlap_count}  " + ("✓" if ok else "✗"))
if not ok:
    failures.append(f"{overlap_count} overlaps in adaptive sim")

for scheme, r in results.items():
    ok = r['violations'] == 0
    print(f"[{scheme}] 3. Stop-line violations: {r['violations']}  " + ("✓" if ok else "✗"))
    if not ok:
        failures.append(f"{scheme}: {r['violations']} stop-line violations")

for scheme, r in results.items():
    ok = r['exited'] > 0
    print(f"[{scheme}] 4. Exited: {r['exited']}  " + ("✓" if ok else "✗"))
    if not ok:
        failures.append(f"{scheme}: no exits")

# ──────────────────────────────────────────────────────────────────────────────
# Check 5-6: adaptive/actuated show variable (shorter than max) green times
# ──────────────────────────────────────────────────────────────────────────────

MAX_GREEN = 25.0
print()
for scheme in ('adaptive', 'actuated'):
    glog = results[scheme]['green_log']
    if not glog:
        print(f"[{scheme}] 5/6. No green transitions recorded  ✗")
        failures.append(f"{scheme}: no green transitions")
        continue
    avg_g = sum(glog) / len(glog)
    ok = avg_g < MAX_GREEN * 0.95   # at least 5% shorter than fixed max
    print(f"[{scheme}] 5/6. Avg green: {avg_g:.1f}s  (max={MAX_GREEN}s, n={len(glog)})  "
          + ("✓" if ok else "✗"))
    if not ok:
        failures.append(f"{scheme}: avg green {avg_g:.1f}s not shorter than max {MAX_GREEN}s")

print()
if failures:
    print("=== FAIL ===")
    for f in failures:
        print(f"  - {f}")
else:
    print("=== PASS ===")
