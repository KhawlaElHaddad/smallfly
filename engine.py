"""Routing and scheduling: how drones find their way and take turns.

* PathFinder - one Dijkstra, backwards from the end zone, giving the
  cheapest cost from every zone to the goal
* Flight     - a drone mid-transit toward a restricted zone
* Drone      - one drone and where it currently is
* Simulation - plays the turns and produces the movement lines
"""

from __future__ import annotations

import heapq
from collections import defaultdict
from dataclasses import dataclass

from model import Connection, Network, Zone, ZoneType

# (turns, number of non-priority zones entered)
Cost = tuple[int, int]

UNREACHABLE: Cost = (10**9, 10**9)


class PathFinder:
    """Cheapest cost from every zone to the end zone.

    The cost is a pair, compared lexicographically:

    1. the number of turns, where a restricted zone costs 2;
    2. the number of non-priority zones entered.

    Two routes of equal length are therefore separated in favour of the
    one using more priority zones. This satisfies "priority should be
    prioritized" without pretending a priority zone is cheaper than one
    turn, which would corrupt the turn arithmetic used by the scheduler.

    The search runs once, backwards from the end zone, so a single
    Dijkstra gives the distance for every zone at the same time. Nothing
    is recomputed during the simulation.
    """

    def __init__(self, network: Network) -> None:
        self._network = network
        self._cost: dict[str, Cost] = self._search()

    @staticmethod
    def _entry_cost(zone: Zone) -> Cost:
        """Cost of entering a zone, as a comparable pair."""
        preferred = zone.zone_type is ZoneType.PRIORITY
        return (zone.movement_cost, 0 if preferred else 1)

    def _search(self) -> dict[str, Cost]:
        """Dijkstra from the end zone, following edges backwards.

        Moving a -> b costs the entry cost of b, so when b is popped its
        neighbours a are relaxed with the entry cost of b.
        """
        end = self._network.end
        best: dict[str, Cost] = {end.name: (0, 0)}
        heap: list[tuple[Cost, str]] = [((0, 0), end.name)]
        while heap:
            cost, name = heapq.heappop(heap)
            if cost > best.get(name, UNREACHABLE):
                continue
            target = self._network.zone(name)
            if not target.is_accessible:
                continue
            step = self._entry_cost(target)
            for source in target.neighbours():
                if not source.is_accessible:
                    continue
                candidate = (cost[0] + step[0], cost[1] + step[1])
                if candidate < best.get(source.name, UNREACHABLE):
                    best[source.name] = candidate
                    heapq.heappush(heap, (candidate, source.name))
        return best

    def cost_to_end(self, zone: Zone) -> Cost | None:
        """Cheapest cost from this zone to the end, or None if cut off."""
        return self._cost.get(zone.name)

    def is_solvable(self) -> bool:
        """Whether the end zone can be reached from the start zone."""
        return self.cost_to_end(self._network.start) is not None


@dataclass
class Flight:
    """A drone in transit on a connection toward a restricted zone.

    Waiting on a connection is forbidden, so the destination slot is
    reserved at take-off: a drone never leaves unless landing is certain.
    """

    link: Connection
    target: Zone
    turns_left: int


class Drone:
    """One drone and where it currently is."""

    def __init__(self, drone_id: int, zone: Zone) -> None:
        self.id = drone_id
        self.zone = zone
        self.flight: Flight | None = None
        self.delivered = False

    @property
    def label(self) -> str:
        """Identifier used in the output, e.g. 'D3'."""
        return f"D{self.id}"

    def __repr__(self) -> str:
        place = self.flight.link.name if self.flight else self.zone.name
        return f"Drone({self.id}, at={place})"


