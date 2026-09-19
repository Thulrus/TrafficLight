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
        left_bay: bool        = False, # dedicated left-turn lane on each arm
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
        # A left-turn bay is an EXTRA lane inboard of the through lanes, so
        # the road is one lane wider on each arm.  Without it, left-turners
        # queue in the same lane as through traffic and block it while they
        # wait for a gap — the biggest source of avoidable delay here.
        #
        # Modelled as a full-length dedicated lane rather than the short bay
        # of a real junction, because there is no lane-changing model: cars
        # choose their lane when they enter the link (see _plan_one_hop), so
        # the lane has to exist for the whole link for them to sit in it.
        self.left_bay = bool(left_bay)
        self.bay = 1 if self.left_bay else 0

        # Approach lanes, innermost first: the bay (when present) then the
        # through lanes.
        ns_ap_off = _offsets(self.ns_lanes + self.bay)
        ew_ap_off = _offsets(self.ew_lanes + self.bay)

        # Through lanes keep ONE offset list shared by the approach, the box
        # and the departure.  Getting this wrong is not cosmetic: if the
        # departure sits at a different offset from the approach lane feeding
        # it, every straight-through car changes lane inside the junction —
        # which is both wrong and exactly what a through lane is not for.
        ns_off = ns_ap_off[self.bay:]
        ew_off = ew_ap_off[self.bay:]

        # ── Approach segments (right-hand directional offsets) ────────────
        # SB (N approach): west of center   x = cx - off
        self.n_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_n_approach_{i}',
                        [(cx - o, top), (cx - o, cy - b)],
                        stop_line_dist=(cy - b) - top)
            for i, o in enumerate(ns_ap_off)
        ]
        # NB (S approach): east of center   x = cx + off
        self.s_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_s_approach_{i}',
                        [(cx + o, bottom), (cx + o, cy + b)],
                        stop_line_dist=bottom - (cy + b))
            for i, o in enumerate(ns_ap_off)
        ]
        # WB (E approach): north of center  y = cy - off
        self.e_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_e_approach_{i}',
                        [(right, cy - o), (cx + b, cy - o)],
                        stop_line_dist=right - (cx + b))
            for i, o in enumerate(ew_ap_off)
        ]
        # EB (W approach): south of center  y = cy + off
        self.w_approaches: list[LaneSegment] = [
            LaneSegment(f'{p}_w_approach_{i}',
                        [(left, cy + o), (cx - b, cy + o)],
                        stop_line_dist=(cx - b) - left)
            for i, o in enumerate(ew_ap_off)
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
        # Through lanes share one offset list end to end, so a straight
        # movement really is straight.
        self.n_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_n_straight_{j}',
                        [(cx - o, cy - b), (cx - o, cy + b)])
            for j, o in enumerate(ns_off)
        ]
        self.s_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_s_straight_{j}',
                        [(cx + o, cy + b), (cx + o, cy - b)])
            for j, o in enumerate(ns_off)
        ]
        self.e_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_e_straight_{j}',
                        [(cx + b, cy - o), (cx - b, cy - o)])
            for j, o in enumerate(ew_off)
        ]
        self.w_straights: list[LaneSegment] = [
            LaneSegment(f'{p}_w_straight_{j}',
                        [(cx - b, cy + o), (cx + b, cy + o)])
            for j, o in enumerate(ew_off)
        ]
        # Backward-compat aliases
        self.n_straight = self.n_straights[0]
        self.s_straight = self.s_straights[0]
        self.e_straight = self.e_straights[0]
        self.w_straight = self.w_straights[0]

        # Shorthand for innermost / outermost lane lateral offsets.
        # Left turns use lane 0 (innermost); right turns use lane n-1 (outermost).
        # Approach side: innermost lane is the bay when there is one.
        nia = ns_ap_off[0];  noa = ns_ap_off[-1]
        eia = ew_ap_off[0];  eoa = ew_ap_off[-1]
        # Departure side keeps the through-lane offsets.
        ni = ns_off[0];  no = ns_off[-1]
        ei = ew_off[0];  eo = ew_off[-1]

        # ── Left-turn arcs (driver's left) ──────────────────────────────
        # Each arc is a 3-point quadratic spline whose control point sits at the
        # intersection of the two tangent lines → smooth 90° corner.
        #
        # n_left: SB (N arm, lane 0, x = cx-ni) → EB (E depart, lane 0, y = cy+ei)
        self.n_left  = LaneSegment(f'{p}_n_left',
            [(cx - nia, cy - b), (cx - nia, cy + ei), (cx + b, cy + ei)])
        # s_left: NB (S arm, lane 0, x = cx+ni) → WB (W depart, lane 0, y = cy-ei)
        self.s_left  = LaneSegment(f'{p}_s_left',
            [(cx + nia, cy + b), (cx + nia, cy - ei), (cx - b, cy - ei)])
        # e_left: WB (E arm, innermost) → SB (S depart, lane 0, x = cx-ni).
        # Facing west, the driver's left is south — and the path must cross
        # the oncoming eastbound lanes, which it does on its final leg.
        self.e_left  = LaneSegment(f'{p}_e_left',
            [(cx + b, cy - eia), (cx - ni, cy - eia), (cx - ni, cy + b)])
        # w_left: EB (W arm, innermost) → NB (N depart, lane 0, x = cx+ni).
        # Facing east, the driver's left is north.
        self.w_left  = LaneSegment(f'{p}_w_left',
            [(cx - b, cy + eia), (cx + ni, cy + eia), (cx + ni, cy - b)])

        # ── Right-turn arcs (driver's right) ─────────────────────────────
        # n_right: SB (N arm, lane n-1, x = cx-no) → WB (W depart, lane n-1, y = cy-eo)
        self.n_right = LaneSegment(f'{p}_n_right',
            [(cx - noa, cy - b), (cx - noa, cy - eo), (cx - b, cy - eo)])
        # s_right: NB (S arm, lane n-1, x = cx+no) → EB (E depart, lane n-1, y = cy+eo)
        self.s_right = LaneSegment(f'{p}_s_right',
            [(cx + noa, cy + b), (cx + noa, cy + eo), (cx + b, cy + eo)])
        # e_right: WB (E arm, outermost) → NB (N depart, lane n-1, x = cx+no).
        # A right turn stays in its own quadrant and crosses nothing.
        self.e_right = LaneSegment(f'{p}_e_right',
            [(cx + b, cy - eoa), (cx + no, cy - eoa), (cx + no, cy - b)])
        # w_right: EB (W arm, outermost) → SB (S depart, lane n-1, x = cx-no)
        self.w_right = LaneSegment(f'{p}_w_right',
            [(cx - b, cy + eoa), (cx - no, cy + eoa), (cx - no, cy + b)])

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
        # Lane discipline.  Without a bay: lane 0 (innermost) may go straight
        # or turn left, lane n-1 may go straight or turn right, and a
        # single-lane arm may do everything.  With a bay: lane 0 is the bay
        # and turns left ONLY — letting through traffic share it would defeat
        # the point of building it.
        def _wire(approaches, straights, left_arc, right_arc):
            n_through = len(straights)
            for i, ap in enumerate(approaches):
                if self.bay and i == 0:
                    ap.successors = [left_arc]
                    continue
                j = i - self.bay
                succs = [straights[j]]
                if not self.bay and j == 0:
                    succs.append(left_arc)
                if j == n_through - 1:
                    succs.append(right_arc)
                ap.successors = succs

        _wire(self.n_approaches, self.n_straights, self.n_left, self.n_right)
        _wire(self.s_approaches, self.s_straights, self.s_left, self.s_right)
        _wire(self.e_approaches, self.e_straights, self.e_left, self.e_right)
        _wire(self.w_approaches, self.w_straights, self.w_left, self.w_right)

        # Straights exit to their matching departure lane.
        for i, seg in enumerate(self.n_straights): seg.successors = [self.s_departs[i]]
        for i, seg in enumerate(self.s_straights): seg.successors = [self.n_departs[i]]
        for i, seg in enumerate(self.e_straights): seg.successors = [self.w_departs[i]]
        for i, seg in enumerate(self.w_straights): seg.successors = [self.e_departs[i]]

        # Each turn arc exits to exactly the one departure lane it geometrically
        # connects to: left turns → innermost lane [0], right turns → outermost [-1].
        self.n_left.successors  = [self.e_departs[0]]
        self.s_left.successors  = [self.w_departs[0]]
        self.e_left.successors  = [self.s_departs[0]]
        self.w_left.successors  = [self.n_departs[0]]
        self.n_right.successors = [self.w_departs[-1]]
        self.s_right.successors = [self.e_departs[-1]]
        self.e_right.successors = [self.n_departs[-1]]
        self.w_right.successors = [self.s_departs[-1]]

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

        # Protected phasing requires a dedicated left-turn lane, and that is
        # exactly what a bay is.  Without one, the left-turn signal and the
        # through signal would have to govern the same piece of road at the
        # same time: through traffic would queue behind left-turners held for
        # their own phase, and the junction would lose most of its capacity.
        #
        # This is the real-world dependency too — a protected left arrow
        # without a turn bay is not a configuration traffic engineers build.
        can_protect = phasing == 'protected_left' and self.left_bay
        self.phasing = 'protected_left' if can_protect else 'permissive'

        if can_protect:
            # Lane 0 of every approach is the bay; it moves onto the
            # left-turn signal group while the through lanes keep the main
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
    # Which movement an (entry arm, exit arm) pair is, from the driver's seat.
    # Facing south your left is east; facing north, west; facing west, south;
    # facing east, north.  The east/west rows were inverted, which swapped
    # left and right for half the network: cars in an east/west turn bay
    # turned right, their protected phase greened the wrong movement, and
    # permissive yielding applied to the movement that has right of way.
    _TURN_OF = {
        ('N', 'S'): 'straight', ('N', 'E'): 'left',  ('N', 'W'): 'right',
        ('S', 'N'): 'straight', ('S', 'W'): 'left',  ('S', 'E'): 'right',
        ('E', 'W'): 'straight', ('E', 'S'): 'left',  ('E', 'N'): 'right',
        ('W', 'E'): 'straight', ('W', 'N'): 'left',  ('W', 'S'): 'right',
    }

    def approaches(self, arm: str) -> list:
        """All approach lanes on *arm*, innermost (the bay, if any) first."""
        return getattr(self, f'{arm.lower()}_approaches')

    def through_approaches(self, arm: str) -> list:
        """Approach lanes that carry through traffic (excludes the bay)."""
        return self.approaches(arm)[self.bay:]

    def lanes_for(self, arm: str, exit_arm: str) -> list[int]:
        """Indices of the approach lanes on *arm* that may take this exit.

        Derived from the wiring rather than restated, so lane discipline is
        defined in exactly one place.
        """
        turn = self._TURN_OF[(arm, exit_arm)]
        aps = self.approaches(arm)
        if turn == 'straight':
            targets = set(map(id, getattr(self, f'{arm.lower()}_straights')))
        else:
            targets = {id(getattr(self, f'{arm.lower()}_{turn}'))}
        return [i for i, ap in enumerate(aps)
                if any(id(sc) in targets for sc in ap.successors)]

    def path_for(self, arm: str, exit_arm: str, lane: int = 0):
        """Return (box_segment, departure_segment) for one movement.

        Used by the route planner and by incident handling, both of which need
        to know which physical segments a given turn actually traverses.
        """
        turn = self._TURN_OF[(arm, exit_arm)]
        low = arm.lower()
        deps = getattr(self, f'{exit_arm.lower()}_departs')
        if turn == 'straight':
            # Approach lane index includes the bay; through arcs do not.
            j = max(0, lane - self.bay)
            straights = getattr(self, f'{low}_straights')
            j = min(j, len(straights) - 1)
            return straights[j], deps[min(j, len(deps) - 1)]
        box = getattr(self, f'{low}_{turn}')
        # Turns always exit to the innermost (left) or outermost (right) lane.
        return box, (deps[0] if turn == 'left' else deps[-1])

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
