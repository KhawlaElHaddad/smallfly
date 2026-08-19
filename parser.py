"""Regex based parser for Fly-in map files."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from model import Network, ParseError, Zone, ZoneRole, ZoneType

# A zone name may not contain a dash (it would break the a-b syntax),
# a space, or a bracket (it would break the metadata block).
NAME = r"[^\s\-\[\]]+"


class MapParser:
    """Turn a map file into a validated Network object.

    The parser has two layers:
        1. regex layer  - is the shape of the line correct?
        2. logic layer  - do the rules hold? (delegated to Network)

    A regex can never know whether a zone exists, so the two layers stay
    separate. Every failure is reported as a ParseError that carries the
    line number and the cause.
    """

    NB_DRONES_RE = re.compile(r"nb_drones:\s*(?P<count>\d+)")
    ZONE_RE = re.compile(
        rf"(?P<role>start_hub|end_hub|hub):\s+"
        rf"(?P<name>{NAME})\s+"
        rf"(?P<x>-?\d+)\s+(?P<y>-?\d+)"
        rf"(?:\s*\[(?P<meta>[^\[\]]*)\])?"
    )
    CONNECTION_RE = re.compile(
        rf"connection:\s+(?P<first>{NAME})-(?P<second>{NAME})"
        rf"(?:\s*\[(?P<meta>[^\[\]]*)\])?"
    )
    TAG_RE = re.compile(r"(?P<key>[a-z_]+)=(?P<value>[^\s\[\]]+)")

    ZONE_PREFIXES = ("start_hub:", "end_hub:", "hub:")
    ZONE_TAGS = frozenset({"zone", "color", "max_drones"})
    LINK_TAGS = frozenset({"max_link_capacity"})

    def parse(self, path: str) -> Network:
        """Read a map file and return the parsed network.

        Args:
            path: Path to the map file.

        Returns:
            A validated Network.

        Raises:
            ParseError: If the file cannot be read or is invalid.
        """
        try:
            with open(path, "r", encoding="utf-8") as stream:
                lines = stream.readlines()
        except OSError as error:
            raise ParseError(0, f"cannot read {path!r}: {error}") from error
        return self.parse_lines(lines)

    def parse_lines(self, lines: Iterable[str]) -> Network:
        """Parse already loaded lines. Useful for unit tests.

        Every line is handled where it stands, in one pass. The subject
        requires connections to link *previously defined* zones, so a
        connection naming a zone that appears later in the file is an
        error, not something to resolve afterwards.
        """
        network: Network | None = None

        for line_no, raw in enumerate(lines, start=1):
            line = self._strip(raw)
            if not line:
                continue
            if network is None:
                network = self._read_nb_drones(line_no, line)
            elif line.startswith("connection:"):
                self._read_connection(network, line_no, line)
            elif line.startswith(self.ZONE_PREFIXES):
                self._read_zone(network, line_no, line)
            elif line.startswith("nb_drones:"):
                raise ParseError(line_no, "nb_drones is defined twice")
            else:
                raise ParseError(line_no, f"unknown line: {line!r}")

        if network is None:
            raise ParseError(0, "missing the 'nb_drones:' line")
        self._guard(0, network.validate)
        return network

    # ---------------------------------------------------------------
    # line readers
    # ---------------------------------------------------------------

    def _read_nb_drones(self, line_no: int, line: str) -> Network:
        """Read the first meaningful line and create the network."""
        match = self.NB_DRONES_RE.fullmatch(line)
        if match is None:
            raise ParseError(
                line_no,
                "the first line must be 'nb_drones: <positive integer>'",
            )
        count = int(match.group("count"))
        if count < 1:
            raise ParseError(line_no, "nb_drones must be at least 1")
        return Network(count)

    def _read_zone(self, network: Network, line_no: int, line: str) -> None:
        """Read one zone line and add it to the network."""
        match = self.ZONE_RE.fullmatch(line)
        if match is None:
            raise ParseError(line_no, f"malformed zone line: {line!r}")
        tags = self._read_tags(line_no, match.group("meta"), self.ZONE_TAGS)
        role = ZoneRole(match.group("role"))
        # The subject: max_drones "is ignored and is not a validation
        # error" on the start and end zones, which have no limit. So the
        # tag is dropped there before its value is ever checked - even a
        # value that would be rejected on a normal hub.
        if role is not ZoneRole.HUB:
            tags.pop("max_drones", None)
        zone = Zone(
            name=match.group("name"),
            x=int(match.group("x")),
            y=int(match.group("y")),
            role=role,
            zone_type=self._read_zone_type(line_no, tags),
            color=tags.get("color"),
            max_drones=self._read_capacity(line_no, tags, "max_drones"),
        )
        self._guard(line_no, lambda: network.add_zone(zone))

    def _read_connection(
        self,
        network: Network,
        line_no: int,
        line: str,
    ) -> None:
        """Read one connection line and add it to the network."""
        match = self.CONNECTION_RE.fullmatch(line)
        if match is None:
            raise ParseError(line_no, f"malformed connection line: {line!r}")
        tags = self._read_tags(line_no, match.group("meta"), self.LINK_TAGS)
        capacity = self._read_capacity(line_no, tags, "max_link_capacity")
        first = match.group("first")
        second = match.group("second")
        self._guard(
            line_no,
            lambda: network.add_connection(first, second, capacity),
        )

    # ---------------------------------------------------------------
    # metadata helpers
    # ---------------------------------------------------------------

    def _read_tags(
        self,
        line_no: int,
        raw: str | None,
        allowed: frozenset[str],
    ) -> dict[str, str]:
        """Split a metadata block into key/value pairs.

        Every token must match TAG_RE. Using findall here would be a
        bug: it would silently skip the tokens it cannot understand.
        """
        tags: dict[str, str] = {}
        if raw is None:
            return tags
        for token in raw.split():
            match = self.TAG_RE.fullmatch(token)
            if match is None:
                raise ParseError(line_no, f"invalid metadata: {token!r}")
            key = match.group("key")
            if key not in allowed:
                raise ParseError(line_no, f"unexpected tag: {key!r}")
            if key in tags:
                raise ParseError(line_no, f"duplicate tag: {key!r}")
            tags[key] = match.group("value")
        return tags

    @staticmethod
    def _read_zone_type(line_no: int, tags: dict[str, str]) -> ZoneType:
        """Read the zone= tag, defaulting to normal."""
        label = tags.get("zone", ZoneType.NORMAL.value)
        try:
            return ZoneType(label)
        except ValueError as error:
            raise ParseError(
                line_no,
                f"invalid zone type: {label!r}",
            ) from error

    @staticmethod
    def _read_capacity(
        line_no: int,
        tags: dict[str, str],
        key: str,
    ) -> int:
        """Read a capacity tag, defaulting to 1."""
        raw = tags.get(key)
        if raw is None:
            return 1
        if not raw.isdigit() or int(raw) < 1:
            raise ParseError(
                line_no,
                f"{key} must be a positive integer, got {raw!r}",
            )
        return int(raw)

    # ---------------------------------------------------------------
    # small utilities
    # ---------------------------------------------------------------

    @staticmethod
    def _strip(raw: str) -> str:
        """Remove the comment part and the surrounding whitespace.

        A '#' only starts a comment when it sits outside a metadata
        block, so a value like [color=#ff0000] stays intact.
        """
        depth = 0
        for index, char in enumerate(raw):
            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
            elif char == "#" and depth == 0:
                return raw[:index].strip()
        return raw.strip()

    @staticmethod
    def _guard(line_no: int, action: Callable[[], None]) -> None:
        """Run a Network call, reporting its errors with a line number."""
        try:
            action()
        except ValueError as error:
            raise ParseError(line_no, str(error)) from error
