"""Headless smoke test for Stage 1 — run with .venv/bin/python3 smoke_test.py"""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'

import pygame
pygame.display.init()
pygame.display.set_mode((1, 1))

from network import LaneSegment, Network
from car2 import Car, Route
from spawner import Spawner

print("=== Stage 1 Smoke Test ===\n")

# Single horizontal road
network = Network()
seg = LaneSegment('road', [(0.0, 460.0), (800.0, 460.0)])
network.add_segment(seg)
spawner = Spawner('s1', seg, spawns_per_second=2.0)  # high rate to build a queue
network.spawners.append(spawner)

FPS = 50
dt = 1.0 / FPS
ticks = 500  # 10 simulated seconds

for _ in range(ticks):
    network.update(dt)

live = len(network.cars)
exited = network.total_exited
spawned = spawner.total_spawned

print(f"Cars on road  : {live}")
print(f"Total exited  : {exited}")
print(f"Total spawned : {spawned}")
conservation_ok = (live + exited) == spawned
print(f"Conservation  : {live} + {exited} = {live+exited} == {spawned}  "
      + ("✓" if conservation_ok else "✗ FAIL"))
print()

# Check for overlaps
failures = []
if live > 1:
    sorted_cars = sorted(network.cars, key=lambda c: c.dist_along)
    min_gap = float('inf')
    worst = None
    for i in range(len(sorted_cars) - 1):
        gap = (sorted_cars[i+1].dist_along - sorted_cars[i].dist_along
               - 2 * Car.RADIUS)
        if gap < min_gap:
            min_gap = gap
            worst = (sorted_cars[i], sorted_cars[i+1])

    gap_ok = min_gap >= Car.MIN_GAP
    print(f"Min bumper gap: {min_gap:.2f} px  "
          + (f"✓ (>= MIN_GAP={Car.MIN_GAP})" if gap_ok else f"✗ OVERLAP (MIN={Car.MIN_GAP})"))
    if worst:
        a, b = worst
        print(f"  Worst pair: car#{a.car_id} @{a.dist_along:.1f}px  "
              f"car#{b.car_id} @{b.dist_along:.1f}px")
    if not gap_ok:
        failures.append("car overlap detected")
else:
    gap_ok = True
    print("(fewer than 2 cars on road — gap check skipped)")

print()
print("Live car snapshot:")
for car in sorted(network.cars, key=lambda c: c.dist_along)[:8]:
    print(f"  {car}")

if not conservation_ok:
    failures.append("conservation violated")

print()
if failures:
    print("=== FAIL ===")
    for f in failures:
        print(f"  - {f}")
else:
    print("=== PASS ===")
