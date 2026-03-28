"""Road — a visual road segment connecting two points on screen.

For this phase, Road is purely a data + drawing object.
Car transit between intersections will be added in a later phase.
"""

import pygame
from const import GRAY, DARK_GRAY, ROAD_WIDTH, LINE_COLOR


class Road:
    """Draws the road rectangle between two intersection centres.

    The from_pos / to_pos are (x, y) pixel centres of the intersections
    (or world-edge spawn points) at each end.  direction is the cardinal
    direction cars travelling from→to would be facing: 'N', 'S', 'E', 'W'.
    """

    def __init__(self, from_pos: tuple[int, int], to_pos: tuple[int, int],
                 direction: str):
        self.from_pos  = from_pos
        self.to_pos    = to_pos
        self.direction = direction   # 'N'/'S' = vertical, 'E'/'W' = horizontal

        half = ROAD_WIDTH // 2
        fx, fy = from_pos
        tx, ty = to_pos

        if direction in ('E', 'W'):
            # Horizontal segment.  Clamp x so we don't draw over intersection boxes.
            x0, x1 = min(fx, tx), max(fx, tx)
            self._rect = pygame.Rect(x0, fy - half, x1 - x0, ROAD_WIDTH)
            self._line_start = (x0, fy)
            self._line_end   = (x1, fy)
        else:
            # Vertical segment.
            y0, y1 = min(fy, ty), max(fy, ty)
            self._rect = pygame.Rect(fx - half, y0, ROAD_WIDTH, y1 - y0)
            self._line_start = (fx, y0)
            self._line_end   = (fx, y1)

    def draw(self, screen: pygame.Surface, camera=None) -> None:
        if camera is None:
            pygame.draw.rect(screen, GRAY, self._rect)
            lw = 3
            if self.direction in ('E', 'W'):
                pygame.draw.rect(screen, LINE_COLOR,
                                 (self._line_start[0], self._line_start[1] - lw // 2,
                                  self._rect.width, lw))
            else:
                pygame.draw.rect(screen, LINE_COLOR,
                                 (self._line_start[0] - lw // 2, self._line_start[1],
                                  lw, self._rect.height))
            return

        # Camera-transformed draw.
        x0, y0 = camera.world_to_screen(*self.from_pos)
        x1, y1 = camera.world_to_screen(*self.to_pos)
        half = max(1, int(camera.scale(ROAD_WIDTH // 2)))
        lw   = max(1, int(camera.scale(3)))

        if self.direction in ('E', 'W'):
            lx = min(x0, x1)
            rect = pygame.Rect(lx, y0 - half, abs(x1 - x0), half * 2)
            pygame.draw.rect(screen, GRAY, rect)
            pygame.draw.rect(screen, LINE_COLOR,
                             (rect.x, y0 - lw // 2, rect.w, lw))
        else:
            ly = min(y0, y1)
            rect = pygame.Rect(x0 - half, ly, half * 2, abs(y1 - y0))
            pygame.draw.rect(screen, GRAY, rect)
            pygame.draw.rect(screen, LINE_COLOR,
                             (x0 - lw // 2, rect.y, lw, rect.h))

    @property
    def length_px(self) -> int:
        fx, fy = self.from_pos
        tx, ty = self.to_pos
        return max(abs(tx - fx), abs(ty - fy))
