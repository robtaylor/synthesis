"""Check every kind of timing arc against OpenSTA.

Usage: uv run tests/tech/compare_opensta.py SYNTH STA LIBERTY...

Each pair of pins with an arc gets one instance in a netlist, with its own random slew and load. They're
drawn from the range of the pair's own table, and about a quarter lie beyond its end. Both the single arcs
and the worst case that passes see are compared.
"""

import argparse
import math
import random
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import liberty_text

# OpenSTA works in single precision, which shows when terms of thousands of picoseconds cancel.
RELATIVE = 2e-6
ABSOLUTE = 1e-4
SLEWS = ("input_net_transition", "input_transition_time", "related_pin_transition")


def opensta(sta: Path, libraries: list[Path], queries: list[tuple], directions: dict, unit: float, work: Path) -> dict:
    ports, instances, script = [], [], []
    for n, (cell, start, end, slew, load) in enumerate(queries):
        wires = []
        for k, (pin, way) in enumerate(directions[cell].items()):
            if way not in ("input", "output"):
                continue
            ports.append(f"{way} p{n}_{k};")
            wires.append(f".{pin}(p{n}_{k})")
            if pin == start:
                script.append(f"set_input_transition {slew} [get_ports p{n}_{k}]")
            if pin == end:
                command = "set_load" if way == "output" else "set_input_transition"
                script.append(f"{command} {load} [get_ports p{n}_{k}]")
        instances.append(f"{cell} u{n} ({', '.join(wires)});")
    names = [p.split()[1].rstrip(";") for p in ports]
    netlist = work / "top.v"
    netlist.write_text(f"module top({', '.join(names)});\n" + "\n".join(ports + instances) + "\nendmodule\n")
    # Without this, a check is reported before the slew of its data is known.
    script.append("find_timing")
    for n, (_, start, end, _, _) in enumerate(queries):
        script.append(f'puts "QUERY {n}"\nreport_dcalc -from u{n}/{start} -to u{n}/{end} -digits 9')
        if directions[queries[n][0]][end] == "input":
            script.append(f"report_dcalc -min -from u{n}/{start} -to u{n}/{end} -digits 9")
    commands = work / "run.tcl"
    commands.write_text(
        "\n".join(f"read_liberty {p}" for p in libraries)
        + f"\nset_cmd_units -time ps -capacitance fF\nread_verilog {netlist}\nlink_design top\n"
        + "\n".join(script)
        + "\n"
    )
    done = subprocess.run([sta, "-no_splash", "-exit", commands], capture_output=True, text=True, check=True)
    (work / "sta.log").write_text(done.stdout)
    return parse_opensta(done.stdout, unit)


def parse_opensta(text: str, unit: float) -> dict:
    """The arcs of each query, in picoseconds. OpenSTA reports tables in the library's own unit."""
    out: dict[int, list] = defaultdict(list)
    query, kind, edges, delay = -1, "", ("", ""), 0.0
    letter = {"^": "r", "v": "f"}
    for line in text.splitlines():
        if line.startswith("QUERY"):
            query = int(line.split()[1])
        elif line.startswith("Arc type:"):
            kind = line.split(":")[1].strip()
        elif match := re.fullmatch(r"\S+ ([v^]) -> \S+ ([v^])", line):
            edges = (letter[match[1]], letter[match[2]])
        elif match := re.fullmatch(r"(Delay|Slew|Check) = (\S+)", line):
            value = float(match[2]) * unit
            if match[1] == "Delay":
                delay = value
            elif match[1] == "Slew":
                out[query].append(("delay", *edges, delay, value))
            elif kind in ("setup", "hold"):
                out[query].append((kind, *edges, value))
    return out


def ours(synth: Path, libraries: list[Path], queries: list[tuple], work: Path) -> dict:
    path = work / "queries.txt"
    path.write_text("".join(" ".join(map(str, q)) + "\n" for q in queries))
    out: dict[int, list] = defaultdict(list)
    for line in liberty_text.run(synth, "delays", path, *libraries).splitlines():
        words = [w for w in line.split() if w != "extrapolated"]
        out[int(words[0]) - 1].append((*words[1:4], *map(float, words[4:])))
    return out


def with_worst(arcs: list[tuple]) -> list[tuple]:
    """Adds the slowest delay and slew for each pair of edges."""
    worst: dict[tuple, tuple] = {}
    for kind, cause, effect, *values in arcs:
        if kind == "delay":
            old = worst.get((cause, effect), values)
            worst[cause, effect] = tuple(map(max, old, values))
    return arcs + [("worst", *edges, *values) for edges, values in worst.items()]


