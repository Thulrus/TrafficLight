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
    ns_lanes      : number of approach lanes on N/S arms at every intersection
    ew_lanes      : number of approach lanes on E/W arms at every intersection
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
        ns_lanes: int      = 1,
        ew_lanes: int      = 1,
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
        self.ns_lanes    = max(1, ns_lanes)
        self.ew_lanes    = max(1, ew_lanes)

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
                    ns_lanes=self.ns_lanes,
                    ew_lanes=self.ew_lanes,
                )
                # Green-wave offset: col 0 is farthest into NS-green
                # (will finish first → EW green starts there first).
                offset = (self.cols - 1 - c) * wave_delay
                inter.phase_manager._timer = offset % self.green_time
                inter.register_in(network)
                col.append(inter)
            grid.append(col)

        # ── Link horizontal neighbours (per lane) ──────────────────────
        for c in range(self.cols - 1):
            for r in range(self.rows):
                for i in range(self.ew_lanes):
                    grid[c][r].e_departs[i].successors     = [grid[c + 1][r].w_approaches[i]]
                    grid[c + 1][r].w_departs[i].successors = [grid[c][r].e_approaches[i]]

        # ── Link vertical neighbours (per lane) ────────────────────────
        for c in range(self.cols):
            for r in range(self.rows - 1):
                for i in range(self.ns_lanes):
                    grid[c][r].s_departs[i].successors     = [grid[c][r + 1].n_approaches[i]]
                    grid[c][r + 1].n_departs[i].successors = [grid[c][r].s_approaches[i]]

        # ── Edge spawners with explicit straight-through routes ───────
        # One spawner per (arm edge position × lane index).
        spawners: list[Spawner] = []

        def _add(sp_id: str, entry, segs: list) -> None:
            sp = Spawner(sp_id, entry, spawns_per_second=spawn_rate)
            sp.route_templates = [(segs, 1.0)]
            network.spawners.append(sp)
            spawners.append(sp)

        # W edge → travelling east (EB: y = cy + off_i)
        for r in range(self.rows):
            for lane in range(self.ew_lanes):
                segs: list = []
                for c in range(self.cols):
                    segs += [grid[c][r].w_approaches[lane],
                             grid[c][r].w_straights[lane],
                             grid[c][r].e_departs[lane]]
                _add(f'sp_W{r}_L{lane}', grid[0][r].w_approaches[lane], segs)

        # E edge → travelling west (WB: y = cy - off_i)
        for r in range(self.rows):
            for lane in range(self.ew_lanes):
                segs = []
                for c in range(self.cols - 1, -1, -1):
                    segs += [grid[c][r].e_approaches[lane],
                             grid[c][r].e_straights[lane],
                             grid[c][r].w_departs[lane]]
                _add(f'sp_E{r}_L{lane}', grid[self.cols - 1][r].e_approaches[lane], segs)

        # N edge → travelling south (SB: x = cx - off_i)
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                segs = []
                for r in range(self.rows):
                    segs += [grid[c][r].n_approaches[lane],
                             grid[c][r].n_straights[lane],
                             grid[c][r].s_departs[lane]]
                _add(f'sp_N{c}_L{lane}', grid[c][0].n_approaches[lane], segs)

        # S edge → travelling north (NB: x = cx + off_i)
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                segs = []
                for r in range(self.rows - 1, -1, -1):
                    segs += [grid[c][r].s_approaches[lane],
                             grid[c][r].s_straights[lane],
                             grid[c][r].n_departs[lane]]
                _add(f'sp_S{c}_L{lane}', grid[c][self.rows - 1].s_approaches[lane], segs)

        return grid, spawners
