"""experiment.py — Run simulations headlessly and compare them.

Watching one configuration tells you what that configuration does.  It cannot
tell you whether it is *better*, because "better" needs a controlled
comparison: same demand, same seed, same geometry, one thing changed.  Doing
that by hand — rebuild, watch, remember the number, rebuild again — is slow
enough that in practice nobody does it, which is how a simulation ends up
full of interesting behaviour nobody has measured.

Two entry points:

``run_once``    one configuration, headless, returns summary statistics.
``sweep``       a grid of configurations × seeds, returns rows ready for CSV.

Command line::

    python experiment.py --scenario asymmetric --schemes all --seeds 5
    python experiment.py --sweep-load 0.3:1.5:10 --out runs/load_sweep.csv

Replication matters.  A single run of a stochastic simulation can easily
differ by 15% from the next; conclusions drawn from one seed are usually
noise.  ``sweep`` therefore defaults to several seeds and reports the spread
alongside the mean, so it is visible when a difference is not real.
"""

from __future__ import annotations

import argparse
import csv
import os
import statistics
import sys
import time

from phases2 import SCHEMES
from world import Settings, build_world
import scenarios


def run_once(settings: Settings, duration: float = 300.0,
             warmup: float = 60.0, dt: float = 1.0 / 50.0,
             recorder: bool = False) -> dict:
    """Simulate one configuration and return its summary statistics.

    ``warmup`` seconds are simulated and then discarded.  A network starts
    empty, and an empty network has no delay and no queues; including that
    transient makes every configuration look better than it is, and makes
    configurations that fill up slowly look best of all.
    """
    net, grid, spawners, rec = build_world(settings)

    for _ in range(int(warmup / dt)):
        net.update(dt)

    # Reset the accumulators so only the measured period counts.
    base = {
        'exited': net.total_exited,
        'wait': net.total_wait_time,
        'trip': net.total_trip_time,
        'stop': net.total_stop_time,
        'light': net.total_light_wait,
        'time': net.sim_time,
        'dropped': net.total_dropped,
    }

    steps = int(duration / dt)
    for _ in range(steps):
        net.update(dt)
        if recorder:
            rec.update(dt, net)

    exited = net.total_exited - base['exited']
    elapsed = net.sim_time - base['time']
    row = {
        'exited': exited,
        'duration': round(elapsed, 1),
        'throughput_pm': round(exited / elapsed * 60.0, 2) if elapsed else 0.0,
        'offered_pm': round(net.offered_rate * 60.0, 2),
        'avg_delay': round((net.total_wait_time - base['wait']) / exited, 2)
                     if exited else 0.0,
        'avg_trip': round((net.total_trip_time - base['trip']) / exited, 2)
                    if exited else 0.0,
        'avg_stop': round((net.total_stop_time - base['stop']) / exited, 2)
                    if exited else 0.0,
        'avg_light_wait': round((net.total_light_wait - base['light']) / exited, 2)
                          if exited else 0.0,
        'dropped': net.total_dropped - base['dropped'],
        'live_end': len(net.cars),
        'stopped_end': sum(1 for c in net.cars if c.motion == 'STOPPED'),
    }
    if recorder:
        row['_recorder'] = rec
        row['_network'] = net
    return row


# Metrics where a smaller number is the better outcome.
LOWER_IS_BETTER = {'avg_delay', 'avg_trip', 'avg_stop', 'avg_light_wait',
                   'dropped', 'stopped_end'}


def replicate(settings: Settings, seeds: int = 3, **kw) -> dict:
    """Run one configuration across *seeds* seeds; return mean and spread."""
    runs = [run_once(settings.copy(seed=s), **kw) for s in range(1, seeds + 1)]
    out: dict = {'seeds': seeds}
    for key in runs[0]:
        if key.startswith('_'):
            continue
        vals = [r[key] for r in runs]
        out[key] = round(statistics.fmean(vals), 2)
        out[key + '_sd'] = (round(statistics.stdev(vals), 2)
                            if len(vals) > 1 else 0.0)
    return out


def sweep(base: Settings, axis: str, values: list, seeds: int = 3,
          duration: float = 300.0, progress=None) -> list[dict]:
    """Vary one setting across *values*, replicating each point."""
    rows = []
    for i, v in enumerate(values):
        cfg = base.copy(**{axis: v})
        row = replicate(cfg, seeds=seeds, duration=duration)
        row[axis] = v
        row['scenario'] = base.scenario
        rows.append(row)
        if progress:
            progress(i + 1, len(values), axis, v, row)
    return rows


