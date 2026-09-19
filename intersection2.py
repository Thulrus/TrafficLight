"""intersection2.py — Four-way signalised intersection for v2 sim (Stage 3).

Geometry
--------
Each arm:
  approach[i]  — arm_start → stop_line, one per lane, directionally offset
  straight[i]  — box transit, one per lane, same lateral offset as approach
  departure[i] — box_edge → arm_end, one per lane, continuous with straight
  left_turn    — single arc, yields to oncoming; exits to all departure lanes
  right_turn   — single arc, no yield; exits to all departure lanes

Directional offsets (right-hand traffic):
  NS road: SB lanes (N approach/N straight/S depart) west of center (cx - ...)
           NB lanes (S approach/S straight/N depart) east of center (cx + ...)
  EW road: WB lanes (E approach/E straight/W depart) north of center (cy - ...)
           EB lanes (W approach/W straight/E depart) south of center (cy + ...)
  Offset for lane i = LANE_W*(i + 0.5), so lanes are centred on their side.

Signal phases:  Phase 0 NS green | Phase 1 EW green
Conflict zones: left turns yield to oncoming straight via occupancy_zones.

Multi-lane (Stage 6):
  ns_lanes / ew_lanes > 1 creates parallel approach segments laterally offset
  by LANE_W px.  Lane 0 is leftmost, lane n-1 is rightmost from driver's POV.
  All lanes share the same box turn/straight segments.
"""

from __future__ import annotations
from network import LaneSegment, SignalGroup, ConflictZone, Network
from phases2 import PhaseManager

LANE_W = 13   # lateral spacing between parallel lanes (world px)


def _offsets(n: int) -> list[float]:
    """Return n offsets for one side: LANE_W/2, 3*LANE_W/2, .... innermost first."""
    return [LANE_W * (i + 0.5) for i in range(n)]


