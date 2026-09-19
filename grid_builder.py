"""grid_builder.py — Constructs a rectangular grid of Intersection2 objects.

Spacing equals 2×arm_length so adjacent departure/approach endpoints meet
at the same world coordinate — no gap segment needed.

Green-wave stagger: col 0 finishes its NS-green phase earliest so EW traffic
sees successive greens from west to east.
"""

from __future__ import annotations
import math
import random
from network import Network, LaneSegment
from intersection2 import Intersection2
from spawner import Spawner
from car2 import Route

# ---------------------------------------------------------------------------
# Multi-hop stochastic route planner (Stage 8)
# ---------------------------------------------------------------------------

_OPPOSITE  = {'N': 'S', 'S': 'N', 'E': 'W', 'W': 'E'}

# For each entry arm, which exit arm corresponds to a driver's left / right turn.
# Derived from screen-space geometry (y increases downward):
#   left  = clockwise rotation of travel vector
#   right = counter-clockwise rotation of travel vector
_LEFT_EXIT  = {'N': 'E', 'S': 'W', 'E': 'N', 'W': 'S'}
_RIGHT_EXIT = {'N': 'W', 'S': 'E', 'E': 'S', 'W': 'N'}

# (entry_arm, exit_arm) → 'straight' | 'left' | 'right'
_TURN_TYPE: dict[tuple[str, str], str] = {
    ('N', 'S'): 'straight', ('N', 'E'): 'left',  ('N', 'W'): 'right',
    ('S', 'N'): 'straight', ('S', 'W'): 'left',  ('S', 'E'): 'right',
    ('E', 'W'): 'straight', ('E', 'N'): 'left',  ('E', 'S'): 'right',
    ('W', 'E'): 'straight', ('W', 'S'): 'left',  ('W', 'N'): 'right',
}


def _exit_blocked(inter, arm: str, exit_arm: str, lane: int) -> bool:
    """True if the box arc or departure for this move is closed."""
    try:
        box, dep = inter.path_for(arm, exit_arm, lane)
    except (KeyError, IndexError, AttributeError):
        return False
    return bool(getattr(box, 'blocked', False) or getattr(dep, 'blocked', False))


