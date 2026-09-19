"""smoke.py — Fast pre-flight check that the app actually works.

Run headlessly::

    SDL_VIDEODRIVER=dummy python smoke.py

Why this exists as a script rather than a one-liner in tasks.json: the
previous version was an inline `python -c` that stepped each scenario for two
simulated seconds.  That is less than the time it takes any vehicle to
complete a trip, so it passed cheerfully while the app crashed ten seconds
in — the renderer reached through a car whose route had just finished.

A smoke test that never reaches the interesting part of the lifecycle is
worse than none, because it is trusted.  This one runs every scenario well
past the first completed trips, draws every frame, and fails loudly if a
scenario never serves anybody.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import main          # noqa: E402
import scenarios     # noqa: E402

# Long enough that vehicles spawn, cross the network and exit — the whole
# lifecycle, including the segment transitions that removal races with.
SECONDS_PER_SCENARIO = 45.0
FPS = 60


def run_scenario(app, key: str) -> tuple[int, int, int]:
    """Load a scenario, run it while drawing.

    Returns (exited, hops_completed, frames).  ``hops_completed`` counts cars
    that have moved past their first segment: on a long corridor a car may
    still be in transit after the whole window, so "nobody exited" does not
    by itself mean the network is broken.
    """
    change = type('Change', (), {
        'target': 'global', 'param': 'load_scenario', 'value': key})()
    app.apply_change(change)

    frames = int(SECONDS_PER_SCENARIO * FPS)
    for f in range(frames):
        app.step(1.0 / FPS)
        # Cycle the tabs so every panel is exercised, not just the map.
        app.panel.tabs.index = (f // 120) % 4
        app.draw()

    hops = sum(1 for c in app.network.cars
               if not c.route.finished and c.route.idx > 0)
    return app.network.total_exited, hops, frames


def main_() -> int:
    app = main.App()
    failures: list[str] = []
    total_exits = 0

    for sc in scenarios.SCENARIOS:
        exited, hops, drawn = run_scenario(app, sc.key)
        total_exits += exited
        live = len(app.network.cars)
        # Traffic must be getting somewhere: either completing trips, or —
        # on a corridor longer than the window — at least crossing junctions.
        ok = exited > 0 or hops > 0
        print(f'  {"ok " if ok else "FAIL"} {sc.key:<18} '
              f'{SECONDS_PER_SCENARIO:.0f}s  exited={exited:<5} '
              f'in-transit-past-1st-hop={hops:<4} live={live:<4} '
              f'frames={drawn}')
        if not ok:
            failures.append(f'{sc.key}: nothing moved through the network')

    # At least somewhere, cars must complete trips — that is the part of the
    # lifecycle where removal races with rendering, and where the crash that
    # motivated this script lived.
    if total_exits == 0:
        failures.append('no vehicle completed a trip in ANY scenario')

    if failures:
        print('\nFAILED:')
        for f in failures:
            print('  -', f)
        return 1

    print(f'\nOK - {len(scenarios.SCENARIOS)} scenarios ran '
          f'{SECONDS_PER_SCENARIO:.0f}s each, {total_exits} trips completed, '
          f'all tabs drawn every frame')
    return 0


if __name__ == '__main__':
    sys.exit(main_())
