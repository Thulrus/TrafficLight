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

# For each entry arm, which exit arm is the driver's left / right turn.
# An arm is named for where traffic comes FROM, so the N arm carries
# southbound traffic.  Facing south your left is east; facing north, west;
# facing west, south; facing east, north.
#
# The east/west entries used to be inverted.  The tell is that a left turn
# must cross the oncoming stream and a right turn must not — see
# tests/test_simulation.py::test_left_turns_cross_oncoming_traffic.
_LEFT_EXIT  = {'N': 'E', 'S': 'W', 'E': 'S', 'W': 'N'}
_RIGHT_EXIT = {'N': 'W', 'S': 'E', 'E': 'N', 'W': 'S'}

# (entry_arm, exit_arm) → 'straight' | 'left' | 'right'
_TURN_TYPE: dict[tuple[str, str], str] = {
    ('N', 'S'): 'straight', ('N', 'E'): 'left',  ('N', 'W'): 'right',
    ('S', 'N'): 'straight', ('S', 'W'): 'left',  ('S', 'E'): 'right',
    ('E', 'W'): 'straight', ('E', 'S'): 'left',  ('E', 'N'): 'right',
    ('W', 'E'): 'straight', ('W', 'N'): 'left',  ('W', 'S'): 'right',
}


def _exit_blocked(inter, arm: str, exit_arm: str, lane: int) -> bool:
    """True if the box arc or departure for this move is closed."""
    try:
        box, dep = inter.path_for(arm, exit_arm, lane)
    except (KeyError, IndexError, AttributeError):
        return False
    return bool(getattr(box, 'blocked', False) or getattr(dep, 'blocked', False))


def _plan_one_hop(inter, arm: str, lane: int | None = None,
                  network=None) -> list:
    """Plan a single intersection traversal.

    Returns ``[approach_seg, box_seg, dep_seg]`` for the chosen move, or
    ``[]`` when every weighted exit is closed.

    ``lane`` is the approach lane the car is already committed to.  Pass
    ``None`` when it has not yet entered the approach — then the movement is
    chosen first and the lane is chosen to serve it.

    That ordering is the whole point.  Previously the lane was fixed at spawn
    and carried through every hop, so a car in the wrong lane could never
    turn left anywhere, ever — which makes a dedicated turn lane useless,
    because nothing can get into it.  Cars now pick their lane on entering
    each link, which is a coarse stand-in for lane changing: the choice is
    made once, at the link boundary, rather than continuously.

    Among lanes that serve the chosen movement the least occupied wins, so
    traffic spreads across parallel lanes instead of stacking into one.

    Weights are read from ``inter.exit_weights`` and ``inter.turn_weights``
    at call time, so live changes take effect for any car that has not yet
    committed to this hop.
    """
    straight_arm = _OPPOSITE[arm]
    left_arm     = _LEFT_EXIT[arm]
    right_arm    = _RIGHT_EXIT[arm]

    possible: dict[str, float] = {}
    for exit_arm in (straight_arm, left_arm, right_arm):
        lanes = inter.lanes_for(arm, exit_arm)
        if not lanes:
            continue
        if lane is not None and lane not in lanes:
            continue
        turn = _TURN_TYPE[(arm, exit_arm)]
        w = (inter.exit_weights.get(exit_arm, 1.0)
             * inter.turn_weights.get(turn, 1.0))
        if w > 0.0:
            possible[exit_arm] = w

    # Drivers route around a closed lane rather than queueing into it, so an
    # incident redistributes demand instead of simply deadlocking the grid.
    open_exits = {a: w for a, w in possible.items()
                  if not _exit_blocked(inter, arm, a, lane or 0)}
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

    aps = inter.approaches(arm)
    if lane is None:
        choices = inter.lanes_for(arm, exit_arm) or [0]
        lane = _least_occupied(aps, choices, network)

    box, dep = inter.path_for(arm, exit_arm, lane)
    return [aps[lane], box, dep]


def _least_occupied(approaches, lane_indices: list[int], network) -> int:
    """Pick the emptiest of the candidate lanes, breaking ties randomly."""
    if len(lane_indices) == 1 or network is None:
        return random.choice(lane_indices)
    best: list[int] = []
    best_n = None
    for i in lane_indices:
        entry = network.seg_index.get(id(approaches[i]))
        n = len(entry[2]) if entry else 0
        if best_n is None or n < best_n:
            best_n, best = n, [i]
        elif n == best_n:
            best.append(i)
    return random.choice(best)


