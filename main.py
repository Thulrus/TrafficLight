"""main.py — Interactive traffic-control laboratory.

A grid of signalised intersections you can drive into congestion and back out
again, instrumented well enough to see why it behaves the way it does.

Controls
--------
  Left-click            select intersection / entry point / road
  Left-drag, MMB-drag   pan
  Right-click           select a car (follow its route and its blocker)
  Scroll                zoom (on the map) / scroll (on the panel)
  SPACE                 pause
  + / -                 simulation speed
  F, Home               fit view
  R                     reset zoom
  X                     block or clear the selected road (incident)
  H                     toggle the congestion heatmap
  D                     debug overlay (conflict zones)
  1-4                   switch panel tab
  ESC                   deselect

Tabs
----
  Run       pick a scenario, set demand as a fraction of capacity, choose the
            control scheme
  Charts    throughput, delay, the fundamental diagram, space-time, queues
  Tune      corridor offsets plus whatever is selected
  Compare   run history and headless A/B across control schemes
"""

from __future__ import annotations

import sys
import pygame

import experiment
import scenarios
from camera import Camera
from renderer import (draw_network, draw_spawners, draw_car_selection,
                      draw_intersection_boxes)
from ui2 import Panel as _LegacyPanel
from ui_panels import AppPanel, PANEL_W, TABS
from world import Settings, build_world, main_corridor, corridor_label

SIM_W, SIM_H = 900, 760
WIN_W = SIM_W + PANEL_W
FPS = 60

# The simulation always steps at this rate regardless of frame rate, so the
# physics is reproducible and a slow frame cannot change the outcome.
SIM_DT = 1.0 / 50.0
# Ceiling on catch-up work per frame; without it a stall snowballs.
MAX_STEPS_PER_FRAME = 400


def fit_camera(camera: Camera, settings: Settings) -> None:
    al = settings.spacing / 2.0
    camera.fit_to_world_rect(-al, -al,
                             settings.cols * settings.spacing + al,
                             settings.rows * settings.spacing + al,
                             margin_px=40)


def apply_green_wave(grid, wave_speed: float, spacing: float) -> None:
    """Offset each column so an eastbound platoon meets successive greens.

    With wave_speed of zero every intersection runs in step, which is the
    instructive worst case: platoons stop at every junction.
    """
    for c, col in enumerate(grid):
        for inter in col:
            if wave_speed <= 0.0:
                inter.phase_manager.offset = 0.0
            else:
                inter.phase_manager.offset = c * spacing / wave_speed


def segment_at(network, screen_pos, camera, tol: float = 12.0):
    """Nearest lane segment to a screen point, or None."""
    wx, wy = camera.screen_to_world(*screen_pos)
    best, best_d = None, tol * tol
    for seg in network.segments.values():
        n = max(2, int(seg.length_px / 20))
        for i in range(n + 1):
            px, py = seg.pos_at(seg.length_px * i / n)
            d = (px - wx) ** 2 + (py - wy) ** 2
            if d < best_d:
                best_d, best = d, seg
    return best


