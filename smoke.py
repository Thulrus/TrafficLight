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


def run_scenario(app, key: str) -> tuple[int, int]:
    """Load a scenario, run it while drawing, return (exited, drawn)."""
    change = type('Change', (), {
        'target': 'global', 'param': 'load_scenario', 'value': key})()
    app.apply_change(change)

    frames = int(SECONDS_PER_SCENARIO * FPS)
    drawn = 0
    for f in range(frames):
        app.step(1.0 / FPS)
        # Cycle the tabs so every panel is exercised, not just the map.
        app.panel.tabs.index = (f // 120) % 4
        app.draw()
        drawn += 1
    return app.network.total_exited, drawn


def main_() -> int:
    app = main.App()
    failures: list[str] = []

    for sc in scenarios.SCENARIOS:
        exited, drawn = run_scenario(app, sc.key)
        ok = exited > 0
        print(f'  {"ok " if ok else "FAIL"} {sc.key:<18} '
              f'{SECONDS_PER_SCENARIO:.0f}s  exited={exited:<5} '
              f'live={len(app.network.cars):<4} frames={drawn}')
        if not ok:
            failures.append(f'{sc.key}: no vehicle completed a trip')

    if failures:
        print('\nFAILED:')
        for f in failures:
            print('  -', f)
        return 1

    print(f'\nOK - {len(scenarios.SCENARIOS)} scenarios ran '
          f'{SECONDS_PER_SCENARIO:.0f}s each, all tabs drawn every frame')
    return 0


if __name__ == '__main__':
    sys.exit(main_())
