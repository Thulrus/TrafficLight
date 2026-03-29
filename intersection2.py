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
    ):
        self.inter_id = inter_id
        self.cx, self.cy = cx, cy
        self.box_half = box_half
        self.ns_lanes = max(1, ns_lanes)
        self.ew_lanes = max(1, ew_lanes)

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

        # ── Left-turn arcs  (driver's left) ─────────────────────────────
        # N(→S) left → E exit
        self.n_left  = LaneSegment(f'{p}_n_left',  [(cx,   cy-b), (cx+b*.6, cy-b*.5), (cx+b,  cy  )])
        # S(→N) left → W exit
        self.s_left  = LaneSegment(f'{p}_s_left',  [(cx,   cy+b), (cx-b*.6, cy+b*.5), (cx-b,  cy  )])
        # E(→W) left → N exit
        self.e_left  = LaneSegment(f'{p}_e_left',  [(cx+b, cy  ), (cx+b*.5, cy-b*.6), (cx,    cy-b)])
        # W(→E) left → S exit
        self.w_left  = LaneSegment(f'{p}_w_left',  [(cx-b, cy  ), (cx-b*.5, cy+b*.6), (cx,    cy+b)])

        # ── Right-turn arcs (driver's right) ─────────────────────────────
        # N(→S) right → W exit
        self.n_right = LaneSegment(f'{p}_n_right', [(cx,   cy-b), (cx-b*.6, cy-b*.5), (cx-b,  cy  )])
        # S(→N) right → E exit
        self.s_right = LaneSegment(f'{p}_s_right', [(cx,   cy+b), (cx+b*.6, cy+b*.5), (cx+b,  cy  )])
        # E(→W) right → S exit
        self.e_right = LaneSegment(f'{p}_e_right', [(cx+b, cy  ), (cx+b*.5, cy+b*.6), (cx,    cy+b)])
        # W(→E) right → N exit
        self.w_right = LaneSegment(f'{p}_w_right', [(cx-b, cy  ), (cx-b*.5, cy-b*.6), (cx,    cy-b)])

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
        # Each approach lane i routes to its matched straight[i] plus shared turns.
        # Turns exit to ALL departure lanes of the target direction.
        for i, ap in enumerate(self.n_approaches):
            ap.successors = [self.n_straights[i], self.n_left, self.n_right]
        for i, ap in enumerate(self.s_approaches):
            ap.successors = [self.s_straights[i], self.s_left, self.s_right]
        for i, ap in enumerate(self.e_approaches):
            ap.successors = [self.e_straights[i], self.e_left, self.e_right]
        for i, ap in enumerate(self.w_approaches):
            ap.successors = [self.w_straights[i], self.w_left, self.w_right]

        # Straights exit to their matching departure lane.
        for i, seg in enumerate(self.n_straights): seg.successors = [self.s_departs[i]]
        for i, seg in enumerate(self.s_straights): seg.successors = [self.n_departs[i]]
        for i, seg in enumerate(self.e_straights): seg.successors = [self.w_departs[i]]
        for i, seg in enumerate(self.w_straights): seg.successors = [self.e_departs[i]]

        # Turns exit to all departure lanes of the target direction.
        self.n_left.successors  = list(self.e_departs)
        self.s_left.successors  = list(self.w_departs)
        self.e_left.successors  = list(self.n_departs)
        self.w_left.successors  = list(self.s_departs)
        self.n_right.successors = list(self.w_departs)
        self.s_right.successors = list(self.e_departs)
        self.e_right.successors = list(self.s_departs)
        self.w_right.successors = list(self.n_departs)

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

        self.phase_manager = PhaseManager(
            signal_groups={'ns': self.ns_signal, 'ew': self.ew_signal},
            phases=[{'ns': 'GREEN', 'ew': 'RED'}, {'ns': 'RED', 'ew': 'GREEN'}],
            green_time=green_time,
            yellow_time=yellow_time,
            clearance_time=clearance_time,
            scheme=scheme,
            min_green=min_green,
            max_green=max_green,
            gap_time=gap_time,
        )

        # ── Conflict zones  (left-turn yields to oncoming straight) ─────
        # seg.conflict_zones  → car BLOCKS on this zone (lower priority)
        # seg.occupancy_zones → car REGISTERS in zone (higher priority)
        zone_r = b * 1.2

        cz_n = ConflictZone(f'{p}_cz_n_left', (cx, cy), zone_r)
        cz_s = ConflictZone(f'{p}_cz_s_left', (cx, cy), zone_r)
        cz_e = ConflictZone(f'{p}_cz_e_left', (cx, cy), zone_r)
        cz_w = ConflictZone(f'{p}_cz_w_left', (cx, cy), zone_r)

        self.n_left.conflict_zones.append(cz_n)
        for seg in self.s_straights: seg.occupancy_zones.append(cz_n)
        self.s_left.conflict_zones.append(cz_s)
        for seg in self.n_straights: seg.occupancy_zones.append(cz_s)
        self.e_left.conflict_zones.append(cz_e)
        for seg in self.w_straights: seg.occupancy_zones.append(cz_e)
        self.w_left.conflict_zones.append(cz_w)
        for seg in self.e_straights: seg.occupancy_zones.append(cz_w)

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

    # ── Per-frame update ─────────────────────────────────────────────────
    def update(self, dt: float) -> None:
        self.phase_manager.update(dt)

    # ── Network registration ─────────────────────────────────────────────
    def register_in(self, network: Network) -> None:
        for seg in self._all_segments:
            network.add_segment(seg)
        network.add_signal_group(self.ns_signal)
        network.add_signal_group(self.ew_signal)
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
