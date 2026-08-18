"""Independent checker for a produced simulation output.

This module deliberately shares nothing with the engine: it takes the
map and the printed movement lines and re-derives the whole run from
scratch. If the engine cheats, the two disagree and the run is rejected.

Not part of the mandatory deliverable; it exists so the simulation can
be trusted, and it already caught one real bug (a drone landing from a
restricted transit and moving onward in the same turn).
"""

from __future__ import annotations

from collections import defaultdict

from model import Connection, Network, ZoneRole, ZoneType


class ValidationError(Exception):
    """Raised when a movement line breaks a rule of the simulation."""

    def __init__(self, turn: int, cause: str) -> None:
        self.turn = turn
        self.cause = cause
        super().__init__(f"turn {turn}: {cause}")


class Validator:
    """Replays movement lines and verifies every rule of the subject."""

    def __init__(self, network: Network) -> None:
        self._network = network
        self._links: dict[str, Connection] = {
            link.name: link for link in network.connections
        }

    def check(self, lines: list[str]) -> None:
        """Replay the output and raise on the first rule breach.

        Raises:
            ValidationError: If any rule is broken.
        """
        start, end = self._network.start, self._network.end
        at: dict[str, str] = {
            f"D{index}": start.name
            for index in range(1, self._network.nb_drones + 1)
        }
        transit: dict[str, tuple[Connection, str]] = {}
        delivered: set[str] = set()
        held: dict[frozenset[str], int] = defaultdict(int)

        for turn, line in enumerate(lines, start=1):
            moves = line.split()
            seen: set[str] = set()
            crossed: dict[frozenset[str], int] = defaultdict(int)
            landed: set[str] = set()
            expected_landings = set(transit)

            for move in moves:
                label, place = self._split(turn, move)
                if label not in at:
                    raise ValidationError(turn, f"unknown drone {label}")
                if label in delivered:
                    raise ValidationError(
                        turn, f"{label} already delivered but moved"
                    )
                if label in seen:
                    raise ValidationError(turn, f"{label} moved twice")
                seen.add(label)

                if label in transit:
                    link, target = transit[label]
                    if place != target:
                        raise ValidationError(
                            turn,
                            f"{label} was in transit to {target}, "
                            f"not {place}",
                        )
                    at[label] = target
                    del transit[label]
                    held[link.key] -= 1
                    landed.add(label)
                elif place in self._links:
                    link = self._links[place]
                    target = link.other_end(
                        self._network.zone(at[label])
                    ).name
                    if self._network.zone(target).zone_type is not (
                        ZoneType.RESTRICTED
                    ):
                        raise ValidationError(
                            turn,
                            f"{label} entered link {place} toward a "
                            f"non-restricted zone",
                        )
                    transit[label] = (link, target)
                    held[link.key] += 1
                else:
                    link = self._require_link(turn, label, at[label], place)
                    zone = self._network.zone(place)
                    if not zone.is_accessible:
                        raise ValidationError(
                            turn, f"{label} entered blocked zone {place}"
                        )
                    if zone.zone_type is ZoneType.RESTRICTED:
                        raise ValidationError(
                            turn,
                            f"{label} entered restricted {place} in one "
                            f"turn instead of two",
                        )
                    at[label] = place
                    crossed[link.key] += 1
                    if place == end.name:
                        delivered.add(label)

            missing = expected_landings - landed
            if missing:
                raise ValidationError(
                    turn,
                    f"{sorted(missing)} had to land this turn but did not",
                )
            self._check_capacities(turn, at, delivered, transit, crossed, held)

        if len(delivered) != self._network.nb_drones:
            raise ValidationError(
                len(lines),
                f"only {len(delivered)}/{self._network.nb_drones} delivered",
            )

    @staticmethod
    def _split(turn: int, move: str) -> tuple[str, str]:
        label, separator, place = move.partition("-")
        if not separator or not label.startswith("D"):
            raise ValidationError(turn, f"malformed move {move!r}")
        return label, place

    def _require_link(
        self,
        turn: int,
        label: str,
        origin: str,
        destination: str,
    ) -> Connection:
        for link in self._network.zone(origin).links:
            if link.other_end(self._network.zone(origin)).name == (
                destination
            ):
                return link
        raise ValidationError(
            turn, f"{label}: no connection {origin} -> {destination}"
        )

    def _check_capacities(
        self,
        turn: int,
        at: dict[str, str],
        delivered: set[str],
        transit: dict[str, tuple[Connection, str]],
        crossed: dict[frozenset[str], int],
        held: dict[frozenset[str], int],
    ) -> None:
        """Check zone and link capacities on the end-of-turn state."""
        counts: dict[str, int] = defaultdict(int)
        for label, place in at.items():
            if label in delivered or label in transit:
                continue
            counts[place] += 1
        for zone in self._network.zones:
            if zone.role is not ZoneRole.HUB:
                continue
            capacity = zone.capacity
            if capacity is not None and counts[zone.name] > capacity:
                raise ValidationError(
                    turn,
                    f"{zone.name} holds {counts[zone.name]} drones "
                    f"but capacity is {capacity}",
                )
        for link in self._network.connections:
            used = crossed[link.key] + held[link.key]
            if used > link.capacity:
                raise ValidationError(
                    turn,
                    f"{link.name} used by {used} drones but capacity "
                    f"is {link.capacity}",
                )
