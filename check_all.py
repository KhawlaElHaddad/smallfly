"""Dev tool: solve every map, validate the output, compare to targets."""

from __future__ import annotations

import sys

from parser import MapParser
from engine import solve
from validator import ValidationError, Validator

TARGETS: dict[str, int] = {
    "01_linear_path": 6, "02_simple_fork": 8, "03_basic_capacity": 6,
    "01_dead_end_trap": 12, "02_circular_loop": 15,
    "03_priority_puzzle": 12, "01_maze_nightmare": 30,
    "02_capacity_hell": 35, "03_ultimate_challenge": 45,
    "01_the_impossible_dream": 45,
}


def main() -> int:
    """Run and validate every official map."""
    failures = 0
    header = f"{'map':<28}{'turns':>7}{'target':>8}{'valid':>8}{'':>4}"
    print(header)
    for name, target in TARGETS.items():
        network = MapParser().parse(f"maps/{name}.txt")
        run = solve(network)
        if run is None:
            print(f"{name:<28}{'-':>7}{target:>8}{'NO RUN':>8}")
            failures += 1
            continue
        mark = "PASS" if run.turn_count <= target else "OVER"
        try:
            Validator(network).check(run.render_lines())
            verdict = "ok"
        except ValidationError as error:
            verdict = "INVALID"
            mark = str(error)[:40]
            failures += 1
        print(f"{name:<28}{run.turn_count:>7}{target:>8}"
              f"{verdict:>8}   {mark}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
