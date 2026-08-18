"""Data model of the drone network: zones, connections, and the rules.

Four classes, in dependency order:

* ParseError - an invalid map file, with the line and the cause
* Zone       - a node: name, coordinates, type, capacity, its links
* Connection - an edge between two zones, with its own capacity
* Network    - owns everything and enforces the rules needing context

The parser checks the shape of each line; Network checks the rules a
regex cannot know, such as whether a zone actually exists.
"""

from __future__ import annotations

from enum import Enum


class ParseError(Exception):
    """Raised when a map file breaks the expected format or the rules.

    Attributes:
        line_no: Line where the problem was found, 0 for whole-file
            problems such as a missing start zone.
        cause: Short human readable explanation.
    """

    def __init__(self, line_no: int, cause: str) -> None:
        self.line_no = line_no
        self.cause = cause
        where = f"line {line_no}" if line_no > 0 else "file"
        super().__init__(f"{where}: {cause}")


class ZoneRole(Enum):
    """Where the zone sits in the mission: start, end or plain hub."""

    START = "start_hub"
    END = "end_hub"
    HUB = "hub"


class ZoneType(Enum):
    """Behaviour of a zone during the simulation."""

    NORMAL = "normal"
    BLOCKED = "blocked"
    RESTRICTED = "restricted"
    PRIORITY = "priority"

    @property
    def movement_cost(self) -> int:
        """Turns needed to enter a zone of this type."""
        return 2 if self is ZoneType.RESTRICTED else 1

    @property
    def is_accessible(self) -> bool:
        """Whether a drone is allowed to enter this zone at all."""
        return self is not ZoneType.BLOCKED


class Zone:
    """A single zone of the network.

    Args:
        name: Unique zone name (no dash, no space).
        x: Integer x coordinate.
        y: Integer y coordinate.
        role: Start, end or regular hub.
        zone_type: Movement behaviour of the zone.
        color: Optional color used by the renderer.
        max_drones: Requested capacity; ignored on start and end.
    """

    def __init__(
        self,
        name: str,
        x: int,
        y: int,
        role: ZoneRole = ZoneRole.HUB,
        zone_type: ZoneType = ZoneType.NORMAL,
        color: str | None = None,
        max_drones: int = 1,
    ) -> None:
        self.name = name
        self.x = x
        self.y = y
        self.role = role
        self.zone_type = zone_type
        self.color = color
        self.links: list[Connection] = []
        self._max_drones = max_drones

    @property
    def capacity(self) -> int | None:
        """Maximum drones allowed at the same time.

        Returns:
            The capacity, or None when unlimited. The subject says the
            start and end zones have no limit, so max_drones is simply
            ignored there instead of being a validation error.
        """
        if self.role is ZoneRole.HUB:
            return self._max_drones
        return None

    @property
    def movement_cost(self) -> int:
        """Turns needed to enter this zone."""
        return self.zone_type.movement_cost

    @property
    def is_accessible(self) -> bool:
        """Whether drones may enter this zone."""
        return self.zone_type.is_accessible

    def neighbours(self) -> list[Zone]:
        """Return every zone directly reachable from this one."""
        return [link.other_end(self) for link in self.links]

    def __repr__(self) -> str:
        return f"Zone({self.name!r}, {self.zone_type.value})"


class Connection:
    """A bidirectional link between two zones.

    Args:
        first: One end of the link.
        second: The other end.
        capacity: Maximum drones traversing the link at the same time.
    """

    def __init__(self, first: Zone, second: Zone, capacity: int = 1) -> None:
        self.first = first
        self.second = second
        self.capacity = capacity

    @property
    def name(self) -> str:
        """Name used in the simulation output, e.g. 'hub-roof1'."""
        return f"{self.first.name}-{self.second.name}"

    @property
    def key(self) -> frozenset[str]:
        """Order independent identity, so a-b and b-a are the same."""
        return frozenset({self.first.name, self.second.name})

    def other_end(self, zone: Zone) -> Zone:
        """Return the zone at the opposite end of the link.

        Args:
            zone: One of the two zones of this connection.

        Returns:
            The other zone.

        Raises:
            ValueError: If the given zone is not part of this link.
        """
        if zone is self.first:
            return self.second
        if zone is self.second:
            return self.first
        raise ValueError(f"{zone.name!r} is not part of {self.name!r}")

    def __repr__(self) -> str:
        return f"Connection({self.name!r}, capacity={self.capacity})"


