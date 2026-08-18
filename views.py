"""The two ways of watching a run: colored terminal, animated window.

* Renderer   - prints each turn as a colored list of occupied zones
* PygameView - an animated window where drones glide between zones

pygame draws pixels and knows nothing about graphs, so it does not fall
under the "no library that helps with graph logic" rule. It is optional:
without it the terminal view still works.
"""

from __future__ import annotations

import math
import os
import sys
from typing import Callable

from engine import Simulation
from model import Network, Zone, ZoneRole, ZoneType

# pygame greets stdout on import, which would corrupt the movement lines
# the subject asks for, so the greeting is silenced first.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

Color = tuple[int, int, int]
Point = tuple[float, float]

# The maps use free-form colour words. One table serves both views: the
# window paints the RGB, the terminal turns it into an escape code.
PALETTE: dict[str, Color] = {
    "black": (58, 58, 58), "blue": (47, 111, 219),
    "brown": (138, 90, 43), "crimson": (198, 34, 71),
    "cyan": (31, 182, 201), "darkred": (139, 26, 26),
    "gold": (224, 176, 33), "gray": (154, 160, 166),
    "green": (46, 158, 79), "lime": (111, 191, 58),
    "magenta": (204, 63, 174), "maroon": (109, 31, 46),
    "orange": (224, 123, 35), "purple": (138, 79, 191),
    "rainbow": (208, 95, 176), "red": (213, 52, 47),
    "violet": (155, 111, 208), "yellow": (227, 203, 40),
}

MARKS: dict[ZoneType, str] = {
    ZoneType.NORMAL: " ", ZoneType.PRIORITY: "+",
    ZoneType.RESTRICTED: "!", ZoneType.BLOCKED: "x",
}

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"


def ansi(name: str | None) -> str | None:
    """Terminal escape code for a colour name, or None if unknown."""
    rgb = PALETTE.get(name or "")
    return None if rgb is None else "\033[38;2;{};{};{}m".format(*rgb)


class Renderer:
    """Prints each turn as a colored list of the occupied zones.

    Each line shows a zone, its type mark and its occupancy against its
    capacity, so a reader can watch queues build and spot the bottleneck
    that actually decides the turn count.
    """

    def __init__(self, network: Network, use_color: bool = True) -> None:
        self._network = network
        self._color = use_color and sys.stdout.isatty()

    def _style(self, text: str, code: str | None) -> str:
        return f"{code}{text}{RESET}" if self._color and code else text

    def _line(self, name: str, count: str, drones: list[str]) -> str:
        return f"    {name:<34} {count:<9} {' '.join(sorted(drones))}"

    def draw(self, run: Simulation) -> None:
        """Print every turn of a finished simulation."""
        print(self._style(
            "marks: + priority   ! restricted   x blocked   "
            "n/m drones/capacity", DIM))
        links = {link.name for link in self._network.connections}
        for number, places in enumerate(run.history()):
            if number == 0:
                continue
            here: dict[str, list[str]] = {}
            for label, place in places.items():
                here.setdefault(place, []).append(label)
            print(self._style(f"turn {number:>3}", BOLD))
            for zone in self._network.zones:
                drones = here.get(zone.name, [])
                if not drones:
                    continue
                name = self._style(
                    f"{MARKS[zone.zone_type]} {zone.name}", ansi(zone.color))
                cap = zone.capacity
                count = f"{len(drones)}/{'-' if cap is None else cap}"
                if zone.role is not ZoneRole.HUB:
                    count = self._style(count, DIM)
                print(self._line(name, count, drones))
            for place, drones in here.items():
                if place in links:
                    print(self._line(
                        self._style(f"~ {place}", DIM), "in flight", drones))
            print()


BACKGROUND: Color = (18, 21, 26)
PANEL: Color = (26, 30, 37)
EDGE: Color = (57, 65, 77)
TEXT: Color = (230, 233, 239)
FADED: Color = (154, 164, 178)
HALO: Color = (255, 204, 51)
SHADOW: Color = (10, 12, 16)
BLOCKED_FILL: Color = (84, 88, 92)
INK: Color = (16, 18, 22)
DEFAULT_FILL: Color = (127, 140, 155)

RINGS: dict[ZoneType, Color] = {
    ZoneType.PRIORITY: (18, 209, 138),
    ZoneType.RESTRICTED: (240, 240, 240),
    ZoneType.NORMAL: (43, 43, 43),
    ZoneType.BLOCKED: (0, 0, 0),
}

DRONE_COLORS: list[Color] = [
    (255, 255, 255), (255, 209, 102), (6, 214, 160), (239, 71, 111),
    (17, 138, 178), (255, 145, 77), (181, 131, 255), (144, 224, 239),
]

TOP_BAR, BOTTOM_BAR = 62, 42
# Fraction of a turn advanced per rendered frame at speed 1.0. The window
# runs at 60 fps, so 0.020 means about 0.8 seconds per turn.
TURN_STEP, MIN_SPEED, MAX_SPEED = 0.020, 0.1, 4.0
KEYS = "space play/pause   left/right step   r restart   +/- speed   q quit"


