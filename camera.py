"""Camera — pan and zoom viewport for the simulation area.

Controls
--------
Arrow keys          Pan (speed adapts to zoom so small adjustments feel right)
Mouse scroll wheel  Zoom in/out centred on the cursor (only inside sim area)
R key               Reset to default (zoom=1, centred on world)

Usage
-----
    cam = Camera(SIM_WIDTH, HEIGHT)
    cam.center_on(world_cx, world_cy)      # initial position

    # Each frame
    cam.handle_event(event)                # in the event loop

    # Draw call
    world.draw(screen, lambda car: ..., cam)
"""

import pygame


class Camera:
    """Maps world-space coordinates to screen-space for the sim viewport."""

    _ZOOM_MIN = 0.15
    _ZOOM_MAX = 5.0
    _ZOOM_STEP = 1.12    # multiplicative step per scroll tick
    _PAN_PX = 18.0       # pan pixels at zoom=1

    def __init__(self, view_w: int, view_h: int):
        self.view_w = view_w
        self.view_h = view_h
        self.pan_x = 0.0   # world-space x that maps to screen x=0
        self.pan_y = 0.0   # world-space y that maps to screen y=0
        self.zoom = 1.0

    # ------------------------------------------------------------------
    # Coordinate transforms
    # ------------------------------------------------------------------

    def world_to_screen(self, wx: float, wy: float) -> tuple[int, int]:
        """Convert a world-space point to an integer screen-space point."""
        return (
            int((wx - self.pan_x) * self.zoom),
            int((wy - self.pan_y) * self.zoom),
        )

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        """Convert a screen-space point (e.g. mouse pos) to world space."""
        return (
            sx / self.zoom + self.pan_x,
            sy / self.zoom + self.pan_y,
        )

    def scale(self, d: float) -> float:
        """Scale a dimension (distance / radius / width) by the zoom level."""
        return d * self.zoom

    # ------------------------------------------------------------------
    # Camera positioning
    # ------------------------------------------------------------------

    def center_on(self, wx: float, wy: float) -> None:
        """Pan so that world point (wx, wy) appears at the viewport centre."""
        self.pan_x = wx - self.view_w / (2.0 * self.zoom)
        self.pan_y = wy - self.view_h / (2.0 * self.zoom)

    def reset(self, world_cx: float | None = None, world_cy: float | None = None) -> None:
        """Reset zoom to 1 and optionally re-centre on a world point."""
        self.zoom = 1.0
        if world_cx is not None and world_cy is not None:
            self.center_on(world_cx, world_cy)

    # ------------------------------------------------------------------
    # Input handling
    # ------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event,
                     world_cx: float | None = None,
                     world_cy: float | None = None) -> bool:
        """Process a pygame event.  Returns True if the camera consumed it.

        world_cx / world_cy are used by the 'R' key reset handler.
        Mouse scroll only acts when the cursor is inside the sim viewport
        (x < self.view_w).
        """
        if event.type == pygame.KEYDOWN:
            step = self._PAN_PX / self.zoom
            if event.key == pygame.K_LEFT:
                self.pan_x -= step
                return True
            if event.key == pygame.K_RIGHT:
                self.pan_x += step
                return True
            if event.key == pygame.K_UP:
                self.pan_y -= step
                return True
            if event.key == pygame.K_DOWN:
                self.pan_y += step
                return True
            if event.key == pygame.K_r:
                self.reset(world_cx, world_cy)
                return True

        if event.type == pygame.MOUSEWHEEL:
            mx, my = pygame.mouse.get_pos()
            if mx >= self.view_w:
                return False   # cursor is in the control panel
            # World point currently under the cursor.
            wx, wy = self.screen_to_world(mx, my)
            if event.y > 0:
                self.zoom = min(self._ZOOM_MAX, self.zoom * self._ZOOM_STEP)
            else:
                self.zoom = max(self._ZOOM_MIN, self.zoom / self._ZOOM_STEP)
            # Keep the same world point under the cursor.
            self.pan_x = wx - mx / self.zoom
            self.pan_y = wy - my / self.zoom
            return True

        return False
