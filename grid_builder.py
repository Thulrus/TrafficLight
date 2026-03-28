"""grid_builder.py — Constructs a rectangular grid of Intersection2 objects.

Spacing equals 2×arm_length so adjacent departure/approach endpoints meet
at the same world coordinate — no gap segment needed.

Green-wave stagger: col 0 finishes its NS-green phase earliest so EW traffic
sees successive greens from west to east.
"""

from __future__ import annotations
from network import Network
from intersection2 import Intersection2
from spawner import Spawner


class GridBuilder:
    """Builds a cols × rows grid of signalised intersections.

    Parameters
    ----------
    cols, rows    : grid dimensions
    spacing       : world-px between intersection centres (= 2 × arm_length)
    box_half      : crossing box half-width (px)
    green_time    : seconds per green phase
    yellow_time   : yellow transition seconds
    clearance     : all-red clearance seconds
    """

    def __init__(
        self,
        cols: int,
        rows: int,
        spacing: float     = 380.0,
        box_half: float    = 35.0,
        green_time: float  = 18.0,
        yellow_time: float = 3.0,
        clearance: float   = 1.5,
        scheme: str        = 'fixed',
        min_green: float   = 5.0,
        max_green: float   = 0.0,   # 0 → defaults to green_time in PhaseManager
        gap_time: float    = 3.0,
    ):
        self.cols        = cols
        self.rows        = rows
        self.spacing     = spacing
        self.arm_length  = spacing / 2.0
        self.box_half    = box_half
        self.green_time  = green_time
        self.yellow_time = yellow_time
        self.clearance   = clearance
        self.scheme      = scheme
        self.min_green   = min_green
        self.max_green   = max_green
        self.gap_time    = gap_time

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def build(
        self,
        network: Network,
        origin_x: float,
        origin_y: float,
        spawn_rate: float = 0.6,
        wave_speed: float = 80.0,
    ) -> tuple[list[list[Intersection2]], list[Spawner]]:
        """Create intersections, link them, add edge spawners.

        Returns (grid[col][row], spawners).
        """
        wave_delay = self.spacing / wave_speed   # seconds per column

        # ── Create intersections ──────────────────────────────────────
        grid: list[list[Intersection2]] = []
        for c in range(self.cols):
            col: list[Intersection2] = []
            for r in range(self.rows):
                cx = origin_x + c * self.spacing
                cy = origin_y + r * self.spacing
                inter = Intersection2(
                    f'i{c}_{r}', cx, cy,
                    arm_length=self.arm_length,
                    box_half=self.box_half,
                    green_time=self.green_time,
                    yellow_time=self.yellow_time,
                    clearance_time=self.clearance,
                    scheme=self.scheme,
                    min_green=self.min_green,
                    max_green=self.max_green,
                    gap_time=self.gap_time,
                )
                # Green-wave offset: col 0 is farthest into NS-green
                # (will finish first → EW green starts there first).
                offset = (self.cols - 1 - c) * wave_delay
                inter.phase_manager._timer = offset % self.green_time
                inter.register_in(network)
                col.append(inter)
            grid.append(col)

        # ── Link horizontal neighbours ────────────────────────────────
        for c in range(self.cols - 1):
            for r in range(self.rows):
                grid[c][r].e_depart.successors     = [grid[c + 1][r].w_approach]
                grid[c + 1][r].w_depart.successors = [grid[c][r].e_approach]

        # ── Link vertical neighbours ──────────────────────────────────
        for c in range(self.cols):
            for r in range(self.rows - 1):
                grid[c][r].s_depart.successors     = [grid[c][r + 1].n_approach]
                grid[c][r + 1].n_depart.successors = [grid[c][r].s_approach]

        # ── Edge spawners with explicit straight-through routes ───────
        spawners: list[Spawner] = []

        def _add(sp_id: str, entry, segs: list) -> None:
            sp = Spawner(sp_id, entry, spawns_per_second=spawn_rate)
            sp.route_templates = [(segs, 1.0)]
            network.spawners.append(sp)
            spawners.append(sp)

        # W edge → travelling east
        for r in range(self.rows):
            segs: list = []
            for c in range(self.cols):
                segs += [grid[c][r].w_approach, grid[c][r].w_straight, grid[c][r].e_depart]
            _add(f'sp_W{r}', grid[0][r].w_approach, segs)

        # E edge → travelling west
        for r in range(self.rows):
            segs = []
            for c in range(self.cols - 1, -1, -1):
                segs += [grid[c][r].e_approach, grid[c][r].e_straight, grid[c][r].w_depart]
            _add(f'sp_E{r}', grid[self.cols - 1][r].e_approach, segs)

        # N edge → travelling south
        for c in range(self.cols):
            segs = []
            for r in range(self.rows):
                segs += [grid[c][r].n_approach, grid[c][r].n_straight, grid[c][r].s_depart]
            _add(f'sp_N{c}', grid[c][0].n_approach, segs)

        # S edge → travelling north
        for c in range(self.cols):
            segs = []
            for r in range(self.rows - 1, -1, -1):
                segs += [grid[c][r].s_approach, grid[c][r].s_straight, grid[c][r].n_depart]
            _add(f'sp_S{c}', grid[c][self.rows - 1].s_approach, segs)

        return grid, spawners