class Simulation:
    """Moves every drone from the start zone to the end zone.

    Each turn: drones in transit land first (landing is that turn's
    action, so they do not move again), then the rest move closest to the
    goal first, because a drone leaving a zone frees it in the same turn.

    A drone only moves strictly closer to the goal, so every move is
    progress. That also proves the run ends: the closest drone always has
    an empty zone ahead of it, since anything there would be closer
    still, so at least one drone moves every turn.
    """

    def __init__(self, network: Network, finder: PathFinder) -> None:
        self._network = network
        self._finder = finder
        self._drones = [
            Drone(number, network.start)
            for number in range(1, network.nb_drones + 1)
        ]
        self._occupancy: dict[str, int] = defaultdict(int)
        self._occupancy[network.start.name] = network.nb_drones
        # Connections held by drones in transit, kept across turns.
        self._in_transit: dict[frozenset[str], int] = defaultdict(int)
        # Connections crossed during the current turn only.
        self._crossed: dict[frozenset[str], int] = defaultdict(int)
        self.turns: list[list[str]] = []

    # -----------------------------------------------------------------
    # public API
    # -----------------------------------------------------------------

    def run(self, turn_limit: int = 100_000) -> bool:
        """Run until every drone is delivered.

        Returns:
            True if all drones reached the end zone.
        """
        if not self._finder.is_solvable():
            return False
        while not all(drone.delivered for drone in self._drones):
            if len(self.turns) >= turn_limit:
                return False
            moves = self._play_turn()
            if not moves:
                return False
            self.turns.append(moves)
        return True

    @property
    def turn_count(self) -> int:
        """Number of turns used, which is the score."""
        return len(self.turns)

    @property
    def move_count(self) -> int:
        """Total number of individual drone movements."""
        return sum(len(moves) for moves in self.turns)

    def render_lines(self) -> list[str]:
        """The simulation output, one string per turn."""
        return [" ".join(moves) for moves in self.turns]

    def history(self) -> list[dict[str, str]]:
        """Where every drone is at the end of each turn.

        Entry 0 is the starting state, so entry `n` is the state after
        turn `n`. Both views are built from this single method.
        """
        places = {
            drone.label: self._network.start.name
            for drone in self._drones
        }
        frames = [dict(places)]
        for moves in self.turns:
            for move in moves:
                label, _, place = move.partition("-")
                places[label] = place
            frames.append(dict(places))
        return frames

    # -----------------------------------------------------------------
    
    def _play_turn(self) -> list[str]:
        moves: list[str] = []
        self._crossed.clear()
        landed = self._land(moves)
        self._depart(moves, landed)
        return moves

    def _land(self, moves: list[str]) -> set[int]:
        """Bring in every drone whose transit ends this turn."""
        landed: set[int] = set()
        for drone in self._drones:
            flight = drone.flight
            if flight is None:
                continue
            flight.turns_left -= 1
            if flight.turns_left > 0:
                continue
            self._in_transit[flight.link.key] -= 1
            drone.zone = flight.target
            drone.flight = None
            landed.add(drone.id)
            moves.append(f"{drone.label}-{flight.target.name}")
            self._deliver_if_arrived(drone)
        return landed

    def _depart(self, moves: list[str], landed: set[int]) -> None:
        """Let every idle drone take one step, closest to goal first."""
        ready = [
            drone
            for drone in self._drones
            if not drone.delivered
            and drone.flight is None
            and drone.id not in landed
        ]
        ready.sort(key=self._queue_key)
        for drone in ready:
            self._step(drone, moves)

    def _queue_key(self, drone: Drone) -> tuple[Cost, int]:
        cost = self._finder.cost_to_end(drone.zone) or UNREACHABLE
        return (cost, drone.id)

    def _step(self, drone: Drone, moves: list[str]) -> None:
        """Move one drone one step, if any step is possible."""
        for link, target in self._options(drone):
            if not self._can_enter(target, link):
                continue
            self._occupancy[drone.zone.name] -= 1
            self._occupancy[target.name] += 1
            if target.movement_cost == 1:
                self._crossed[link.key] += 1
                drone.zone = target
                moves.append(f"{drone.label}-{target.name}")
                self._deliver_if_arrived(drone)
            else:
                self._in_transit[link.key] += 1
                drone.flight = Flight(
                    link, target, target.movement_cost - 1
                )
                moves.append(f"{drone.label}-{link.name}")
            return

    def _options(self, drone: Drone) -> list[tuple[Connection, Zone]]:
        """Neighbours strictly closer to the goal, best first.

        Ranked by cost, then by how full the target already is. That
        second key spreads drones over parallel routes before they jam
        instead of only once a zone is completely full; on the challenger
        map it is worth two turns.
        """
        here = self._finder.cost_to_end(drone.zone)
        if here is None:
            return []
        options: list[tuple[Connection, Zone]] = []
        for link in drone.zone.links:
            target = link.other_end(drone.zone)
            cost = self._finder.cost_to_end(target)
            if target.is_accessible and cost is not None and cost < here:
                options.append((link, target))
        options.sort(key=lambda pair: self._rank(pair[1]))
        return options

    def _rank(self, zone: Zone) -> tuple[Cost, float, str]:
        """Sort key for a candidate hop: cheap, then empty, then stable."""
        return (
            self._finder.cost_to_end(zone) or UNREACHABLE,
            self._load(zone),
            zone.name,
        )

    def _load(self, zone: Zone) -> float:
        """How full a zone is, 0.0 empty to 1.0 full; 0.0 if unlimited."""
        capacity = zone.capacity
        if capacity is None:
            return 0.0
        return self._occupancy[zone.name] / capacity

    def _can_enter(self, target: Zone, link: Connection) -> bool:
        """Whether a drone may enter this zone through this link now."""
        capacity = target.capacity
        if capacity is not None and self._occupancy[target.name] >= capacity:
            return False
        used = self._in_transit[link.key] + self._crossed[link.key]
        return used < link.capacity

    def _deliver_if_arrived(self, drone: Drone) -> None:
        if drone.zone is self._network.end:
            drone.delivered = True


def solve(network: Network) -> Simulation | None:
    """Build and run a simulation for a network.

    Returns:
        The finished simulation, or None if the end zone is unreachable.
    """
    run = Simulation(network, PathFinder(network))
    return run if run.run() else None
