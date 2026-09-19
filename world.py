"""world.py — One place that turns settings into a running simulation.

The interactive app, the batch experiment runner and the A/B comparison all
need to build a network from the same description.  Before this existed they
would have each grown their own copy of the setup code and drifted apart,
which is fatal for a tool whose whole purpose is comparing runs: two runs are
only comparable if they were built the same way.

``Settings`` is that description.  ``build_world`` is the only thing that
turns one into a Network.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace, asdict

import capacity
from network import Network
from grid_builder import GridBuilder
from metrics import Recorder
import scenarios


@dataclass
class Settings:
    """Everything needed to reproduce a run exactly."""

    cols: int = 2
    rows: int = 2
    spacing: float = 380.0
    scheme: str = 'fixed'
    phasing: str = 'permissive'
    ns_lanes: int = 1
    ew_lanes: int = 1

    green_time: float = 18.0
    yellow_time: float = 3.0
    clearance: float = 1.5
    min_green: float = 5.0
    max_green: float = 30.0
    gap_time: float = 3.0
    kappa: float = 5.0
    saturation: float = 15.0

    # Offered demand as a fraction of estimated network capacity.  Expressing
    # it this way — rather than as raw cars/second — is what makes the knee
    # findable: 0.9 means "nearly at capacity" on any grid size, any timing.
    load: float = 0.65

    wave_speed: float = 80.0
    keep_box_clear: bool = True
    # Relative demand for left turns against straight-through movements.
    # Raising it is the quickest way to see why protected phasing and
    # left-turn bays exist.
    left_turn_bias: float = 0.25
    # Dedicated left-turn lanes.  True/False applies to the whole grid; a
    # tuple of intersection ids ('i0_0', 'i1_0', ...) enables them only
    # where they are needed, which is the realistic case — you build a turn
    # bay at the junction that has a left-turn problem, not everywhere.
    left_bays: object = False
    seed: int = 1
    scenario: str = 'free_flow'

    edge_multipliers: dict = field(default_factory=dict)
    exit_weights: dict | None = None

    def copy(self, **changes) -> 'Settings':
        return replace(self, **changes)

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def n_spawners(self) -> int:
        """Entry points a grid of this shape will have."""
        return 2 * self.rows * self.ew_lanes + 2 * self.cols * self.ns_lanes

    @property
    def left_share(self) -> float:
        """Fraction of turning demand that is a left turn."""
        straight, right = 1.0, 0.30      # Intersection2.turn_weights defaults
        total = straight + right + self.left_turn_bias
        return self.left_turn_bias / total if total > 0 else 0.0

    @property
    def estimated_capacity(self) -> float:
        """Cars/second this network is expected to be able to serve."""
        protected = self.phasing == 'protected_left'
        n_phases = 4 if protected else 2
        return capacity.estimate_capacity(
            self.n_spawners, green_time=self.green_time,
            yellow_time=self.yellow_time, clearance=self.clearance,
            n_phases=n_phases, left_share=self.left_share,
            protected_left=protected)

    @property
    def spawn_rate(self) -> float:
        """Cars/second for each individual spawner at the current load."""
        if self.n_spawners <= 0:
            return 0.0
        return self.load * self.estimated_capacity / self.n_spawners

    @classmethod
    def from_scenario(cls, key: str) -> 'Settings':
        sc = scenarios.get(key)
        return cls(
            cols=sc.cols, rows=sc.rows, spacing=sc.spacing,
            scheme=sc.scheme, load=sc.load, green_time=sc.green_time,
            ns_lanes=sc.ns_lanes, ew_lanes=sc.ew_lanes,
            wave_speed=sc.wave_speed, scenario=sc.key,
            left_turn_bias=sc.left_turn_bias, left_bays=sc.left_bays,
            edge_multipliers=dict(sc.edge_multipliers),
            exit_weights=dict(sc.exit_weights) if sc.exit_weights else None,
        )


def build_world(settings: Settings) -> tuple[Network, list, list, Recorder]:
    """Construct a network from *settings*.

    Returns (network, grid, spawners, recorder).  The RNG is seeded here so
    that two runs with the same Settings are identical — without that, an A/B
    comparison is measuring seed noise as much as the change being tested.
    """
    random.seed(settings.seed)

    net = Network()
    net.keep_box_clear = settings.keep_box_clear

    builder = GridBuilder(
        cols=settings.cols, rows=settings.rows,
        spacing=settings.spacing, box_half=35.0,
        green_time=settings.green_time,
        yellow_time=settings.yellow_time,
        clearance=settings.clearance,
        scheme=settings.scheme,
        min_green=settings.min_green,
        max_green=settings.max_green,
        gap_time=settings.gap_time,
        ns_lanes=settings.ns_lanes,
        ew_lanes=settings.ew_lanes,
        phasing=settings.phasing,
        left_bays=settings.left_bays,
    )
    grid, spawners = builder.build(
        net,
        origin_x=settings.spacing / 2,
        origin_y=settings.spacing / 2,
        spawn_rate=settings.spawn_rate,
        wave_speed=settings.wave_speed,
    )

    sc = scenarios.get(settings.scenario)
    if settings.edge_multipliers:
        sc_tmp = scenarios.Scenario(key='_', name='_', question='',
                                    edge_multipliers=settings.edge_multipliers)
        sc_tmp.apply_edges(spawners)
    if settings.exit_weights:
        for col in grid:
            for inter in col:
                inter.exit_weights.update(settings.exit_weights)

    for inter in net.intersections.values():
        inter.phase_manager.kappa = settings.kappa
        inter.phase_manager.saturation = settings.saturation
        inter.turn_weights['left'] = settings.left_turn_bias

    net.link_merges()

    recorder = Recorder()
    recorder.bind(net, corridor=main_corridor(grid),
                  corridor_label=corridor_label(grid))
    return net, grid, spawners, recorder


def main_corridor(grid: list) -> list:
    """Ordered segments along the middle west-to-east corridor.

    This is the corridor the space-time diagram watches by default.  A
    west-to-east run through the middle row is where a green wave, if there
    is one, will be most visible.
    """
    if not grid or not grid[0]:
        return []
    row = len(grid[0]) // 2
    segs: list = []
    for c, col in enumerate(grid):
        inter = col[row]
        segs.append(inter.w_approaches[0])
        segs.append(inter.w_straights[0])
        segs.append(inter.e_departs[0])
    return segs


def corridor_label(grid: list) -> str:
    if not grid or not grid[0]:
        return ''
    row = len(grid[0]) // 2
    return f'row {row} · westbound→eastbound · {len(grid)} junctions'