def write_csv(rows: list[dict], path: str) -> str:
    """Write sweep rows to CSV, creating parent directories as needed."""
    if not rows:
        raise ValueError('nothing to write')
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    keys: list[str] = []
    for row in rows:
        for k in row:
            if not k.startswith('_') and k not in keys:
                keys.append(k)
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=keys, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    return path


def format_table(rows: list[dict], axis: str,
                 columns=('throughput_pm', 'avg_delay', 'avg_stop',
                          'dropped')) -> str:
    """Render sweep results as a fixed-width table with ± spread."""
    head = f'{axis:>18} ' + ' '.join(f'{c:>16}' for c in columns)
    lines = [head, '-' * len(head)]
    best: dict[str, float] = {}
    for c in columns:
        vals = [r[c] for r in rows if c in r]
        if vals:
            best[c] = min(vals) if c in LOWER_IS_BETTER else max(vals)
    for r in rows:
        cells = []
        for c in columns:
            v = r.get(c, 0.0)
            sd = r.get(c + '_sd', 0.0)
            mark = '*' if best.get(c) == v else ' '
            cells.append(f'{v:>9.2f}±{sd:<5.1f}{mark}')
        lines.append(f'{str(r.get(axis)):>18} ' + ' '.join(cells))
    lines.append('')
    lines.append('* = best in column.  ± is the standard deviation across '
                 'seeds: differences smaller than it are not real.')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def _parse_range(spec: str) -> list[float]:
    """Parse 'lo:hi:n' into n evenly spaced values."""
    lo, hi, n = spec.split(':')
    lo, hi, n = float(lo), float(hi), int(n)
    if n < 2:
        return [lo]
    step = (hi - lo) / (n - 1)
    return [round(lo + i * step, 4) for i in range(n)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description='Headless traffic-simulation experiments.')
    ap.add_argument('--scenario', default='scheme_shootout',
                    choices=[s.key for s in scenarios.SCENARIOS])
    ap.add_argument('--schemes', default='all',
                    help="'all', or a comma-separated list of scheme names.")
    ap.add_argument('--sweep-load', metavar='LO:HI:N',
                    help='Sweep demand load instead of comparing schemes.')
    ap.add_argument('--sweep-green', metavar='LO:HI:N',
                    help='Sweep green time.')
    ap.add_argument('--sweep-offset', metavar='LO:HI:N',
                    help='Sweep green-wave speed (corridor coordination).')
    ap.add_argument('--seeds', type=int, default=3)
    ap.add_argument('--duration', type=float, default=300.0)
    ap.add_argument('--warmup', type=float, default=60.0)
    ap.add_argument('--out', help='Write results to this CSV path.')
    args = ap.parse_args(argv)

    base = Settings.from_scenario(args.scenario)
    sc = scenarios.get(args.scenario)

    print(f'Scenario: {sc.name}')
    print(f'Question: {sc.question}')
    print(f'Grid {base.cols}x{base.rows} · load {base.load:.2f} of capacity '
          f'({base.estimated_capacity:.2f} cars/s) · {args.seeds} seeds × '
          f'{args.duration:.0f}s\n')

    t0 = time.perf_counter()

    def progress(i, n, axis, v, row):
        print(f'  [{i}/{n}] {axis}={v}  '
              f'throughput={row["throughput_pm"]:.1f}/min  '
              f'delay={row["avg_delay"]:.1f}s', flush=True)

    if args.sweep_load:
        axis, values = 'load', _parse_range(args.sweep_load)
    elif args.sweep_green:
        axis, values = 'green_time', _parse_range(args.sweep_green)
    elif args.sweep_offset:
        axis, values = 'wave_speed', _parse_range(args.sweep_offset)
    else:
        axis = 'scheme'
        values = (list(SCHEMES) if args.schemes == 'all'
                  else args.schemes.split(','))

    rows = sweep(base, axis, values, seeds=args.seeds,
                 duration=args.duration, progress=progress)

    print()
    print(format_table(rows, axis))
    print(f'\n{time.perf_counter() - t0:.1f}s wall clock')

    if args.out:
        print(f'wrote {write_csv(rows, args.out)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
