*This project has been created as part of the 42 curriculum by \<your_login\>.*

# Fly-in

## Description

Fly-in is a drone routing simulator. It reads a map file describing a
network of **zones** (nodes) connected by **connections** (edges), then
moves a fleet of drones from the start zone to the end zone in as few
simulation turns as possible.

The difficulty is not finding *a* path — it is moving many drones at
once while respecting:

- **zone capacity** (`max_drones`, default 1) — most zones hold a single
  drone at a time, so drones must spread over several routes
- **connection capacity** (`max_link_capacity`, default 1)
- **movement cost by zone type** — `normal` and `priority` cost 1 turn,
  `restricted` costs 2 turns, `blocked` cannot be entered
- **in-flight state** — a drone heading to a restricted zone occupies
  the connection for one turn and *must* land on the next one

The score is the total number of turns. Fewer is better.

## Instructions

Requires **Python 3.10 or later** (the code uses `X | None` unions).

```bash
make install                 # install flake8, mypy, pytest
make run                     # run on the default map
make run MAP=maps/02_capacity_hell.txt
make debug                   # run under pdb
make lint                    # flake8 + mypy with the required flags
make lint-strict             # flake8 + mypy --strict
make clean                   # remove caches
```

Or directly:

```bash
python3 main.py maps/01_linear_path.txt
```

## Example input and output

Input (`maps/01_linear_path.txt`):

```
nb_drones: 2

start_hub: start 0 0 [color=green]
hub: waypoint1 1 0 [color=blue]
hub: waypoint2 2 0 [color=blue]
end_hub: goal 3 0 [color=red]

connection: start-waypoint1
connection: waypoint1-waypoint2
connection: waypoint2-goal
```

Simulation output — one line per turn, `D<id>-<destination>`, drones
that do not move are omitted:

```
D1-waypoint1
D1-waypoint2 D2-waypoint1
D1-goal D2-waypoint2
D2-goal
```

Invalid input stops the program with the line and the cause:

```
$ python3 main.py maps/broken.map
Error: line 3: invalid zone type: 'magic'
```

## Technical choices

Fully object-oriented, no external graph library, type-hinted
throughout and checked with `mypy --strict`.

| Module | Responsibility |
| --- | --- |
| `model.py` | `ParseError`, `Zone`, `Connection`, `Network` — the data and the rules |
| `parser.py` | regex layer that validates the shape of each line |
| `engine.py` | `PathFinder` (routing) and `Simulation` (scheduling) |
| `views.py` | `Renderer` (terminal) and `PygameView` (window) |
| `validator.py` | independent re-check of the produced output |
| `main.py` | entry point |

Six modules grouped by concern rather than one class per file: the data
model together, routing and scheduling together, both views together.

### Parser strategy

The parser is split into two layers:

1. **Shape** — one compiled regex per line kind (`nb_drones:`, zone,
   connection), always used with `fullmatch` so trailing garbage cannot
   slip through. Metadata is captured as a raw block and then split
   token by token; each token must match, because `findall` would
   silently ignore what it cannot parse.
2. **Rules** — `Network` checks unique names, exactly one start and one
   end, no duplicate connection (`a-b` and `b-a` are the same), and that
   a connection only links zones already declared. It raises
   `ValueError`; the parser catches it and re-raises a `ParseError` with
   the guilty line number. Rules therefore know nothing about file
   positions.

Connections are resolved in a **second pass**, which is what makes
"connections must link previously defined zones" enforceable.

Comment stripping is bracket-aware, so a value such as
`[color=#ff0000]` survives.

Deliberate deviation: zone names may not contain `[` or `]`. The subject
only forbids dashes and spaces, but a bracket inside a name makes the
metadata block ambiguous.

### Pathfinding

Hand-written Dijkstra with a binary heap (`heapq` only — no graph
library). It runs **once**, backwards from the end zone, so a single
search yields the cheapest cost from *every* zone to the goal. Nothing is
recomputed during the simulation: complexity is `O(E log V)` for the
whole program, and memory is one integer pair per zone.

The cost is a **pair** compared lexicographically: first turns
(`restricted` = 2), then the number of non-priority zones entered. Two
routes of equal length are separated in favour of the one using more
priority zones. This honours "priority should be prioritized" without
pretending a priority zone costs less than one turn, which would corrupt
the turn arithmetic.

### Turn scheduling

Drones are **not** assigned fixed routes. Each turn they walk downhill on
the cost field, which lets a drone switch route the moment its preferred
one is congested. Per turn:

1. Drones in transit land first, freeing their connection. A drone that
   lands has used its turn and cannot move again — arriving *is* the
   action.
2. The rest are sorted by distance to the goal and the **closest moves
   first**. A drone leaving a zone frees it in the same turn, so moving
   front drones first opens the queue behind them.
3. A drone only moves to a neighbour **strictly closer** to the goal, so
   every move is progress. This also proves termination: the closest
   undelivered drone always has an empty zone ahead of it (anything in
   that zone would be closer still), so at least one drone moves every
   turn.

Next hops are ranked by cost, then by **how congested the target already
is**. That second key is the single most valuable line in the project: it
spreads drones over parallel routes *before* they jam rather than only
after the next zone is completely full. On the challenger map it is worth
two turns.

Because a drone may not wait on a connection, the destination slot of a
restricted zone is **reserved at take-off**. A drone therefore never
departs unless it is certain it can land next turn.

