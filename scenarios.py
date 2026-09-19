"""scenarios.py — Named situations worth investigating.

A sandbox with forty sliders asks the user to invent their own experiment
before they know what the system can do.  A scenario does the opposite: it
puts the network in a configuration where something specific and surprising
happens, and states the question out loud.

Each scenario carries a ``question`` whose answer is *discoverable by running
it*, not asserted here.  Several of these have answers that are genuinely
counter-intuitive, and a couple contradict what a reasonable person would
guess — which is the point.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Scenario:
    """A named configuration plus the question it exists to pose."""

    key: str
    name: str
    question: str
    notes: str = ''

    cols: int = 2
    rows: int = 2
    left_turn_bias: float = 0.25
    left_bays: object = False
    spacing: float = 380.0
    scheme: str = 'fixed'
    load: float = 0.65            # fraction of estimated network capacity
    green_time: float = 18.0
    ns_lanes: int = 1
    ew_lanes: int = 1
    wave_speed: float = 80.0

    # Per-spawner rate multipliers, keyed by a substring of the spawner id.
    # 'W' matches every spawner on the west edge, and so on.
    edge_multipliers: dict[str, float] = field(default_factory=dict)

    # Turning demand: per-intersection exit weights applied to every node.
    exit_weights: dict[str, float] | None = None

    def apply_edges(self, spawners) -> None:
        """Apply edge_multipliers to a freshly built spawner list."""
        for sp in spawners:
            mult = 1.0
            for edge, m in self.edge_multipliers.items():
                # Spawner ids look like 'sp_W0_L0' — the edge letter follows
                # the underscore.
                if sp.spawner_id.split('_')[1].startswith(edge):
                    mult = m
                    break
            sp.rate_multiplier = mult

    def apply_weights(self, grid) -> None:
        if not self.exit_weights:
            return
        for col in grid:
            for inter in col:
                inter.exit_weights.update(self.exit_weights)


SCENARIOS: list[Scenario] = [
    Scenario(
        key='free_flow',
        name='Free flow',
        question='What does a network below its capacity actually look like?',
        notes='The baseline. Demand sits at 45% of capacity; queues form and '
              'clear every cycle and nothing accumulates. Raise the demand '
              'slider slowly and watch for the point where they stop clearing.',
        load=0.45,
    ),
    Scenario(
        key='the_knee',
        name='The knee',
        question='Where exactly does free flow tip into congestion?',
        notes='Demand starts just under capacity. Nudge it up in small steps. '
              'The transition is not gradual — throughput holds, holds, then '
              'falls off while demand is still rising. Watch the fundamental '
              'diagram bend over.',
        load=0.92,
    ),
    Scenario(
        key='hysteresis',
        name='Hysteresis loop',
        question='If you cause a jam and then remove the cause, does the '
                 'network retrace its path back?',
        notes='Push demand to 1.4, let it break down, then bring it back to '
              '0.5. The fundamental diagram will NOT retrace its own curve — '
              'it loops. Recovery is slower than collapse, because a queue '
              'has to discharge through a signal that is red half the time.',
        load=1.40,
    ),
    Scenario(
        key='asymmetric',
        name='Asymmetric demand',
        question='Fixed timing splits green evenly. What does that cost when '
                 'demand is not even?',
        notes='East-west carries 3x the traffic of north-south, but fixed '
              'timing gives both the same green. Compare schemes here: the '
              'ranking is different from the balanced case.',
        load=0.75,
        edge_multipliers={'W': 3.0, 'E': 3.0, 'N': 0.33, 'S': 0.33},
    ),
    Scenario(
        key='arterial',
        name='Green wave',
        question='When do signal offsets matter, and when are they noise?',
        notes='Five widely spaced junctions, short cycles, mostly '
              'straight-through demand. Open Tune and sweep the wave speed: '
              'a tuned wave takes about a third off delay compared with '
              'running every signal in step. Then shorten the spacing or '
              'lengthen the green and try again — the benefit collapses to '
              'nothing. Offsets only buy anything when travel time between '
              'junctions is a large fraction of the cycle; otherwise green '
              'is wide enough that arriving at the wrong moment costs '
              'nothing.',
        cols=5, rows=1, spacing=900.0,
        green_time=10.0,
        load=0.60,
        wave_speed=60.0,
        edge_multipliers={'W': 3.0, 'E': 0.5, 'N': 0.2, 'S': 0.2},
        exit_weights={'N': 0.05, 'S': 0.05, 'E': 1.0, 'W': 1.0},
    ),
    Scenario(
        key='gridlock',
        name='Local rules, global effects',
        question='Does a sensible-sounding local rule actually help?',
        notes='Dense grid, heavy demand, heavy turning. Toggle "Keep box '
              'clear" and measure it from the Compare tab. Not entering a '
              'box you cannot exit sounds obviously right — but measured '
              'here it costs a little throughput rather than saving any, '
              'and an unconditional version of it deadlocks the grid '
              'outright by holding back the very cars that would clear the '
              'junction. Local reasoning is not enough; measure it.',
        cols=3, rows=3, spacing=300.0,
        load=1.25,
        exit_weights={'N': 1.0, 'S': 1.0, 'E': 1.6, 'W': 1.6},
    ),
    Scenario(
        key='left_turns',
        name='The left-turn problem',
        question='One lane, and a third of the traffic wants to turn left. '
                 'What actually fixes it?',
        notes='Heavy left-turn demand on a shared lane: turners wait for a '
              'gap in oncoming traffic and everything behind them waits too, '
              'so the queue is caused by a handful of cars. Try the three '
              'treatments from the Run tab and measure each from Compare. A '
              'turn bay gives the turners their own lane and lifts '
              'throughput sharply. Adding a protected phase on top removes '
              'the conflict entirely — and is usually WORSE, because four '
              'phases double the cycle and halve everyone else\'s green. '
              'Select an intersection in Tune to give just that one a bay.',
        cols=2, rows=2,
        load=1.10,
        left_turn_bias=0.60,
    ),
    Scenario(
        key='incident',
        name='Incident',
        question='How far upstream does one blocked lane reach?',
        notes='A healthy network. Click any road and press X to block it, '
              'then watch the queue propagate backwards through junctions '
              'that are themselves working perfectly.',
        cols=3, rows=3,
        load=0.70,
    ),
    Scenario(
        key='scheme_shootout',
        name='Scheme shootout',
        question='Is there a single best signal control strategy?',
        notes='Balanced, moderate demand. Run each scheme from the Compare '
              'panel, then switch to Asymmetric and run them again. The '
              'ranking changes between the two. No strategy wins everywhere, '
              'and the one with the most theory behind it is not the winner.',
        load=0.80,
    ),
]

BY_KEY = {s.key: s for s in SCENARIOS}


def get(key: str) -> Scenario:
    return BY_KEY.get(key, SCENARIOS[0])