class PygameView:
    """Animated window in which drones glide between zones.

    Zones are placed at their `x y` coordinates from the map file, so the
    drawing matches the real topology. Controls: space play/pause, arrows
    step, r restart, +/- speed, q quit.
    """

    def __init__(
        self,
        network: Network,
        run: Simulation,
        size: tuple[int, int] = (1280, 760),
        speed: float = 1.0,
    ) -> None:
        self._network = network
        self._run = run
        self._size = size
        self._frames = run.history()
        self._points: dict[str, Point] = {}
        self._midpoints: dict[str, Point] = {}
        self._radius = 20.0
        self._gap_x = 120.0
        self._frame = 0
        self._blend = 1.0
        self._playing = True
        self._running = True
        self._speed = self._clamp(speed)

    @staticmethod
    def _clamp(speed: float) -> float:
        return max(MIN_SPEED, min(MAX_SPEED, speed))

    # -----------------------------------------------------------------
    # geometry
    # -----------------------------------------------------------------

    def _fit(self, width: int, height: int) -> None:
        """Scale map coordinates so the network fills the window.

        The axes are scaled independently: several maps are very wide and
        only a few rows tall, and one common scale would squash them into
        a thin band.
        """
        zones = self._network.zones
        xs = [zone.x for zone in zones]
        ys = [zone.y for zone in zones]
        span_x, span_y = max(1, max(xs) - min(xs)), max(1, max(ys) - min(ys))
        usable, margin = height - TOP_BAR - BOTTOM_BAR, 70.0
        self._gap_x = (width - 2 * margin) / span_x
        gap_y = min(self._gap_x * 1.6, (usable - 2 * margin) / span_y)
        self._radius = max(8.0, min(24.0, min(self._gap_x, gap_y) * 0.24))
        top = TOP_BAR + (usable - gap_y * span_y) / 2
        for zone in zones:
            self._points[zone.name] = (
                margin + (zone.x - min(xs)) * self._gap_x,
                top + (max(ys) - zone.y) * gap_y,
            )
        # A drone in flight is drawn on the middle of its connection.
        # Computing every midpoint once beats searching the connection
        # list again for every drone of every frame.
        for link in self._network.connections:
            ax, ay = self._points[link.first.name]
            bx, by = self._points[link.second.name]
            self._midpoints[link.name] = ((ax + bx) / 2, (ay + by) / 2)

    def _slot(self, place: str, index: int, total: int) -> Point:
        """Where the n-th drone of a zone sits inside that zone."""
        cx, cy = self._points[place]
        if total <= 1:
            return (cx, cy)
        # Fan the drones around the centre so each stays visible even
        # when a zone is holding its full capacity.
        angle = 2 * math.pi * index / total - math.pi / 2
        ring = self._radius * 0.52
        return (cx + ring * math.cos(angle), cy + ring * math.sin(angle))

    def _positions(self, frame: int) -> dict[str, Point]:
        """Pixel position of every drone at the end of a given turn."""
        grouped: dict[str, list[str]] = {}
        for label, place in self._frames[frame].items():
            grouped.setdefault(place, []).append(label)
        result: dict[str, Point] = {}
        for place, labels in grouped.items():
            labels.sort()
            for index, label in enumerate(labels):
                if place in self._points:
                    result[label] = self._slot(place, index, len(labels))
                else:
                    px, py = self._midpoints.get(place, (0.0, 0.0))
                    result[label] = (px, py + index * 9.0)
        return result

    # -----------------------------------------------------------------
    # drawing
    # -----------------------------------------------------------------

    def _draw_network(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        counts: dict[str, int],
    ) -> None:
        for link in self._network.connections:
            pygame.draw.line(
                screen, EDGE, self._points[link.first.name],
                self._points[link.second.name], 1 + min(link.capacity, 4))
        crowded = self._gap_x < 95
        for zone in self._network.zones:
            self._draw_zone(screen, font, zone, counts.get(zone.name, 0),
                            crowded)

    def _draw_zone(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        zone: Zone,
        held: int,
        crowded: bool,
    ) -> None:
        centre = self._points[zone.name]
        radius = self._radius * (1.0 if zone.role is ZoneRole.HUB else 1.3)
        capacity = zone.capacity
        if capacity is not None and held >= capacity:
            pygame.draw.circle(screen, HALO, centre, radius + 6, 3)
        fill = (
            BLOCKED_FILL
            if zone.zone_type is ZoneType.BLOCKED
            else PALETTE.get(zone.color or "", DEFAULT_FILL)
        )
        pygame.draw.circle(screen, fill, centre, radius)
        pygame.draw.circle(screen, RINGS[zone.zone_type], centre, radius, 3)
        if crowded and not held and zone.role is ZoneRole.HUB:
            return
        # The occupancy sits on the caption line, not in the middle of
        # the circle: the drones are drawn in the middle, and two of them
        # on top of a number is unreadable.
        caption = zone.name
        if capacity is not None:
            caption = f"{zone.name}  {held}/{capacity}"
        # The caption turns yellow as soon as a zone holds drones, so
        # occupied zones stand out; the ring above marks the full ones.
        tint = HALO if held and capacity else FADED
        label = font.render(caption, True, tint)
        # Neighbours on a row alternate height so long captions on
        # adjacent zones do not overlap.
        drop = radius + (5 if zone.x % 2 == 0 else 21)
        screen.blit(label, (centre[0] - label.get_width() / 2,
                            centre[1] + drop))

    def _draw_drones(self, screen: pygame.Surface) -> None:
        previous = self._positions(max(0, self._frame - 1))
        current = self._positions(self._frame)
        end = self._network.end.name
        size = max(4.0, min(9.0, self._radius * 0.34))
        for label, target in current.items():
            if self._frames[self._frame][label] == end:
                continue
            origin = previous.get(label, target)
            spot = tuple(
                origin[axis] + (target[axis] - origin[axis]) * self._blend
                for axis in (0, 1)
            )
            color = DRONE_COLORS[int(label[1:]) % len(DRONE_COLORS)]
            pygame.draw.circle(screen, SHADOW, spot, size + 2)
            pygame.draw.circle(screen, color, spot, size)

    def _draw_bars(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        big: pygame.font.Font,
    ) -> None:
        width, height = screen.get_size()
        pygame.draw.rect(screen, PANEL, (0, 0, width, TOP_BAR))
        pygame.draw.rect(
            screen, PANEL, (0, height - BOTTOM_BAR, width, BOTTOM_BAR))
        state = "playing" if self._playing else "paused"
        line = self._run.turns[self._frame - 1] if self._frame else []
        for text, glyph, color, y in (
            (f"turn {self._frame} / {self._run.turn_count}     "
             f"{state}     x{self._speed:.2f}", big, TEXT, 10),
            (KEYS, font, FADED, 38),
            (" ".join(line)[:200], font, FADED, height - BOTTOM_BAR + 13),
        ):
            screen.blit(glyph.render(text, True, color), (18, y))

    def draw(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        big: pygame.font.Font,
    ) -> None:
        """Draw one animation frame."""
        if not self._points:
            self._fit(*screen.get_size())
        screen.fill(BACKGROUND)
        counts: dict[str, int] = {}
        for place in self._frames[self._frame].values():
            counts[place] = counts.get(place, 0) + 1
        self._draw_network(screen, font, counts)
        self._draw_drones(screen)
        self._draw_bars(screen, font, big)

    # -----------------------------------------------------------------
    # main loop
    # -----------------------------------------------------------------

    def _go(self, frame: int, playing: bool | None = None) -> None:
        """Jump to a turn and show it completed.

        The captions show the occupancy of the target turn, so the drones
        must be drawn as arrived (blend 1.0). Leaving blend at 0.0 would
        paint them at their previous positions while the captions already
        showed the new occupancy.
        """
        self._frame = max(0, min(len(self._frames) - 1, frame))
        self._blend = 1.0
        if playing is not None:
            self._playing = playing

    def _actions(self) -> dict[int, Callable[[], None]]:
        """What each key does, so the event loop stays a lookup."""
        def stop() -> None:
            self._running = False

        def toggle() -> None:
            self._playing = not self._playing

        def faster() -> None:
            self._speed = self._clamp(self._speed + 0.25)

        def slower() -> None:
            self._speed = self._clamp(self._speed - 0.25)

        return {
            pygame.K_q: stop,
            pygame.K_ESCAPE: stop,
            pygame.K_SPACE: toggle,
            pygame.K_RIGHT: lambda: self._go(self._frame + 1, False),
            pygame.K_LEFT: lambda: self._go(self._frame - 1, False),
            pygame.K_r: lambda: self._go(0, True),
            pygame.K_PLUS: faster,
            pygame.K_EQUALS: faster,
            pygame.K_MINUS: slower,
        }

    def _advance(self) -> None:
        """Move the animation on by one rendered frame."""
        if self._frame >= len(self._frames) - 1:
            self._playing, self._blend = False, 1.0
        elif self._playing:
            self._blend += TURN_STEP * self._speed
            if self._blend >= 1.0:
                self._blend, self._frame = 0.0, self._frame + 1

    def show(self) -> None:
        """Open the window and animate until the user quits.

        Raises:
            ImportError: If pygame is not installed.
        """
        if pygame is None:
            raise ImportError("pygame is not installed")
        pygame.init()
        screen = pygame.display.set_mode(self._size)
        pygame.display.set_caption("Fly-in")
        clock = pygame.time.Clock()
        font, big = pygame.font.Font(None, 20), pygame.font.Font(None, 26)
        actions = self._actions()
        self._fit(*screen.get_size())
        while self._running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self._running = False
                elif event.type == pygame.KEYDOWN:
                    actions.get(event.key, lambda: None)()
            self._advance()
            self.draw(screen, font, big)
            pygame.display.flip()
            clock.tick(60)
        pygame.quit()