class Network:
    """Holds the parsed map and enforces the rules that need context.

    The parser checks the *shape* of each line. This class checks the
    *rules*: unique names, one start, one end, no duplicate link, and
    connections between zones that really exist. Every rule breach is
    raised as a ValueError; the parser turns it into a ParseError with
    the guilty line number.
    """

    def __init__(self, nb_drones: int) -> None:
        self.nb_drones = nb_drones
        self._zones: dict[str, Zone] = {}
        # Two zones may not sit on the same point, so the position is
        # tracked as it is registered rather than checked afterwards.
        self._positions: dict[tuple[int, int], str] = {}
        self._connections: dict[frozenset[str], Connection] = {}
        self._start: Zone | None = None
        self._end: Zone | None = None

    @property
    def zones(self) -> list[Zone]:
        """All zones, in the order they appeared in the file."""
        return list(self._zones.values())

    @property
    def connections(self) -> list[Connection]:
        """All connections, in the order they appeared in the file."""
        return list(self._connections.values())

    @property
    def start(self) -> Zone:
        """The unique start zone."""
        if self._start is None:
            raise RuntimeError("network is not validated yet")
        return self._start

    @property
    def end(self) -> Zone:
        """The unique end zone."""
        if self._end is None:
            raise RuntimeError("network is not validated yet")
        return self._end

    def zone(self, name: str) -> Zone:
        """Return a zone by name.

        Raises:
            ValueError: If no zone has this name.
        """
        found = self._zones.get(name)
        if found is None:
            raise ValueError(f"unknown zone: {name!r}")
        return found

    def add_zone(self, zone: Zone) -> None:
        """Register a new zone.

        Raises:
            ValueError: On a duplicate name, a position already taken, or
                a second start/end zone.
        """
        if zone.name in self._zones:
            raise ValueError(f"duplicate zone name: {zone.name!r}")
        taken = self._positions.get((zone.x, zone.y))
        if taken is not None:
            raise ValueError(
                f"zone {zone.name!r} shares the position "
                f"({zone.x}, {zone.y}) with {taken!r}"
            )
        if zone.role is ZoneRole.START and self._start is not None:
            raise ValueError("more than one start_hub zone")
        if zone.role is ZoneRole.END and self._end is not None:
            raise ValueError("more than one end_hub zone")
        self._zones[zone.name] = zone
        self._positions[(zone.x, zone.y)] = zone.name
        if zone.role is ZoneRole.START:
            self._start = zone
        elif zone.role is ZoneRole.END:
            self._end = zone

    def add_connection(
        self,
        first_name: str,
        second_name: str,
        capacity: int = 1,
    ) -> None:
        """Link two already declared zones.

        Raises:
            ValueError: On a self link, an unknown zone or a duplicate.
        """
        if first_name == second_name:
            raise ValueError(f"zone {first_name!r} cannot link to itself")
        first = self.zone(first_name)
        second = self.zone(second_name)
        key = frozenset({first_name, second_name})
        if key in self._connections:
            raise ValueError(
                f"duplicate connection: {first_name}-{second_name}"
            )
        link = Connection(first, second, capacity)
        self._connections[key] = link
        first.links.append(link)
        second.links.append(link)

    def validate(self) -> None:
        """Check what can only be checked once the file is fully read.

        Only the rules the subject actually states are enforced here. A
        map with no connection at all is odd but not invalid, so it is
        left for the pathfinder to report as unsolvable.

        Raises:
            ValueError: If the start or the end zone is missing.
        """
        if self._start is None:
            raise ValueError("no start_hub zone in the file")
        if self._end is None:
            raise ValueError("no end_hub zone in the file")

    def __repr__(self) -> str:
        return (
            f"Network(drones={self.nb_drones}, "
            f"zones={len(self._zones)}, "
            f"connections={len(self._connections)})"
        )
