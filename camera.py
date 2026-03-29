"""Camera — pan and zoom viewport for the simulation area.

Controls (keyboard / mouse — see main.py for full list)
---------------------------------------------------------
Arrow keys         Pan at a speed that feels consistent at any zoom level
Scroll wheel       Zoom in/out, anchored to the cursor position
Middle-mouse drag  Pan by dragging (unambiguous — never misread as a click)
R key              Reset zoom=1 and re-centre on the grid
F / Home key       Fit view — zoom+pan to show the full simulation
"""

import pygame


class Camera:
    """Maps world-space coordinates to screen-space for the sim viewport."""

    _ZOOM_MIN  = 0.10
    _ZOOM_MAX  = 8.0
    _ZOOM_STEP = 1.12    # multiplicative step per scroll tick
    _PAN_PX    = 18.0    # pan distance at zoom=1 per arrow-key press

    def __init__(self, view_w: int, view_h: int):
        self.view_w = view_w
        self.view_h = view_h
        self.pan_x  = 0.0   # world-space x that maps to screen x=0
        self.pan_y  = 0.0   # world-space y that maps to screen y=0
        self.zoom   = 1.0

        # Middle-mouse drag state
        self._mmb_down = False
        self._mmb_last = (0, 0)

    # ------------------------------------------------------------------
    # Coordinate transforms
    # ------------------------------------------------------------------

    def world_to_screen(self, wx: float, wy: float) -> tuple[int, int]:
        return (int((wx - self.pan_x) * self.zoom),
                int((wy - self.pan_y) * self.zoom))

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        return (sx / self.zoom + self.pan_x,
                sy / self.zoom + self.pan_y)

    def scale(self, d: float) -> float:
        """Scale a world-space dimension by the current zoom level."""
        return d * self.zoom

    # ------------------------------------------------------------------
    # Camera positioning
    # ------------------------------------------------------------------

    def center_on(self, wx: float, wy: float) -> None:
        """Pan so that world point (wx, wy) appears at the viewport centre."""
        self.pan_x = wx - self.view_w / (2.0 * self.zoom)
        self.pan_y = wy - self.view_h / (2.0 * self.zoom)

    def pan_by_screen_delta(self, dx: float, dy: float) -> None:
        """Shift the view by (dx, dy) screen pixels."""
        self.pan_x -= dx / self.zoom
        self.pan_y -= dy / self.zoom

    def fit_to_world_rect(self, wx_min: float, wy_min: float,
                           wx_max: float, wy_max: float,
                           margin_px: int = 40) -> None:
        """Zoom and pan so the given world-space rect fills the viewport.

        The result is letterboxed with ``margin_px`` on all sides so nothing
        clips the viewport edge.
        """
        ww = wx_max - wx_min
        wh = wy_max - wy_min
        if ww <= 0 or wh <= 0:
            return
        scale_x = (self.view_w - 2 * margin_px) / ww
        scale_y = (self.view_h - 2 * margin_px) / wh
        self.zoom = max(self._ZOOM_MIN,
                        min(self._ZOOM_MAX, min(scale_x, scale_y)))
        self.center_on((wx_min + wx_max) / 2.0, (wy_min + wy_max) / 2.0)

    # ------------------------------------------------------------------
    # Input handling
    # ------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> bool:
        """Process a pygame event.  Returns True if the camera consumed it."""

        # Arrow-key pan
        if event.type == pygame.KEYDOWN:
            step = self._PAN_PX / self.zoom
            if event.key == pygame.K_LEFT:
                self.pan_x -= step; return True
            if event.key == pygame.K_RIGHT:
                self.pan_x += step; return True
            if event.key == pygame.K_UP:
                self.pan_y -= step; return True
            if event.key == pygame.K_DOWN:
                self.pan_y += step; return True

        # Scroll-wheel zoom anchored to cursor
        if event.type == pygame.MOUSEWHEEL:
            mx, my = pygame.mouse.get_pos()
            if mx >= self.view_w:
                return False
            wx, wy = self.screen_to_world(mx, my)
            if event.y > 0:
                self.zoom = min(self._ZOOM_MAX, self.zoom * self._ZOOM_STEP)
            else:
                self.zoom = max(self._ZOOM_MIN, self.zoom / self._ZOOM_STEP)
            self.pan_x = wx - mx / self.zoom
            self.pan_y = wy - my / self.zoom
            return True

        # Middle-mouse drag — always a pan, never a selection
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 2:
            mx, my = event.pos
            if mx < self.view_w:
                self._mmb_down = True
                self._mmb_last = (mx, my)
                return True

        if event.type == pygame.MOUSEBUTTONUP and event.button == 2:
            if self._mmb_down:
                self._mmb_down = False
                return True

        if event.type == pygame.MOUSEMOTION and self._mmb_down:
            mx, my = event.pos
            dx = mx - self._mmb_last[0]
            dy = my - self._mmb_last[1]
            self.pan_by_screen_delta(dx, dy)
            self._mmb_last = (mx, my)
            return True

        return False