def draw(points: list[float], scale: int) -> float:
    """A random point on an axis, in picoseconds or femtofarads. Most are where the points are dense."""
    if len(points) < 2:
        return round(random.uniform(1, 100), 3)
    reach = 1.5 if random.random() < 0.15 else 1
    k = random.randrange(len(points) - 1)
    x = random.uniform(points[k], points[k + 1]) if reach == 1 else points[-1] * random.uniform(1, reach)
    return round(x * 10**scale, 4)


def sample(groups: list[liberty_text.Group], templates: dict, units: liberty_text.Units) -> tuple[float, float]:
    """The slew of the first pin, then the load, or the slew of the data for a setup or hold time."""
    table = next((t for g in groups for t in g.all(*liberty_text.DELAY, *liberty_text.CHECK)), None)
    axes = liberty_text.axes(table, templates) if table else {}
    slew = next((v for k, v in axes.items() if k in SLEWS), [])
    if "constrained_pin_transition" in axes:
        return draw(slew, units.time), draw(axes["constrained_pin_transition"], units.time)
    return draw(slew, units.time), draw(axes.get("total_output_net_capacitance", []), units.load)


def close(x: tuple, y: tuple) -> bool:
    return x[:3] == y[:3] and all(
        math.isclose(p, q, rel_tol=RELATIVE, abs_tol=ABSOLUTE) for p, q in zip(x[3:], y[3:], strict=True)
    )


def same(a: list, b: list) -> bool:
    if len(a) != len(b):
        return False
    left = list(b)
    for x in a:
        # Not by sorting: rounding can swap two arcs with almost the same delay.
        match = min((y for y in left if close(x, y)), key=lambda y: math.dist(x[3:], y[3:]), default=None)
        if match is None:
            return False
        left.remove(match)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("synth", type=Path)
    parser.add_argument("sta", type=Path)
    parser.add_argument("libraries", type=Path, nargs="+")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--keep", type=Path, help="keep the files here")
    options = parser.parse_args()

    random.seed(options.seed)
    directions, queries, scales, skipped, three_state = {}, [], set(), 0, 0
    for path in options.libraries:
        library = liberty_text.read(path)
        units = liberty_text.Units.of(library)
        scales.add(units.time)
        templates = liberty_text.templates(library)
        for cell in library.all("cell"):
            pins = liberty_text.pins(cell)
            directions[cell.label] = {name: pin.direction for name, pin in pins.items()}
            if any(pin.is_three_state for pin in pins.values()):
                three_state += 1
                continue
            for end, pin in pins.items():
                for start, groups in pin.related.items():
                    # Pulse widths, and arcs from another output, where OpenSTA sets the slew itself.
                    if start == end or pins[start].direction == "output":
                        skipped += start != end
                        continue
                    queries.append((cell.label, start, end, *sample(groups, templates, units)))
    assert len(scales) == 1, "the libraries must use one time unit"

    with tempfile.TemporaryDirectory() as scratch:
        work = options.keep or Path(scratch)
        work.mkdir(parents=True, exist_ok=True)
        theirs = opensta(options.sta, options.libraries, queries, directions, 10 ** scales.pop(), work)
        mine = ours(options.synth, options.libraries, queries, work)

    counts: dict[str, int] = defaultdict(int)
    wrong = []
    for n, query in enumerate(queries):
        theirs[n] = with_worst(theirs[n])
        for arc in theirs[n]:
            counts[arc[0]] += 1
        if not same(theirs[n], mine[n]):
            only_theirs = [x for x in theirs[n] if not any(close(x, y) for y in mine[n])]
            only_ours = [y for y in mine[n] if not any(close(x, y) for x in theirs[n])]
            wrong.append((query, only_theirs, only_ours))
    for query, a, b in wrong[:5]:
        print(f"differs: {query}\n  only in OpenSTA: {a}\n  only in synth:   {b}")
    print(f"{len(directions)} cells, {len(queries)} pin pairs, {len(wrong)} differ; compared {dict(counts)}")
    print(f"not compared: {skipped} pairs that start at an output, and {three_state} three-state cells")
    return 1 if wrong or not counts["delay"] else 0


if __name__ == "__main__":
    sys.exit(main())
