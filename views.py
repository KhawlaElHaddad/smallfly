"""The two ways of watching a run: colored terminal, animated window.

* Renderer   - prints each turn as a colored list of occupied zones
* PygameView - an animated window where drones glide between zones

pygame draws pixels and knows nothing about graphs, so it does not fall
under the "no library that helps with graph logic" rule. It is imported
lazily by PygameView.show(), so the terminal view still works without it.
"""

from __future__ import annotations

import math
import sys
from engine import Simulation
from model import Network, Zone, ZoneRole, ZoneType


import pygame
# try:
#     import pygame
# except ImportError:  # pragma: no cover - optional extra
#     pygame = None  # type: ignore[assignment]

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    import pygame

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

# The maps use free-form colour words, so unknown names simply fall back
# to plain text instead of being rejected.
COLORS: dict[str, str] = {
    "black": "\033[38;5;240m", "blue": "\033[38;5;33m",
    "brown": "\033[38;5;94m", "crimson": "\033[38;5;160m",
    "cyan": "\033[38;5;51m", "darkred": "\033[38;5;88m",
    "gold": "\033[38;5;220m", "gray": "\033[38;5;244m",
    "green": "\033[38;5;40m", "lime": "\033[38;5;118m",
    "magenta": "\033[38;5;201m", "maroon": "\033[38;5;52m",
    "orange": "\033[38;5;208m", "purple": "\033[38;5;135m",
    "rainbow": "\033[38;5;213m", "red": "\033[38;5;196m",
    "violet": "\033[38;5;177m", "yellow": "\033[38;5;226m",
}

MARKS: dict[ZoneType, str] = {
    ZoneType.NORMAL: " ",
    ZoneType.PRIORITY: "+",
    ZoneType.RESTRICTED: "!",
    ZoneType.BLOCKED: "x",
}


class Renderer:
    """Draws each turn as a colored list of occupied zones.

    Each line shows a zone, its type mark and its occupancy against its
    capacity, so a reader can watch queues build and spot the bottleneck
    that actually decides the turn count.
    """

    def __init__(self, network: Network, use_color: bool = True) -> None:
        self._network = network
        self._color = use_color and sys.stdout.isatty()

    def _style(self, text: str, code: str | None) -> str:
        return f"{code}{text}{RESET}" if self._color and code else text

    def _occupancy(self, zone: Zone, present: int) -> str:
        capacity = zone.capacity
        return f"{present}/{'-' if capacity is None else capacity}"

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
                    f"{MARKS[zone.zone_type]} {zone.name}",
                    COLORS.get(zone.color or ""))
                count = self._occupancy(zone, len(drones))
                if zone.role is not ZoneRole.HUB:
                    count = self._style(count, DIM)
                print(f"    {name:<34} {count:<9} {' '.join(sorted(drones))}")
            for place, drones in here.items():
                if place in links:
                    flying = self._style(f"~ {place}", DIM)
                    print(f"    {flying:<34} {'in flight':<9} "
                          f"{' '.join(sorted(drones))}")
            print()


Point = tuple[float, float]
Color = tuple[int, int, int]

BACKGROUND: Color = (18, 21, 26)
PANEL: Color = (26, 30, 37)
EDGE: Color = (57, 65, 77)
TEXT: Color = (230, 233, 239)
FADED: Color = (154, 164, 178)
HALO: Color = (255, 204, 51)
BLOCKED_FILL: Color = (84, 88, 92)
DEFAULT_FILL: Color = (127, 140, 155)

RINGS: dict[ZoneType, Color] = {
    ZoneType.PRIORITY: (18, 209, 138),
    ZoneType.RESTRICTED: (240, 240, 240),
    ZoneType.NORMAL: (43, 43, 43),
    ZoneType.BLOCKED: (0, 0, 0),
}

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

DRONE_COLORS: list[Color] = [
    (255, 255, 255), (255, 209, 102), (6, 214, 160), (239, 71, 111),
    (17, 138, 178), (255, 145, 77), (181, 131, 255), (144, 224, 239),
]

