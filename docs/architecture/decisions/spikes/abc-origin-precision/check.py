"""Check whether ABC's origin sets name the right original nodes.

Usage: check.py DUMP LABEL

DUMP comes from `&origins` in an ABC built with abc-dump-origins.patch. It holds
two graphs: the original, where each AND node is its own origin, then the result
of the passes under test. Each graph starts with "G <object count>". The other
lines describe one object each, with its origins after the bar:

    I <node> <flag> |
    A <node> <fanin literal> <fanin literal> <is mapped cell> | <origin> ...
    O <node> <driver literal> <flag> |

A literal is a node number times two, plus one if inverted. Before mapping, the
mapped-cell flag is 1 for every node.
"""

import random
import sys
from pathlib import Path
from typing import NamedTuple

PATTERNS = 4096
MASK = (1 << PATTERNS) - 1


class Graph(NamedTuple):
    functions: dict[int, int]  # node -> simulated values, equal for complements
    origins: dict[int, set[int]]  # AND node -> origins
    cells: set[int]  # AND nodes that became mapped cells
    drivers: set[int]  # nodes that drive an output or register


def simulate(lines: list[str]) -> Graph:
    """Simulate one dumped graph. Inputs get the same patterns on every call."""
    rng = random.Random(1)
    values = {0: 0}
    origins, cells, drivers = {}, set(), set()

    def value(literal: int) -> int:
        return values[literal >> 1] ^ (MASK if literal & 1 else 0)

    for line in lines:
        record, _, origin_list = line.partition("|")
        kind, node, *fields = record.split()
        node = int(node)
        if kind == "I":
            values[node] = rng.getrandbits(PATTERNS)
        elif kind == "O":
            drivers.add(int(fields[0]) >> 1)
        else:
            left, right, is_cell = map(int, fields)
            values[node] = value(left) & value(right)
            origins[node] = {int(origin) for origin in origin_list.split()}
            if is_cell:
                cells.add(node)

    functions = {node: min(v, v ^ MASK) for node, v in values.items()}
    return Graph(functions, origins, cells, drivers)


def read_graphs(path: Path) -> list[Graph]:
    graphs: list[list[str]] = []
    for line in path.read_text().splitlines():
        if line.startswith("G "):
            graphs.append([])
        else:
            graphs[-1].append(line)
    return [simulate(lines) for lines in graphs]


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def main() -> None:
    dump, label = sys.argv[1:]
    original, result = read_graphs(Path(dump))

    originals_by_function: dict[int, set[int]] = {}
    for node in original.origins:
        originals_by_function.setdefault(original.functions[node], set()).add(node)

    covered = matchable = correct = 0
    named: set[int] = set()
    for node in result.cells:
        origins = result.origins[node]
        named |= origins
        covered += bool(origins)
        true_origins = originals_by_function.get(result.functions[node])
        if true_origins:
            matchable += 1
            correct += bool(true_origins & origins)

    nodes = original.origins.keys()
    print(
        f"{label}: {len(result.cells)} cells"
        f" | with an origin {percent(covered, len(result.cells))}"
        f" | true origin listed {percent(correct, matchable)} of {matchable}"
        f" | originals still named {percent(len(named & nodes), len(nodes))}"
        f" (output drivers are {percent(len(original.drivers & nodes), len(nodes))})"
    )


if __name__ == "__main__":
    main()