def _plan_one_hop(entry_ap, inter, arm: str, lane: int) -> list:
    """Plan a single intersection traversal.

    Returns ``[entry_ap, box_seg, dep_seg]`` for the chosen move, or ``[]``
    when all weighted exits are zero (car cannot proceed).

    Lane discipline:
      - Lane 0 (innermost) may go straight OR turn left.
      - Lane n-1 (outermost) may go straight OR turn right.
      - Middle lanes: straight only.
      - Single-lane (n==1): all moves allowed.

    Under protected-left phasing lane 0 becomes a *dedicated* turn bay: it
    may only turn left.  Without that, straight traffic sharing lane 0 queues
    behind left-turners holding for their own phase, and the junction loses
    most of its capacity — which is exactly why real protected phasing comes
    with a turn bay rather than being a pure signal-timing change.

    Weights are read from ``inter.exit_weights`` **at call time**, so live
    changes take effect for any car that hasn't yet committed to this hop.
    """
    n_lanes      = inter.ns_lanes if arm in ('N', 'S') else inter.ew_lanes
    straight_arm = _OPPOSITE[arm]
    left_arm     = _LEFT_EXIT[arm]
    right_arm    = _RIGHT_EXIT[arm]

    # Dedicated left-turn bay when lefts are protected and a bay exists.
    protected = (getattr(inter, 'phasing', 'permissive') == 'protected_left'
                 and n_lanes > 1)
    may_go_straight = not (protected and lane == 0)

    possible: dict[str, float] = {}
    for exit_arm, permitted in (
        (straight_arm, may_go_straight),
        (left_arm,     lane == 0),
        (right_arm,    lane == n_lanes - 1),
    ):
        if permitted:
            turn = _TURN_TYPE[(arm, exit_arm)]
            w = (inter.exit_weights.get(exit_arm, 1.0)
                 * inter.turn_weights.get(turn, 1.0))
            if w > 0.0:
                possible[exit_arm] = w

    # Drivers route around a closed lane rather than queueing into it, so an
    # incident redistributes demand instead of simply deadlocking the grid.
    open_exits = {a: w for a, w in possible.items()
                  if not _exit_blocked(inter, arm, a, lane)}
    if open_exits:
        possible = open_exits

    if not possible:
        return []

    total_w = sum(possible.values())
    r = random.random() * total_w
    acc = 0.0
    exit_arm = list(possible.keys())[-1]   # fallback
    for a, w in possible.items():
        acc += w
        if r <= acc:
            exit_arm = a
            break

    turn = _TURN_TYPE[(arm, exit_arm)]
    n_exit_lanes = inter.ns_lanes if exit_arm in ('N', 'S') else inter.ew_lanes

    _straights = {'N': inter.n_straights, 'S': inter.s_straights,
                  'E': inter.e_straights, 'W': inter.w_straights}
    _departs   = {'N': inter.n_departs,   'S': inter.s_departs,
                  'E': inter.e_departs,   'W': inter.w_departs}
    _lefts     = {'N': inter.n_left,  'S': inter.s_left,
                  'E': inter.e_left,  'W': inter.w_left}
    _rights    = {'N': inter.n_right, 'S': inter.s_right,
                  'E': inter.e_right, 'W': inter.w_right}

    if turn == 'straight':
        box_seg = _straights[arm][lane]
        dep_seg = _departs[exit_arm][lane]
    elif turn == 'left':
        box_seg = _lefts[arm]
        dep_seg = _departs[exit_arm][0]
    else:  # right
        box_seg = _rights[arm]
        dep_seg = _departs[exit_arm][n_exit_lanes - 1]

    return [entry_ap, box_seg, dep_seg]


def _make_route_extender(ap_info: dict):
    """Return a shared route-extension callable for all spawners in a grid.

    The returned function is stored on each ``Route.extender``.  It is called
    in ``Route.advance()`` *before* the car steps off its current (last known)
    segment.  This means:

    * When called with an **approach** segment — the car is at the stop line,
      about to enter the box.  The turn choice is made NOW using live
      ``exit_weights``.  Returns ``[box_seg, dep_seg]``.

    * When called with a **departure** segment — the car is leaving the box
      on the far side.  Bridges to the next intersection's approach and
      immediately plans that hop too (also using live weights).
      Returns ``[next_ap, box2, dep2]``.

    Because the choice always happens at the last possible moment, any change
    to ``inter.exit_weights`` takes effect for every car that has not yet
    crossed the stop line of the affected intersection.
    """
    def _extend(seg) -> list:
        if seg.seg_id in ap_info:
            # Approach → plan this intersection's box + departure right now.
            inter, arm, lane = ap_info[seg.seg_id]
            hop = _plan_one_hop(seg, inter, arm, lane)
            # hop = [ap, box, dep]; strip 'ap' (already in the route).
            return hop[1:] if len(hop) > 1 else []
        else:
            # Departure → bridge to the next intersection.
            if not seg.successors:
                return []
            next_ap = seg.successors[0]
            if next_ap.seg_id not in ap_info:
                return []
            inter, arm, lane = ap_info[next_ap.seg_id]
            hop = _plan_one_hop(next_ap, inter, arm, lane)
            return hop if hop else []
    return _extend