class App:
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((WIN_W, SIM_H))
        pygame.display.set_caption('Traffic Control Laboratory')
        self.clock = pygame.time.Clock()

        self.settings = Settings.from_scenario('free_flow')
        self.panel = AppPanel(SIM_W, SIM_H, self.settings)
        self.panel.init_font()
        self.camera = Camera(SIM_W, SIM_H)

        self.paused = False
        self.speed = 1.0
        self.debug = False
        self.heatmap = True
        self._accum = 0.0
        self.toast = ''
        self.toast_t = 0.0

        self.rebuild()

        self._lmb = False
        self._drag = False
        self._start = (0, 0)
        self._last = (0, 0)

    # -- lifecycle --------------------------------------------------------
    def rebuild(self) -> None:
        self.network, self.grid, self.spawners, self.recorder = \
            build_world(self.settings)
        self.panel.deselect()
        fit_camera(self.camera, self.settings)
        apply_green_wave(self.grid, self.settings.wave_speed,
                         self.settings.spacing)

    def set_load(self, load: float) -> None:
        """Change offered demand live, without rebuilding the network.

        Rebuilding would empty the roads, which destroys exactly the thing
        worth watching: how a network that is already full responds to more
        or less demand. Hysteresis is only visible if the state persists.
        """
        self.settings = self.settings.copy(load=load)
        rate = self.settings.spawn_rate
        for sp in self.spawners:
            sp.spawns_per_second = rate

    def toggle_bay(self, inter_id: str) -> None:
        """Add or remove a left-turn bay at one intersection.

        Geometry, so it needs a rebuild — the same as changing lane counts.
        A bool setting is promoted to the explicit id set on first use, so
        'all' plus one exception is expressible.
        """
        current = self.settings.left_bays
        if current is True:
            ids = {i.inter_id for col in self.grid for i in col}
        elif current is False:
            ids = set()
        else:
            ids = set(current)

        if inter_id in ids:
            ids.discard(inter_id)
            verb = 'Removed'
        else:
            ids.add(inter_id)
            verb = 'Added'

        self.settings = self.settings.copy(left_bays=tuple(sorted(ids)))
        self.rebuild()
        msg = f'{verb} left-turn bay at {inter_id} ({len(ids)} total)'
        if self.settings.phasing != 'protected_left':
            # A bay on its own changes lane discipline, not the signal plan.
            # Users read "bay" as "arrow" and then watch both through
            # movements run green with the bay standing still.
            msg += ' — no arrow: Phasing is permissive'
        self.notify(msg)

    def phasing_status(self, requested: str) -> str:
        """What the rebuilt grid is actually running, not what was asked.

        Bays are per junction, so a global phasing request can be honoured at
        some junctions and not others.  Reporting only grid[0][0] called a
        working arrow elsewhere in the grid a failure.
        """
        inters = [i for col in self.grid for i in col]
        prot = sum(1 for i in inters if i.phasing == 'protected_left')
        if requested != 'protected_left':
            return f'Phasing: {requested} (rebuilt)'
        if not prot:
            return ('Protected left needs a left-turn bay — '
                    'enable "Left-turn bays" first')
        if prot < len(inters):
            return (f'Phasing: protected_left at {prot}/{len(inters)} '
                    'junctions — the rest have no bay')
        return 'Phasing: protected_left (rebuilt)'

    def notify(self, msg: str) -> None:
        self.toast = msg
        self.toast_t = 2.5

    def snapshot(self, label: str) -> None:
        row = self.recorder.summary(self.network)
        row['label'] = label
        self.panel.compare.history.append(row)
        self.notify(f'Recorded "{label}"')

    def run_ab(self, duration: float, seeds: int) -> None:
        """Run every control scheme headlessly on identical seeds."""
        from phases2 import SCHEMES
        self.panel.compare.status = 'Running…'
        self.draw()          # show the message before we block
        pygame.display.flip()

        base = self.settings
        for scheme in SCHEMES:
            res = experiment.replicate(base.copy(scheme=scheme), seeds=seeds,
                                       duration=duration, warmup=45.0)
            res['label'] = scheme
            self.panel.compare.history.append(res)
        self.panel.compare.status = (
            f'A/B complete — {len(SCHEMES)} schemes x {seeds} seeds x '
            f'{duration:.0f}s on scenario "{base.scenario}".')
        self.notify('A/B complete')

    def export_history(self) -> None:
        rows = self.panel.compare.history
        if not rows:
            self.notify('Nothing to export')
            return
        path = experiment.write_csv(rows, 'runs/history.csv')
        self.panel.compare.status = f'Wrote {path}'
        self.notify(f'Wrote {path}')

    # -- panel changes ----------------------------------------------------
    def apply_change(self, ch) -> None:
        p, v = ch.param, ch.value
        if ch.target != 'global':
            return
        if p == 'paused':
            self.paused = v
        elif p == 'speed':
            self.speed = v
        elif p == 'debug':
            self.debug = v
        elif p == 'heatmap':
            self.heatmap = v
        elif p == 'load':
            self.set_load(v)
        elif p == 'left_bays':
            self.settings = self.settings.copy(
                left_bays=(v == 'all'))
            self.rebuild()
            self.notify(f'Left-turn bays: {v} (rebuilt)')
        elif p == 'left_turn_bias':
            self.settings = self.settings.copy(left_turn_bias=v)
            for inter in self.network.intersections.values():
                inter.turn_weights['left'] = v
            self.notify(f'Left-turn demand: {v:.2f}')
        elif p == 'toggle_bay':
            self.toggle_bay(v)
        elif p == 'keep_box_clear':
            self.settings = self.settings.copy(keep_box_clear=v)
            self.network.keep_box_clear = v
            self.notify('Box-clear rule ' + ('on' if v else 'off'))
        elif p == 'set_scheme':
            self.settings = self.settings.copy(scheme=v)
            for inter in self.network.intersections.values():
                inter.phase_manager.scheme = v
            self.notify(f'Control scheme: {v}')
        elif p == 'green_time':
            self.settings = self.settings.copy(green_time=v)
            for inter in self.network.intersections.values():
                pm = inter.phase_manager
                pm.green_time = v
                pm.max_green = max(pm.max_green, v)
        elif p == 'green_wave':
            self.settings = self.settings.copy(wave_speed=v)
            apply_green_wave(self.grid, v, self.settings.spacing)
            self.notify('Green wave: ' +
                        (f'{v:.0f} px/s' if v > 0 else 'cleared'))
        elif p == 'set_phasing':
            self.settings = self.settings.copy(phasing=v)
            self.rebuild()
            self.notify(self.phasing_status(v))
        elif p in ('cols', 'rows', 'ns_lanes', 'ew_lanes'):
            self.settings = self.settings.copy(**{p: v})
        elif p == 'rebuild':
            self.rebuild()
            self.notify('Rebuilt')
        elif p == 'reset_stats':
            self.rebuild()
            self.notify('Statistics reset')
        elif p == 'fit_view':
            fit_camera(self.camera, self.settings)
        elif p == 'load_scenario':
            self.settings = Settings.from_scenario(v)
            self.panel.run._load.value = self.settings.load
            self.panel.run._green.value = self.settings.green_time
            self.rebuild()
            self.notify(f'Loaded: {scenarios.get(v).name}')
        elif p == 'snapshot':
            self.snapshot(f'{self.settings.scheme}@{self.settings.load:.2f}')
        elif p == 'ab_schemes':
            self.run_ab(v[0], int(v[1]))
        elif p == 'export_history':
            self.export_history()

    # -- input ------------------------------------------------------------
    def handle_key(self, event) -> None:
        k = event.key
        if k == pygame.K_SPACE:
            self.paused = not self.paused
            self.panel.run._pause.state = self.paused
        elif k in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
            self.speed = min(20.0, self.speed * 1.5)
            self.panel.run._speed.value = self.speed
        elif k in (pygame.K_MINUS, pygame.K_KP_MINUS):
            self.speed = max(0.25, self.speed / 1.5)
            self.panel.run._speed.value = self.speed
        elif k == pygame.K_d:
            self.debug = not self.debug
            self.panel.run._debug.state = self.debug
        elif k == pygame.K_h:
            self.heatmap = not self.heatmap
            self.panel.run._heat.state = self.heatmap
        elif k == pygame.K_x:
            seg = self.panel.selected_seg
            if seg is not None:
                seg.blocked = not seg.blocked
                self.notify(('Blocked ' if seg.blocked else 'Cleared ')
                            + seg.seg_id)
            else:
                self.notify('Select a road first, then press X')
        elif k == pygame.K_ESCAPE:
            self.panel.deselect()
        elif k in (pygame.K_f, pygame.K_HOME):
            fit_camera(self.camera, self.settings)
        elif k == pygame.K_r:
            self.camera.zoom = 1.0
            sp = self.settings.spacing
            self.camera.center_on(sp / 2 + (self.settings.cols - 1) * sp / 2,
                                  sp / 2 + (self.settings.rows - 1) * sp / 2)
        elif pygame.K_1 <= k <= pygame.K_4:
            self.panel.tabs.index = k - pygame.K_1
            self.panel._scroll = 0

    def handle_map_click(self, pos) -> None:
        inter = _LegacyPanel.inter_at(self.grid, pos, self.camera)
        sp = _LegacyPanel.spawner_at(self.spawners, pos, self.camera)
        if inter:
            self.panel.select_intersection(inter)
        elif sp:
            self.panel.select_spawner(sp)
        else:
            seg = segment_at(self.network, pos, self.camera)
            if seg is not None:
                self.panel.select_segment(seg)
                self.notify(f'{seg.seg_id} — press X to block')
            else:
                self.panel.deselect()

    def process_events(self) -> None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

            for ch in self.panel.handle_event(event):
                self.apply_change(ch)

            if event.type == pygame.KEYDOWN:
                self.handle_key(event)

            on_map = not (hasattr(event, 'pos') and event.pos[0] >= SIM_W)

            if (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                    and on_map):
                self._lmb = True
                self._start = self._last = event.pos
                self._drag = False

            if event.type == pygame.MOUSEMOTION and self._lmb:
                mx, my = event.pos
                if not self._drag:
                    dx, dy = mx - self._start[0], my - self._start[1]
                    if dx * dx + dy * dy > 25:
                        self._drag = True
                if self._drag:
                    self.camera.pan_by_screen_delta(mx - self._last[0],
                                                    my - self._last[1])
                self._last = event.pos

            if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if self._lmb and not self._drag and event.pos[0] < SIM_W:
                    self.handle_map_click(event.pos)
                self._lmb = self._drag = False

            if (event.type == pygame.MOUSEBUTTONDOWN and event.button == 3
                    and on_map):
                car = _LegacyPanel.car_at(self.network, event.pos, self.camera)
                if car:
                    self.panel.select_car(car)
                else:
                    self.panel.deselect()

            if on_map:
                self.camera.handle_event(event)

    # -- frame ------------------------------------------------------------
    def step(self, frame_dt: float) -> None:
        if self.paused:
            self._accum = 0.0
            return
        self._accum += frame_dt * self.speed
        steps = 0
        while self._accum >= SIM_DT and steps < MAX_STEPS_PER_FRAME:
            self.network.update(SIM_DT)
            self.recorder.update(SIM_DT, self.network)
            self._accum -= SIM_DT
            steps += 1
        if steps >= MAX_STEPS_PER_FRAME:
            self._accum = 0.0      # give up on catching up rather than spiral

    def draw(self) -> None:
        draw_network(self.screen, self.network, self.camera, SIM_W, SIM_H,
                     self.debug, heatmap=self.heatmap)
        draw_intersection_boxes(self.screen, self.grid, self.camera,
                                self.panel.selected_inter,
                                self.recorder.inter_stats)
        draw_spawners(self.screen, self.spawners, self.camera,
                      self.panel.selected_spawner)
        draw_car_selection(self.screen, self.panel.selected_car, self.camera)

        if self.panel.selected_seg is not None:
            seg = self.panel.selected_seg
            pts = [self.camera.world_to_screen(*wp) for wp in seg.waypoints]
            if len(pts) > 1:
                pygame.draw.lines(self.screen, (255, 255, 255), False, pts, 2)

        self.panel._paused = self.paused
        self.panel.draw(self.screen, self.network, self.grid, self.recorder,
                        self.clock.get_fps())

        if self.toast_t > 0:
            f = self.panel.font
            t = f.render(self.toast, True, (240, 240, 240))
            bg = pygame.Surface((t.get_width() + 16, t.get_height() + 10))
            bg.set_alpha(220)
            bg.fill((40, 44, 48))
            self.screen.blit(bg, (14, SIM_H - 40))
            self.screen.blit(t, (22, SIM_H - 35))

    def run(self) -> None:
        while True:
            frame_dt = self.clock.tick(FPS) / 1000.0
            self.toast_t = max(0.0, self.toast_t - frame_dt)
            self.process_events()
            self.step(frame_dt)
            self.draw()
            pygame.display.flip()


def main() -> None:
    App().run()


if __name__ == '__main__':
    main()