TOP_BAR = 62
BOTTOM_BAR = 42
# Fraction of a turn advanced per rendered frame at speed 1.0. The window
# runs at 60 fps, so 0.020 means about 0.8 seconds per turn.
TURN_STEP = 0.020
MIN_SPEED = 0.1
MAX_SPEED = 4.0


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
        self._radius = 20.0
        self._gap_x = 120.0
        self._frame = 0
        self._blend = 0.0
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
        span_x = max(1, max(xs) - min(xs))
        span_y = max(1, max(ys) - min(ys))
        usable = height - TOP_BAR - BOTTOM_BAR
        margin = 70.0
        self._gap_x = (width - 2 * margin) / span_x
        gap_y = min(self._gap_x * 1.6, (usable - 2 * margin) / span_y)
        self._radius = max(8.0, min(24.0, min(self._gap_x, gap_y) * 0.24))
        top = TOP_BAR + (usable - gap_y * span_y) / 2
        seen: dict[tuple[int, int], int] = {}
        for zone in zones:
            key = (zone.x, zone.y)
            repeat = seen.get(key, 0)
            seen[key] = repeat + 1
            # Nothing in the format forbids two zones sharing a
            # coordinate, and they would otherwise be drawn on the same
            # pixel, so duplicates are fanned out around that point.
            offset = 0.0 if repeat == 0 else self._radius * 2.4 * repeat
            angle = 0.6 * repeat
            self._points[zone.name] = (
                margin + (zone.x - min(xs)) * self._gap_x
                + offset * math.cos(angle),
                top + (max(ys) - zone.y) * gap_y
                + offset * math.sin(angle),
            )

    def _link_centre(self, name: str) -> Point:
        for link in self._network.connections:
            if link.name == name:
                ax, ay = self._points[link.first.name]
                bx, by = self._points[link.second.name]
                return ((ax + bx) / 2, (ay + by) / 2)
        return (0.0, 0.0)

    def _positions(self, frame: int) -> dict[str, Point]:
        """Pixel position of every drone at the end of a given turn."""
        grouped: dict[str, list[str]] = {}
        for label, place in self._frames[frame].items():
            grouped.setdefault(place, []).append(label)
        zones = {zone.name for zone in self._network.zones}
        result: dict[str, Point] = {}
        for place, labels in grouped.items():
            labels.sort()
            for index, label in enumerate(labels):
                if place in zones:
                    result[label] = self._slot(place, index, len(labels))
                else:
                    px, py = self._link_centre(place)
                    result[label] = (px, py + index * 9.0)
        return result

    def _slot(self, place: str, index: int, total: int) -> Point:
        """Where the n-th drone of a zone sits inside that zone."""
        cx, cy = self._points[place]
        if total <= 1:
            return (cx, cy)
        angle = 2 * math.pi * index / total
        ring = self._radius * 0.55
        return (cx + ring * math.cos(angle), cy + ring * math.sin(angle))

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
                screen,
                EDGE,
                self._points[link.first.name],
                self._points[link.second.name],
                1 + min(link.capacity, 4),
            )
        crowded = self._gap_x < 95
        for zone in self._network.zones:
            self._draw_zone(screen, font, zone, counts, crowded)

    def _draw_zone(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        zone: Zone,
        counts: dict[str, int],
        crowded: bool,
    ) -> None:
        centre = self._points[zone.name]
        radius = self._radius
        if zone.role is not ZoneRole.HUB:
            radius *= 1.3
        occupied = counts.get(zone.name, 0)
        capacity = zone.capacity
        if capacity is not None and occupied >= capacity:
            pygame.draw.circle(screen, HALO, centre, radius + 6, 3)
        fill = (
            BLOCKED_FILL
            if zone.zone_type is ZoneType.BLOCKED
            else PALETTE.get(zone.color or "", DEFAULT_FILL)
        )
        pygame.draw.circle(screen, fill, centre, radius)
        pygame.draw.circle(
            screen, RINGS[zone.zone_type], centre, radius, 3
        )
        if not crowded or occupied or zone.role is not ZoneRole.HUB:
            label = font.render(zone.name, True, FADED)
            # Neighbours on a row alternate height so long names on
            # adjacent zones do not overlap.
            drop = radius + (4 if zone.x % 2 == 0 else 19)
            screen.blit(
                label, (centre[0] - label.get_width() / 2, centre[1] + drop)
            )
        if capacity is not None and radius >= 14:
            tag = font.render(f"{occupied}/{capacity}", True, (16, 18, 22))
            screen.blit(
                tag,
                (centre[0] - tag.get_width() / 2,
                 centre[1] - tag.get_height() / 2),
            )

    def _draw_drones(self, screen: pygame.Surface) -> None:
        previous = self._positions(max(0, self._frame - 1))
        current = self._positions(self._frame)
        end = self._network.end.name
        for label, target in current.items():
            if self._frames[self._frame][label] == end:
                continue
            origin = previous.get(label, target)
            x = origin[0] + (target[0] - origin[0]) * self._blend
            y = origin[1] + (target[1] - origin[1]) * self._blend
            color = DRONE_COLORS[int(label[1:]) % len(DRONE_COLORS)]
            pygame.draw.circle(screen, (10, 12, 16), (x, y), 7)
            pygame.draw.circle(screen, color, (x, y), 5)

    def _draw_bars(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        big: pygame.font.Font,
    ) -> None:
        width, height = screen.get_size()
        pygame.draw.rect(screen, PANEL, (0, 0, width, TOP_BAR))
        pygame.draw.rect(
            screen, PANEL, (0, height - BOTTOM_BAR, width, BOTTOM_BAR)
        )
        state = "playing" if self._playing else "paused"
        head = big.render(
            f"turn {self._frame} / {self._run.turn_count}     "
            f"{state}     x{self._speed:.2f}",
            True,
            TEXT,
        )
        screen.blit(head, (18, 10))
        keys = font.render(
            "space play/pause   left/right step   r restart   "
            "+/- speed   q quit",
            True,
            FADED,
        )
        screen.blit(keys, (18, 38))
        line = (
            self._run.turns[self._frame - 1] if self._frame else []
        )
        moves = font.render(" ".join(line)[:200], True, FADED)
        screen.blit(moves, (18, height - BOTTOM_BAR + 13))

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

    def _go(self, frame: int) -> None:
        self._frame = max(0, min(len(self._frames) - 1, frame))
        self._blend = 0.0

    def _on_key(self, key: int) -> None:
        if key in (pygame.K_q, pygame.K_ESCAPE):
            self._running = False
        elif key == pygame.K_SPACE:
            self._playing = not self._playing
        elif key == pygame.K_RIGHT:
            self._playing = False
            self._go(self._frame + 1)
        elif key == pygame.K_LEFT:
            self._playing = False
            self._go(self._frame - 1)
        elif key == pygame.K_r:
            self._playing = True
            self._go(0)
        elif key in (pygame.K_PLUS, pygame.K_EQUALS):
            self._speed = self._clamp(self._speed + 0.25)
        elif key == pygame.K_MINUS:
            self._speed = self._clamp(self._speed - 0.25)

    def _advance(self) -> None:
        last = len(self._frames) - 1
        if self._frame >= last:
            self._playing = False
            self._blend = 0.0
        elif self._playing:
            self._blend += TURN_STEP * self._speed
            if self._blend >= 1.0:
                self._blend = 0.0
                self._frame += 1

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
        font = pygame.font.Font(None, 20)
        big = pygame.font.Font(None, 26)
        self._fit(*screen.get_size())
        while self._running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self._running = False
                elif event.type == pygame.KEYDOWN:
                    self._on_key(event.key)
            self._advance()
            self.draw(screen, font, big)
            pygame.display.flip()
            clock.tick(60)
        pygame.quit()