def _make_route_extender(ap_info: dict, network=None):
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
            # Approach → the lane is already committed; plan the movement.
            inter, arm, lane = ap_info[seg.seg_id]
            hop = _plan_one_hop(inter, arm, lane, network)
            # hop = [ap, box, dep]; strip 'ap' (already in the route).
            return hop[1:] if len(hop) > 1 else []
        # Departure or entry stub → bridge to the next intersection, and pick
        # the approach lane that serves the movement we are about to make.
        if not seg.successors:
            return []
        next_ap = seg.successors[0]
        if next_ap.seg_id not in ap_info:
            return []
        inter, arm, _lane = ap_info[next_ap.seg_id]
        return _plan_one_hop(inter, arm, None, network)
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
        hop = _plan_one_hop(inter, arm, lane)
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
        left_bays: object  = False,
    ):
        # ``left_bays`` is either a bool (all intersections) or a collection
        # of intersection ids.  Turn bays are worth enabling where left-turn
        # demand is heavy, which is rarely the whole network.
        self.left_bays   = left_bays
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

    def left_bay_for(self, inter_id: str) -> bool:
        """Whether this intersection gets dedicated left-turn lanes."""
        if isinstance(self.left_bays, bool):
            return self.left_bays
        return inter_id in (self.left_bays or ())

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
                    left_bay=self.left_bay_for(f'i{c}_{r}'),
                )
                # Green-wave offset: col 0 is farthest into NS-green
                # (will finish first → EW green starts there first).
                offset = (self.cols - 1 - c) * wave_delay
                inter.phase_manager._timer = offset % self.green_time
                inter.register_in(network)
                col.append(inter)
            grid.append(col)

        # ── Link neighbours, through lane to through lane ──────────────
        # A departure lane must feed the next junction's *through* approach
        # lane of the same index.  Indexing the raw approach list instead
        # sends departure 0 into the left-turn bay, because the bay occupies
        # index 0 — which puts through traffic in the turn lane and leaves
        # the geometry 13 px out of line at every link.
        for c in range(self.cols - 1):
            for r in range(self.rows):
                a, bn = grid[c][r], grid[c + 1][r]
                for i in range(self.ew_lanes):
                    a.e_departs[i].successors = [bn.through_approaches('W')[i]]
                    bn.w_departs[i].successors = [a.through_approaches('E')[i]]

        for c in range(self.cols):
            for r in range(self.rows - 1):
                a, bn = grid[c][r], grid[c][r + 1]
                for i in range(self.ns_lanes):
                    a.s_departs[i].successors = [bn.through_approaches('N')[i]]
                    bn.n_departs[i].successors = [a.through_approaches('S')[i]]

        # Where a junction with bays meets one without, the road changes
        # width and the two lane centres do not line up.  Taper the departure
        # into its successor over the length of the link rather than leaving
        # a step.
        #
        # Deliberately restricted to links BETWEEN junctions.  Applying it to
        # everything, including the turn arcs inside a box, silently drags any
        # mismatched endpoint onto its successor — which repairs the picture
        # while leaving the underlying geometry wrong, and hid a swapped
        # left/right turn from the tests that should have caught it.
        for col in grid:
            for inter in col:
                for dep in (*inter.n_departs, *inter.s_departs,
                            *inter.e_departs, *inter.w_departs):
                    for succ in dep.successors:
                        if dep.waypoints[-1] != succ.waypoints[0]:
                            dep.retarget_end(succ.waypoints[0])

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
        _ext = _make_route_extender(ap_info, network)  # shared by all spawners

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
                _add(f'sp_W{r}_L{lane}', grid[0][r].through_approaches('W')[lane])

        # E edge → travelling west
        for r in range(self.rows):
            for lane in range(self.ew_lanes):
                _add(f'sp_E{r}_L{lane}', grid[self.cols - 1][r].through_approaches('E')[lane])

        # N edge → travelling south
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                _add(f'sp_N{c}_L{lane}', grid[c][0].through_approaches('N')[lane])

        # S edge → travelling north
        for c in range(self.cols):
            for lane in range(self.ns_lanes):
                _add(f'sp_S{c}_L{lane}', grid[c][self.rows - 1].through_approaches('S')[lane])

        return grid, spawners