An earlier version ran the engine several times with different
tie-breaks and kept the best result. Once the congestion key was added it
never changed a single map, so it was removed: one deterministic run is
both simpler and eight times faster.

## Visual representation

`--visual` prints a colored view of every turn using each zone's `color`
tag, plus:

- a type mark: `+` priority, `!` restricted, `x` blocked
- **occupancy against capacity** (`2/2`), so a full zone is obvious
- drones currently `~ in flight` on a connection

```
turn   3
      slow_path2                       1/1      D2
    + fast_junction                    1/2      D4
    + fast_path                        1/1      D3
      merge_point                      1/3      D1
    ~ start-slow_path1                 in flight D5
```

The `n/m` column is the point. The turn count is decided entirely by the
narrowest zone in the network, and this view lets a reader watch that
zone sit at `1/1` turn after turn and identify it immediately — something
the raw movement lines hide. Colors are disabled automatically when the
output is not a terminal, and `--no-color` forces plain text.

### Animated window (pygame)

`--pygame` opens a real window where the drones **glide** between zones
instead of jumping, so waiting and queueing are visible as movement
rather than something you infer from numbers.

```bash
python3 main.py maps/01_maze_nightmare.txt --pygame
```

Controls: `space` play/pause, `left`/`right` step one turn, `r` restart,
`+`/`-` speed, `q` quit. `--speed` sets the starting pace, which is
useful when demonstrating: one turn takes about 0.8s at `1.0`, and
`--speed 0.25` gives roughly 3s per turn, slow enough to narrate.

```bash
python3 main.py maps/02_capacity_hell.txt --pygame --speed 0.25
``` The layout is scaled from the map coordinates to
fit the window, each zone shows `drones/capacity`, a full zone gets a
yellow halo, and the movement line of the current turn runs along the
bottom.

pygame draws pixels and knows nothing about graphs, so it does not fall
under the "no library that helps with graph logic" constraint. It is also
an **optional** dependency, imported in one place only: without it the
program prints a hint and the terminal and HTML views still work.

## Correctness

`validator.py` re-derives the whole run from the printed movement lines
and the map alone, sharing no code with the engine. It checks that every
move follows a real connection, that a drone moves at most once per turn,
that in-flight drones land exactly when they must, that restricted zones
are never entered in one turn, that blocked zones are never entered, and
that no zone or connection ever exceeds its capacity.

```bash
make check      # solve every provided map and validate the output
```

This caught a real bug: a drone was landing from a restricted transit and
moving onward in the *same* turn, which made `02_circular_loop` report 9
turns — below the true optimum of 15.

## Performance

All results below are produced by `make check` and independently
validated by `validator.py`.

| Map | Drones | Target | Result |
| --- | --- | --- | --- |
| `01_linear_path` | 2 | ≤ 6 | **4** |
| `02_simple_fork` | 4 | ≤ 8 | **4** |
| `03_basic_capacity` | 4 | ≤ 6 | **4** |
| `01_dead_end_trap` | 5 | ≤ 12 | **8** |
| `02_circular_loop` | 6 | ≤ 15 | **15** |
| `03_priority_puzzle` | 5 | ≤ 12 | **7** |
| `01_maze_nightmare` | 8 | ≤ 30 | **13** |
| `02_capacity_hell` | 12 | ≤ 35 | **16** |
| `03_ultimate_challenge` | 15 | ≤ 45 | **26** |
| `01_the_impossible_dream` | 25 | 45 (record) | **43** |

Every target is met or beaten, and the challenger map beats the reference
record of 45 by two turns.

Two of these are provably optimal rather than merely good:

- `01_linear_path` — 4 turns equals `L + n − 1` with `L = 3`.
- `02_circular_loop` — 15 turns. The only exit is `exit_point`, a
  restricted zone with capacity 1. A drone lands there on one turn and
  can only leave on the next, so it accepts one drone every **two**
  turns: arrivals land on turns 5, 7, 9, 11, 13, 15. 15 is the floor,
  not a shortfall.
- `01_the_impossible_dream` — 43 turns. `start-gate_hell1` is the only
  connection leaving the start and `gate_hell1` holds one drone, so one
  drone departs per turn: the 25th leaves on turn 25. The cheapest route
  is 19 turns, and `final_torture2..5` are all capacity 1, so drones
  arrive one per turn. `19 + 25 − 1 = 43` is therefore a hard lower
  bound, and the solver reaches it — the goal receives an arrival on
  every single turn from 19 to 43 with no stall.

## Resources

- Dijkstra's algorithm — <https://en.wikipedia.org/wiki/Dijkstra%27s_algorithm>
- Maximum flow and edge-disjoint paths (the theory behind spreading
  drones over several routes) —
  <https://en.wikipedia.org/wiki/Edmonds%E2%80%93Karp_algorithm>
- `re` module documentation — <https://docs.python.org/3/library/re.html>
- PEP 484 (type hints) and PEP 257 (docstrings)
- mypy documentation — <https://mypy.readthedocs.io/>

### Use of AI

> Replace this section with what you actually did — it is graded, and an
> inaccurate description is worse than an honest one.

AI was used for:

- discussing the overall structure of the project and the order in which
  to build it
- drafting the first version of the parser and the data model, which was
  then reviewed line by line, tested against all provided maps and
  against hand-written invalid maps, and corrected (two rules had to be
  removed or fixed: a validation rule that the subject does not state,
  and comment stripping that broke on `#` inside metadata)

AI was **not** used to produce code that was submitted without being
read, tested and understood.
