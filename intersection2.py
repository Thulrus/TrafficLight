"""intersection2.py — Four-way signalised intersection for v2 sim (Stage 3).

Geometry
--------
Each arm:
  approach   — arm_start → stop_line  (stop_line_dist == segment length)
  straight   — near_box_edge → far_box_edge
  left_turn  — near_box_edge → 3-pt arc → adjacent exit  (yields to oncoming)
  right_turn — near_box_edge → 3-pt arc → adjacent exit  (no yield)
  departure  — box_edge → arm_end

Signal phases:  Phase 0 NS green | Phase 1 EW green
Conflict zones: left turns yield to oncoming straight via occupancy_zones.
"""

from __future__ import annotations
from network import LaneSegment, SignalGroup, ConflictZone, Network
from phases2 import PhaseManager


def _arc(p0: tuple, pm: tuple, p1: tuple) -> list[tuple]:
    return [p0, pm, p1]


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
    ):
        self.inter_id = inter_id
        self.cx, self.cy = cx, cy
        self.box_half = box_half

        b, p = box_half, inter_id
        top, bottom = cy - arm_length, cy + arm_length
        left, right = cx - arm_length, cx + arm_length

        # ── Approach segments (stop_line_dist == full segment length) ────
        self.n_approach = LaneSegment(f'{p}_n_approach', [(cx, top),    (cx, cy-b)], stop_line_dist=(cy-b)-top)
        self.s_approach = LaneSegment(f'{p}_s_approach', [(cx, bottom), (cx, cy+b)], stop_line_dist=bottom-(cy+b))
        self.e_approach = LaneSegment(f'{p}_e_approach', [(right, cy),  (cx+b, cy)], stop_line_dist=right-(cx+b))
        self.w_approach = LaneSegment(f'{p}_w_approach', [(left, cy),   (cx-b, cy)], stop_line_dist=(cx-b)-left)

        # ── Departure segments ───────────────────────────────────────────
        self.s_depart = LaneSegment(f'{p}_s_depart', [(cx,   cy+b), (cx,    bottom)])
        self.n_depart = LaneSegment(f'{p}_n_depart', [(cx,   cy-b), (cx,    top)])
        self.w_depart = LaneSegment(f'{p}_w_depart', [(cx-b, cy),   (left,  cy)])
        self.e_depart = LaneSegment(f'{p}_e_depart', [(cx+b, cy),   (right, cy)])

        # ── Box straight segments ────────────────────────────────────────
        self.n_straight = LaneSegment(f'{p}_n_straight', [(cx,   cy-b), (cx,   cy+b)])
        self.s_straight = LaneSegment(f'{p}_s_straight', [(cx,   cy+b), (cx,   cy-b)])
        self.e_straight = LaneSegment(f'{p}_e_straight', [(cx+b, cy),   (cx-b, cy)])
        self.w_straight = LaneSegment(f'{p}_w_straight', [(cx-b, cy),   (cx+b, cy)])

        # ── Left-turn arcs  (driver's left) ─────────────────────────────
        # N(→S) left → E exit
        self.n_left  = LaneSegment(f'{p}_n_left',  _arc((cx,   cy-b), (cx+b*.6, cy-b*.5), (cx+b,  cy  )))
        # S(→N) left → W exit
        self.s_left  = LaneSegment(f'{p}_s_left',  _arc((cx,   cy+b), (cx-b*.6, cy+b*.5), (cx-b,  cy  )))
        # E(→W) left → N exit
        self.e_left  = LaneSegment(f'{p}_e_left',  _arc((cx+b, cy  ), (cx+b*.5, cy-b*.6), (cx,    cy-b)))
        # W(→E) left → S exit
        self.w_left  = LaneSegment(f'{p}_w_left',  _arc((cx-b, cy  ), (cx-b*.5, cy+b*.6), (cx,    cy+b)))

        # ── Right-turn arcs (driver's right) ─────────────────────────────
        # N(→S) right → W exit
        self.n_right = LaneSegment(f'{p}_n_right', _arc((cx,   cy-b), (cx-b*.6, cy-b*.5), (cx-b,  cy  )))
        # S(→N) right → E exit
        self.s_right = LaneSegment(f'{p}_s_right', _arc((cx,   cy+b), (cx+b*.6, cy+b*.5), (cx+b,  cy  )))
        # E(→W) right → S exit
        self.e_right = LaneSegment(f'{p}_e_right', _arc((cx+b, cy  ), (cx+b*.5, cy+b*.6), (cx,    cy+b)))
        # W(→E) right → N exit
        self.w_right = LaneSegment(f'{p}_w_right', _arc((cx-b, cy  ), (cx-b*.5, cy-b*.6), (cx,    cy-b)))

        # ── Colour hints ─────────────────────────────────────────────────
        for seg in (self.n_approach, self.s_approach, self.n_straight, self.s_straight, self.n_depart, self.s_depart):
            seg.color_tag = 'NS'
        for seg in (self.e_approach, self.w_approach, self.e_straight, self.w_straight, self.e_depart, self.w_depart):
            seg.color_tag = 'EW'
        for seg in (self.n_left, self.s_left, self.e_left, self.w_left,
                    self.n_right, self.s_right, self.e_right, self.w_right):
            seg.color_tag = 'turn'

        # ── Successor links ──────────────────────────────────────────────
        self.n_approach.successors = [self.n_straight, self.n_left, self.n_right]
        self.s_approach.successors = [self.s_straight, self.s_left, self.s_right]
        self.e_approach.successors = [self.e_straight, self.e_left, self.e_right]
        self.w_approach.successors = [self.w_straight, self.w_left, self.w_right]

        self.n_straight.successors = [self.s_depart]
        self.s_straight.successors = [self.n_depart]
        self.e_straight.successors = [self.w_depart]
        self.w_straight.successors = [self.e_depart]

        self.n_left.successors  = [self.e_depart];  self.s_left.successors  = [self.w_depart]
        self.e_left.successors  = [self.n_depart];  self.w_left.successors  = [self.s_depart]
        self.n_right.successors = [self.w_depart];  self.s_right.successors = [self.e_depart]
        self.e_right.successors = [self.s_depart];  self.w_right.successors = [self.n_depart]

        # ── Signal groups ────────────────────────────────────────────────
        self.ns_signal = SignalGroup(f'{p}_ns')
        self.ns_signal.attach(self.n_approach)
        self.ns_signal.attach(self.s_approach)

        self.ew_signal = SignalGroup(f'{p}_ew')
        self.ew_signal.attach(self.e_approach)
        self.ew_signal.attach(self.w_approach)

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

        self.n_left.conflict_zones.append(cz_n);   self.s_straight.occupancy_zones.append(cz_n)
        self.s_left.conflict_zones.append(cz_s);   self.n_straight.occupancy_zones.append(cz_s)
        self.e_left.conflict_zones.append(cz_e);   self.w_straight.occupancy_zones.append(cz_e)
        self.w_left.conflict_zones.append(cz_w);   self.e_straight.occupancy_zones.append(cz_w)

        self._conflict_zones = [cz_n, cz_s, cz_e, cz_w]

        self._all_segments: list[LaneSegment] = [
            self.n_approach, self.s_approach, self.e_approach, self.w_approach,
            self.n_straight, self.s_straight, self.e_straight, self.w_straight,
            self.n_left,     self.s_left,     self.e_left,     self.w_left,
            self.n_right,    self.s_right,    self.e_right,    self.w_right,
            self.n_depart,   self.s_depart,   self.e_depart,   self.w_depart,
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
        """Return [(spawner_id, approach, route_templates), ...] for all arms."""
        right_frac = max(0.0, 1.0 - straight_frac - left_frac)
        p = self.inter_id
        return [
            (f'{p}_N', self.n_approach, [
                ([self.n_approach, self.n_straight, self.s_depart], straight_frac),
                ([self.n_approach, self.n_left,     self.e_depart], left_frac),
                ([self.n_approach, self.n_right,    self.w_depart], right_frac),
            ]),
            (f'{p}_S', self.s_approach, [
                ([self.s_approach, self.s_straight, self.n_depart], straight_frac),
                ([self.s_approach, self.s_left,     self.w_depart], left_frac),
                ([self.s_approach, self.s_right,    self.e_depart], right_frac),
            ]),
            (f'{p}_E', self.e_approach, [
                ([self.e_approach, self.e_straight, self.w_depart], straight_frac),
                ([self.e_approach, self.e_left,     self.n_depart], left_frac),
                ([self.e_approach, self.e_right,    self.s_depart], right_frac),
            ]),
            (f'{p}_W', self.w_approach, [
                ([self.w_approach, self.w_straight, self.e_depart], straight_frac),
                ([self.w_approach, self.w_left,     self.s_depart], left_frac),
                ([self.w_approach, self.w_right,    self.n_depart], right_frac),
            ]),
        ]

    # ── Backward-compat (Stage 2 callers use sp.departure) ───────────────
    @property
    def spawner_config(self) -> list[tuple]:
        p = self.inter_id
        return [
            (f'{p}_N', self.n_approach, self.s_depart),
            (f'{p}_S', self.s_approach, self.n_depart),
            (f'{p}_E', self.e_approach, self.w_depart),
            (f'{p}_W', self.w_approach, self.e_depart),
        ]

    def __repr__(self) -> str:
        return f'Intersection2({self.inter_id!r}, center=({self.cx:.0f},{self.cy:.0f}))'