class Intersection2:
    """Four-arm signalised crossing with straight, left-turn, and right-turn paths."""

    def __init__(
        self,
        inter_id: str,
        cx: float,
        cy: float,
        arm_length: float     = 350.0,
        box_half: float       = 40.0,
        green_time: float     = 25.0,
        yellow_time: float    = 3.0,
        clearance_time: float = 1.5,
        scheme: str           = 'fixed',
        min_green: float      = 5.0,
        max_green: float      = 0.0,   # 0 → defaults to green_time inside PhaseManager
        gap_time: float       = 3.0,
        ns_lanes: int         = 1,
        ew_lanes: int         = 1,
        kappa: float          = 5.0,   # sotl threshold
        saturation: float     = 15.0,  # demand_responsive saturation
        phasing: str          = 'permissive',  # 'permissive' | 'protected_left'
        offset: float         = 0.0,   # coordination offset, seconds
    ):
        self.inter_id = inter_id
        self.cx, self.cy = cx, cy
        self.box_half = box_half
        self.phasing = phasing
        self.ns_lanes = max(1, ns_lanes)
        self.ew_lanes = max(1, ew_lanes)
        # Per-intersection exit desirability (used by multi-hop route planner).
        # Keys are arm names 'N'/'S'/'E'/'W'.  Higher weight = more cars want
        # to leave via that arm.  U-turns are always excluded by the planner.
        self.exit_weights: dict[str, float] = {'N': 1.0, 'S': 1.0, 'E': 1.0, 'W': 1.0}
        # Relative demand for each *movement*, independent of which arm it
        # leads to.  Weighting exits alone cannot express this: the arm that
        # is a left turn for northbound traffic is a right turn for
        # southbound, so a per-arm weight moves both together.
        #
        # Defaults approximate ordinary urban turning proportions — roughly
        # 65% straight, 19% right, 16% left.  Equal weights would put a third
        # of all traffic into left turns, which is far above anything real
        # and, now that unprotected lefts must wait for a gap, dominates the
        # behaviour of the whole network.
        self.turn_weights: dict[str, float] = {
            'straight': 1.0, 'left': 0.25, 'right': 0.30,
        }

        b, p = box_half, inter_id
        top, bottom = cy - arm_length, cy + arm_length
        left, right  = cx - arm_length, cx + arm_length
        ns_off = _offsets(self.ns_lanes)
        ew_off = _offsets(self.ew_lanes)

        # ── Approach segments (right-hand directional offsets) ────────────
        # SB (N approach): west of center   x = cx - off
        self.n_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_n_approach_{i}',
                        [(cx - o, top), (cx - o, cy - b)],
                        stop_line_dist=(cy - b) - top)
            for i, o in enumerate(ns_off)
        ]
        # NB (S approach): east of center   x = cx + off
        self.s_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_s_approach_{i}',
                        [(cx + o, bottom), (cx + o, cy + b)],
                        stop_line_dist=bottom - (cy + b))
            for i, o in enumerate(ns_off)
        ]
        # WB (E approach): north of center  y = cy - off
        self.e_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_e_approach_{i}',
                        [(right, cy - o), (cx + b, cy - o)],
                        stop_line_dist=right - (cx + b))
            for i, o in enumerate(ew_off)
        ]
        # EB (W approach): south of center  y = cy + off
        self.w_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_w_approach_{i}',
                        [(left, cy + o), (cx - b, cy + o)],
                        stop_line_dist=(cx - b) - left)
            for i, o in enumerate(ew_off)
        ]
        self.n_approach = self.n_approaches[0]
        self.s_approach = self.s_approaches[0]
        self.e_approach = self.e_approaches[0]
        self.w_approach = self.w_approaches[0]

        # ── Per-lane departure segments (continuous with their approach) ──
        # S depart (SB, exiting south): x = cx - off  (matches N approach)
        self.s_departs: list[LaneSegment] = [
            LaneSegment(f'{p}_s_depart_{i}',
                        [(cx - o, cy + b), (cx - o, bottom)])
            for i, o in enumerate(ns_off)
        ]
        # N depart (NB, exiting north): x = cx + off  (matches S approach)
        self.n_departs: list[LaneSegment] = [
            LaneSegment(f'{p}_n_depart_{i}',
                        [(cx + o, cy - b), (cx + o, top)])
            for i, o in enumerate(ns_off)
        ]
        # W depart (WB, exiting west): y = cy - off  (matches E approach)
        self.w_departs: list[LaneSegment] = [
            LaneSegment(f'{p}_w_depart_{i}',
                        [(cx - b, cy - o), (left, cy - o)])
            for i, o in enumerate(ew_off)
        ]
        # E depart (EB, exiting east): y = cy + off  (matches W approach)
        self.e_departs: list[LaneSegment] = [
            LaneSegment(f'{p}_e_depart_{i}',
                        [(cx + b, cy + o), (right, cy + o)])
            for i, o in enumerate(ew_off)
        ]
        self.s_depart = self.s_departs[0]
        self.n_depart = self.n_departs[0]
        self.w_depart = self.w_departs[0]
        self.e_depart = self.e_departs[0]

        # ── Box straight segments (per lane, maintain directional offsets) ────
        self.n_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_n_straight_{i}', [(cx - o, cy - b), (cx - o, cy + b)])
            for i, o in enumerate(ns_off)
        ]
        self.s_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_s_straight_{i}', [(cx + o, cy + b), (cx + o, cy - b)])
            for i, o in enumerate(ns_off)
        ]
        self.e_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_e_straight_{i}', [(cx + b, cy - o), (cx - b, cy - o)])
            for i, o in enumerate(ew_off)
        ]
        self.w_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_w_straight_{i}', [(cx - b, cy + o), (cx + b, cy + o)])
            for i, o in enumerate(ew_off)
        ]
        # Backward-compat aliases
        self.n_straight = self.n_straights[0]
        self.s_straight = self.s_straights[0]
        self.e_straight = self.e_straights[0]
        self.w_straight = self.w_straights[0]

        # Shorthand for innermost / outermost lane lateral offsets.
        # Left turns use lane 0 (innermost); right turns use lane n-1 (outermost).
        ni = ns_off[0];  no = ns_off[-1]   # NS inner / outer offset
        ei = ew_off[0];  eo = ew_off[-1]   # EW inner / outer offset

        # ── Left-turn arcs (driver's left) ──────────────────────────────
        # Each arc is a 3-point quadratic spline whose control point sits at the
        # intersection of the two tangent lines → smooth 90° corner.
        #
        # n_left: SB (N arm, lane 0, x = cx-ni) → EB (E depart, lane 0, y = cy+ei)
        self.n_left  = LaneSegment(f'{p}_n_left',
            [(cx - ni, cy - b), (cx - ni, cy + ei), (cx + b, cy + ei)])
        # s_left: NB (S arm, lane 0, x = cx+ni) → WB (W depart, lane 0, y = cy-ei)
        self.s_left  = LaneSegment(f'{p}_s_left',
            [(cx + ni, cy + b), (cx + ni, cy - ei), (cx - b, cy - ei)])
        # e_left: WB (E arm, lane 0, y = cy-ei) → NB (N depart, lane 0, x = cx+ni)
        self.e_left  = LaneSegment(f'{p}_e_left',
            [(cx + b, cy - ei), (cx + ni, cy - ei), (cx + ni, cy - b)])
        # w_left: EB (W arm, lane 0, y = cy+ei) → SB (S depart, lane 0, x = cx-ni)
        self.w_left  = LaneSegment(f'{p}_w_left',
            [(cx - b, cy + ei), (cx - ni, cy + ei), (cx - ni, cy + b)])

        # ── Right-turn arcs (driver's right) ─────────────────────────────
        # n_right: SB (N arm, lane n-1, x = cx-no) → WB (W depart, lane n-1, y = cy-eo)
        self.n_right = LaneSegment(f'{p}_n_right',
            [(cx - no, cy - b), (cx - no, cy - eo), (cx - b, cy - eo)])
        # s_right: NB (S arm, lane n-1, x = cx+no) → EB (E depart, lane n-1, y = cy+eo)
        self.s_right = LaneSegment(f'{p}_s_right',
            [(cx + no, cy + b), (cx + no, cy + eo), (cx + b, cy + eo)])
        # e_right: WB (E arm, lane n-1, y = cy-eo) → SB (S depart, lane n-1, x = cx-no)
        self.e_right = LaneSegment(f'{p}_e_right',
            [(cx + b, cy - eo), (cx - no, cy - eo), (cx - no, cy + b)])
        # w_right: EB (W arm, lane n-1, y = cy+eo) → NB (N depart, lane n-1, x = cx+no)
        self.w_right = LaneSegment(f'{p}_w_right',
            [(cx - b, cy + eo), (cx + no, cy + eo), (cx + no, cy - b)])

        # ── Colour hints ─────────────────────────────────────────────────
        for seg in (*self.n_approaches, *self.s_approaches,
                    *self.n_straights, *self.s_straights,
                    *self.n_departs, *self.s_departs):
            seg.color_tag = 'NS'
        for seg in (*self.e_approaches, *self.w_approaches,
                    *self.e_straights, *self.w_straights,
                    *self.e_departs, *self.w_departs):
            seg.color_tag = 'EW'
        for seg in (self.n_left, self.s_left, self.e_left, self.w_left,
                    self.n_right, self.s_right, self.e_right, self.w_right):
            seg.color_tag = 'turn'

        # ── Successor links ──────────────────────────────────────────────
        # Lane discipline: only the innermost approach lane (0) feeds the left-turn
        # arc; only the outermost (n-1) feeds the right-turn arc; all lanes go
        # straight.  For single-lane arms lane 0 == lane n-1 so all moves apply.
        n = self.ns_lanes
        for i, ap in enumerate(self.n_approaches):
            succs = [self.n_straights[i]]
            if i == 0:     succs.append(self.n_left)
            if i == n - 1: succs.append(self.n_right)
            ap.successors = succs
        for i, ap in enumerate(self.s_approaches):
            succs = [self.s_straights[i]]
            if i == 0:     succs.append(self.s_left)
            if i == n - 1: succs.append(self.s_right)
            ap.successors = succs
        m = self.ew_lanes
        for i, ap in enumerate(self.e_approaches):
            succs = [self.e_straights[i]]
            if i == 0:     succs.append(self.e_left)
            if i == m - 1: succs.append(self.e_right)
            ap.successors = succs
        for i, ap in enumerate(self.w_approaches):
            succs = [self.w_straights[i]]
            if i == 0:     succs.append(self.w_left)
            if i == m - 1: succs.append(self.w_right)
            ap.successors = succs

        # Straights exit to their matching departure lane.
        for i, seg in enumerate(self.n_straights): seg.successors = [self.s_departs[i]]
        for i, seg in enumerate(self.s_straights): seg.successors = [self.n_departs[i]]
        for i, seg in enumerate(self.e_straights): seg.successors = [self.w_departs[i]]
        for i, seg in enumerate(self.w_straights): seg.successors = [self.e_departs[i]]

        # Each turn arc exits to exactly the one departure lane it geometrically
        # connects to: left turns → innermost lane [0], right turns → outermost [-1].
        self.n_left.successors  = [self.e_departs[0]]
        self.s_left.successors  = [self.w_departs[0]]
        self.e_left.successors  = [self.n_departs[0]]
        self.w_left.successors  = [self.s_departs[0]]
        self.n_right.successors = [self.w_departs[-1]]
        self.s_right.successors = [self.e_departs[-1]]
        self.e_right.successors = [self.s_departs[-1]]
        self.w_right.successors = [self.n_departs[-1]]

        # ── Signal groups ────────────────────────────────────────────────
        self.ns_signal = SignalGroup(f'{p}_ns')
        for ap in self.n_approaches:
            self.ns_signal.attach(ap)
        for ap in self.s_approaches:
            self.ns_signal.attach(ap)

        self.ew_signal = SignalGroup(f'{p}_ew')
        for ap in self.e_approaches:
            self.ew_signal.attach(ap)
        for ap in self.w_approaches:
            self.ew_signal.attach(ap)

        # ── Protected left-turn signals (4-phase phasing) ────────────────
        # With permissive phasing a left turn shares its approach's signal and
        # yields to oncoming traffic through a conflict zone.  With protected
        # phasing the left-turn arcs get their own signal group and their own
        # phase, so lefts never conflict — but every movement waits longer,
        # because the cycle now has four phases to get through instead of two.
        # Which trade wins depends entirely on how much left-turn demand there
        # is, which is exactly the kind of thing worth being able to try.
        self.ns_left_signal = SignalGroup(f'{p}_ns_left')
        self.ew_left_signal = SignalGroup(f'{p}_ew_left')

        # Protected phasing needs a dedicated turn bay, so it requires at
        # least two lanes per direction.  With a single lane the left-turn
        # signal and the through signal would have to govern the same piece
        # of road at the same time, and the junction loses ~95% of its
        # capacity as through traffic queues behind held left-turners.
        can_protect = phasing == 'protected_left' and (self.ns_lanes > 1
                                                       and self.ew_lanes > 1)
        self.phasing = 'protected_left' if can_protect else 'permissive'

        if can_protect:
            # Lane 0 of every approach becomes the turn bay and moves onto the
            # left-turn signal group; the remaining lanes keep the through
            # signal.  Without splitting the approach this way the left phase
            # would hold its own traffic at a red approach and never serve it.
            for group, aps, arcs in (
                (self.ns_left_signal,
                 (self.n_approaches[0], self.s_approaches[0]),
                 (self.n_left, self.s_left)),
                (self.ew_left_signal,
                 (self.e_approaches[0], self.w_approaches[0]),
                 (self.e_left, self.w_left)),
            ):
                for ap in aps:
                    if ap in self.ns_signal.segments:
                        self.ns_signal.segments.remove(ap)
                    if ap in self.ew_signal.segments:
                        self.ew_signal.segments.remove(ap)
                    group.attach(ap)
                for arc in arcs:
                    group.attach(arc)
                    arc.stop_line_dist = 0.0

        if can_protect:
            sig_groups = {'ns': self.ns_signal, 'ew': self.ew_signal,
                          'nsl': self.ns_left_signal,
                          'ewl': self.ew_left_signal}
            phase_list = [
                {'ns': 'GREEN', 'ew': 'RED', 'nsl': 'RED',   'ewl': 'RED'},
                {'ns': 'RED',   'ew': 'RED', 'nsl': 'GREEN', 'ewl': 'RED'},
                {'ns': 'RED',   'ew': 'GREEN', 'nsl': 'RED', 'ewl': 'RED'},
                {'ns': 'RED',   'ew': 'RED', 'nsl': 'RED', 'ewl': 'GREEN'},
            ]
            dep_segs = [
                [*self.n_departs, *self.s_departs],
                [*self.e_departs, *self.w_departs],
                [*self.e_departs, *self.w_departs],
                [*self.n_departs, *self.s_departs],
            ]
        else:
            # Permissive: left arcs are unsignalised and yield via conflict zones.
            for seg in (self.n_left, self.s_left, self.e_left, self.w_left):
                seg.stop_line_dist = None
                seg.signal_group = None
            sig_groups = {'ns': self.ns_signal, 'ew': self.ew_signal}
            phase_list = [{'ns': 'GREEN', 'ew': 'RED'},
                          {'ns': 'RED', 'ew': 'GREEN'}]
            dep_segs = [
                [*self.n_departs, *self.s_departs],
                [*self.e_departs, *self.w_departs],
            ]

        self.phase_manager = PhaseManager(
            signal_groups=sig_groups,
            phases=phase_list,
            offset=offset,
            green_time=green_time,
            yellow_time=yellow_time,
            clearance_time=clearance_time,
            scheme=scheme,
            min_green=min_green,
            max_green=max_green,
            gap_time=gap_time,
            kappa=kappa,
            saturation=saturation,
            departure_segs=dep_segs,
        )

        # ── Conflict zones  (left-turn yields to oncoming straight) ─────
        # seg.conflict_zones  → car BLOCKS on this zone (lower priority)
        # seg.occupancy_zones → car REGISTERS in zone (higher priority)
        zone_r = b * 1.2

        cz_n = ConflictZone(f'{p}_cz_n_left', (cx, cy), zone_r)
        cz_s = ConflictZone(f'{p}_cz_s_left', (cx, cy), zone_r)
        cz_e = ConflictZone(f'{p}_cz_e_left', (cx, cy), zone_r)
        cz_w = ConflictZone(f'{p}_cz_w_left', (cx, cy), zone_r)

        # A left turn from one arm yields to the straight-through movement
        # from the opposite arm.  Two registrations per pair:
        #   occupancy_zones  — the priority movement marks the zone occupied
        #                      while it is physically inside it
        #   priority_lanes   — the priority movement's *approach*, so the
        #                      turning driver can see what is coming and
        #                      accept or reject the gap rather than only
        #                      reacting to what has already arrived
        for turn_seg, cz, opp in (
            (self.n_left, cz_n, 's'),
            (self.s_left, cz_s, 'n'),
            (self.e_left, cz_e, 'w'),
            (self.w_left, cz_w, 'e'),
        ):
            turn_seg.conflict_zones.append(cz)
            for seg in getattr(self, f'{opp}_straights'):
                seg.occupancy_zones.append(cz)
                cz.add_priority_lane(seg, 0.0)
            # Approaches end at the stop line; the zone centre is one box
            # half-width beyond that.
            for seg in getattr(self, f'{opp}_approaches'):
                cz.add_priority_lane(seg, b)

        self._conflict_zones = [cz_n, cz_s, cz_e, cz_w]

        self._all_segments: list[LaneSegment] = [
            *self.n_approaches, *self.s_approaches,
            *self.e_approaches, *self.w_approaches,
            *self.n_straights,  *self.s_straights,
            *self.e_straights,  *self.w_straights,
            self.n_left,  self.s_left,  self.e_left,  self.w_left,
            self.n_right, self.s_right, self.e_right, self.w_right,
            *self.n_departs, *self.s_departs,
            *self.e_departs, *self.w_departs,
        ]

    # ── Movement lookup ──────────────────────────────────────────────────
    _TURN_OF = {
        ('N', 'S'): 'straight', ('N', 'E'): 'left',  ('N', 'W'): 'right',
        ('S', 'N'): 'straight', ('S', 'W'): 'left',  ('S', 'E'): 'right',
        ('E', 'W'): 'straight', ('E', 'N'): 'left',  ('E', 'S'): 'right',
        ('W', 'E'): 'straight', ('W', 'S'): 'left',  ('W', 'N'): 'right',
    }

    def path_for(self, arm: str, exit_arm: str, lane: int = 0):
        """Return (box_segment, departure_segment) for one movement.

        Used by the route planner and by incident handling, both of which need
        to know which physical segments a given turn actually traverses.
        """
        turn = self._TURN_OF[(arm, exit_arm)]
        low = arm.lower()
        if turn == 'straight':
            box = getattr(self, f'{low}_straights')[lane]
        else:
            box = getattr(self, f'{low}_{turn}')
        deps = getattr(self, f'{exit_arm.lower()}_departs')
        return box, deps[min(lane, len(deps) - 1)]

    # ── Per-frame update ─────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        self.phase_manager.update(dt)

    # ── Network registration ─────────────────────────────────────────────
    def register_in(self, network: Network) -> None:
        for seg in self._all_segments:
            network.add_segment(seg)
        network.add_signal_group(self.ns_signal)
        network.add_signal_group(self.ew_signal)
        if self.phasing == 'protected_left':
            network.add_signal_group(self.ns_left_signal)
            network.add_signal_group(self.ew_left_signal)
        for cz in self._conflict_zones:
            network.add_conflict_zone(cz)
        network.intersections[self.inter_id] = self
        # Wire cars_ref so adaptive/actuated can measure live demand.
        self.phase_manager.cars_ref = network.cars

    # ── Route templates ───────────────────────────────────────────────────
    def iter_spawner_templates(
        self,
        straight_frac: float = 0.60,
        left_frac: float     = 0.20,
    ) -> list[tuple]:
        """Return [(spawner_id, approach, route_templates), ...] for all arm-lanes."""
        right_frac = max(0.0, 1.0 - straight_frac - left_frac)
        p = self.inter_id
        results = []
        for i, ap in enumerate(self.n_approaches):
            results.append((f'{p}_N_{i}', ap, [
                ([ap, self.n_straights[i], self.s_departs[i]], straight_frac),
                ([ap, self.n_left,         self.e_departs[0]], left_frac),
                ([ap, self.n_right,        self.w_departs[0]], right_frac),
            ]))
        for i, ap in enumerate(self.s_approaches):
            results.append((f'{p}_S_{i}', ap, [
                ([ap, self.s_straights[i], self.n_departs[i]], straight_frac),
                ([ap, self.s_left,         self.w_departs[0]], left_frac),
                ([ap, self.s_right,        self.e_departs[0]], right_frac),
            ]))
        for i, ap in enumerate(self.e_approaches):
            results.append((f'{p}_E_{i}', ap, [
                ([ap, self.e_straights[i], self.w_departs[i]], straight_frac),
                ([ap, self.e_left,         self.n_departs[0]], left_frac),
                ([ap, self.e_right,        self.s_departs[0]], right_frac),
            ]))
        for i, ap in enumerate(self.w_approaches):
            results.append((f'{p}_W_{i}', ap, [
                ([ap, self.w_straights[i], self.e_departs[i]], straight_frac),
                ([ap, self.w_left,         self.s_departs[0]], left_frac),
                ([ap, self.w_right,        self.n_departs[0]], right_frac),
            ]))
        return results

    # ── Backward-compat (Stage 2 callers use sp.departure) ───────────────
    @property
    def spawner_config(self) -> list[tuple]:
        p = self.inter_id
        return [
            (f'{p}_N', self.n_approaches[0], self.s_depart),
            (f'{p}_S', self.s_approaches[0], self.n_depart),
            (f'{p}_E', self.e_approaches[0], self.w_depart),
            (f'{p}_W', self.w_approaches[0], self.e_depart),
        ]

    def __repr__(self) -> str:
        return f'Intersection2({self.inter_id!r}, center=({self.cx:.0f},{self.cy:.0f}))'