def _plan_one_route(entry_ap, ap_info: dict) -> list:
    """Build a complete pre-planned multi-hop route (used by smoke tests).

    Production spawners use ``_plan_one_hop`` + ``Route.extender`` so that
    live exit-weight changes take effect for in-flight cars.
    """
    segs = []
    cur_ap = entry_ap
    while cur_ap is not None and cur_ap.seg_id in ap_info:
        inter, arm, lane = ap_info[cur_ap.seg_id]
        hop = _plan_one_hop(cur_ap, inter, arm, lane)
        if not hop:
            break
        segs.extend(hop)
        cur_ap = hop[-1].successors[0] if hop[-1].successors else None
    return segs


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
        phasing: str       = 'permissive',
    ):
        self.phasing     = phasing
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
                    phasing=self.phasing,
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

        # ── Build approach-segment lookup for multi-hop route planner ──
        # Maps seg_id → (inter, arm, lane_idx) for every approach segment.
        ap_info: dict[str, tuple] = {}
        for _col in grid:
            for _inter in _col:
                for _arm, _attr in (('N', 'n_approaches'), ('S', 's_approaches'),
                                    ('E', 'e_approaches'), ('W', 'w_approaches')):
                    for _li, _ap in enumerate(getattr(_inter, _attr)):
                        ap_info[_ap.seg_id] = (_inter, _arm, _li)

        # ── Edge spawners with lazy one-hop-at-a-time routing ─────────
        # Each car's route starts as a single approach segment.  The extender
        # fires when the car is about to leave the approach (at the stop line),
        # reading live exit_weights at that exact moment.  Any weight change
        # takes effect for every car that hasn't yet reached the stop line.
        spawners: list[Spawner] = []
        _ext = _make_route_extender(ap_info)  # shared by all spawners

        def _make_stub(sp_id: str, approach: LaneSegment) -> LaneSegment:
            """Create a full-spacing entry road leading into an edge approach.

            The stub is a plain segment (no signal, no stop-line) whose end
            point is the approach's start point.  It extends one arm_length
            outward, giving edge spawners the same road length as the road
            between two intersections (spacing = 2 × arm_length total).

            The extender treats the stub identically to a departure segment:
            when the car nears the stub's end it reads the approach, plans
            the full intersection hop, and adds [approach, box, dep] to the
            route.  No changes needed anywhere else.
            """
            ap0 = approach.waypoints[0]   # outer edge of intersection arm
            ap1 = approach.waypoints[1]   # stop-line side
            # Unit vector pointing outward (away from the intersection)
            dx, dy = ap0[0] - ap1[0], ap0[1] - ap1[1]
            dist = math.hypot(dx, dy)
            ux, uy = (dx / dist, dy / dist) if dist > 0 else (1.0, 0.0)
            stub_start = (ap0[0] + self.arm_length * ux,
                          ap0[1] + self.arm_length * uy)
            stub = LaneSegment(f'stub_{sp_id}', [stub_start, ap0])
            stub.successors = [approach]
            network.add_segment(stub)
            return stub

        def _add(sp_id: str, entry) -> None:
            stub = _make_stub(sp_id, entry)
            sp = Spawner(sp_id, stub, spawns_per_second=spawn_rate)
            _s = stub   # capture for closure

            def _factory(s=_s):
                # Start on the stub; extender bridges to approach then plans
                # the intersection hop when the car nears the stub's end.
                r = Route([s])
                r.extender = _ext
                return r

            sp.route_factory = _factory
            network.spawners.append(sp)
            spawners.append(sp)

        # W edge → travelling east
        for r in range(self.rows):
            for lane in range(self.ew_lanes):
                _add(f'sp_W{r}_L{lane}', grid[0][r].w_approaches[lane])

        # E edge → travelling west
        for r in range(self.rows):
            for lane in range(self.ew_lanes):
                _add(f'sp_E{r}_L{lane}', grid[self.cols - 1][r].e_approaches[lane])

        # N edge → travelling south
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                _add(f'sp_N{c}_L{lane}', grid[c][0].n_approaches[lane])

        # S edge → travelling north
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                _add(f'sp_S{c}_L{lane}', grid[c][self.rows - 1].s_approaches[lane])

        return grid, spawners
