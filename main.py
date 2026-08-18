"""Entry point of the Fly-in simulator."""

from __future__ import annotations

import argparse
import sys

from engine import Simulation, solve
from model import Network, ParseError
from parser import MapParser
from views import PygameView, Renderer


def build_arguments() -> argparse.ArgumentParser:
    """Describe the command line interface."""
    parser = argparse.ArgumentParser(
        description="Route a fleet of drones through a zone network.",
    )
    parser.add_argument("map_file", help="path to the map file")
    parser.add_argument(
        "--visual", action="store_true",
        help="show the colored turn-by-turn terminal view")
    parser.add_argument(
        "--pygame", action="store_true",
        help="open the animated pygame window")
    parser.add_argument(
        "--speed", type=float, default=1.0,
        help="starting animation speed for --pygame (default 1.0)")
    parser.add_argument(
        "--quiet", action="store_true",
        help="print only the required movement lines")
    parser.add_argument(
        "--no-color", action="store_true",
        help="disable colors in the terminal view")
    return parser


def open_window(network: Network, run: Simulation, speed: float) -> bool:
    """Open the pygame window, if pygame is available.

    pygame is an optional extra, so a missing install is reported rather
    than being a crash.
    """
    try:
        PygameView(network, run, speed=speed).show()
    except ImportError:
        print("pygame is not installed - run 'make install', or use "
              "--visual instead", file=sys.stderr)
        return False
    return True


def report(network: Network, run: Simulation) -> None:
    """Print the secondary metrics the subject encourages."""
    print()
    print(f"turns            : {run.turn_count}")
    print(f"drones           : {network.nb_drones}")
    print(f"total movements  : {run.move_count}")
    print(f"moves per turn   : {run.move_count / run.turn_count:.2f}")
    print(f"turns per drone  : {run.move_count / network.nb_drones:.2f}")


def main(argv: list[str]) -> int:
    """Parse, solve, display."""
    options = build_arguments().parse_args(argv[1:])
    try:
        network = MapParser().parse(options.map_file)
    except ParseError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    run = solve(network)
    if run is None:
        print("Error: the end zone cannot be reached", file=sys.stderr)
        return 1

    if options.pygame and not open_window(network, run, options.speed):
        return 1
    if options.visual:
        Renderer(network, use_color=not options.no_color).draw(run)
    for line in run.render_lines():
        print(line)
    if not options.quiet:
        report(network, run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
