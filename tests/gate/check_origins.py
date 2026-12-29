"""Check that each gate in a netlist names the right source lines.

    python3 tests/gate/check_origins.py SYNTH ABC LIBERTY... --ir FILES [--map OPTIONS]

The graph that `synth map` hands to ABC says which IR nodes each AND came from. This script simulates that
graph and the finished netlist with the same random inputs. A gate that computes the same function as some
AND, or its inverse, has to name a line of a node that made such an AND. Restructuring also creates gates
that compute something new. No line is exactly right for those, so the first line that such a gate names
only has to belong to logic that shares an input and an output with it.

The check fails if a gate names no line, or if fewer than 98% of the first kind or 95% of the second are right.

It also reports how often the origins that ABC itself carried through agree with the simulation.
"""

import argparse
import random
import re
import struct
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check_netlists import cell_models, map_design

# With 6000, some signals in the decoder of Ibex looked the same without being so.
PATTERNS = 24000
MASK = (1 << PATTERNS) - 1
# A signal that changes less often than this could match another by accident.
RARE = 12
# The shares that have to be right. Signals that hardly ever change can't all be recognized.
RIGHT, NEAR = 0.98, 0.95


class Graph:
    """An AIGER file with origins."""

    def __init__(self, path: Path):
        data = path.read_bytes()
        end = data.index(b"\n")
        _, _, inputs, _, outputs, ands = data[:end].split()[:6]
        self.inputs = int(inputs)
        at = end + 1
        self.outputs = []
        for _ in range(int(outputs)):
            end = data.index(b"\n", at)
            self.outputs.append(int(data[at:end]))
            at = end + 1
        self.ands: dict[int, tuple[int, int]] = {}

        def number() -> int:
            nonlocal at
            value = shift = 0
            while True:
                byte = data[at]
                at += 1
                value |= (byte & 127) << shift
                if byte < 128:
                    return value
                shift += 7

        for k in range(int(ands)):
            v = self.inputs + 1 + k
            left = 2 * v - number()
            self.ands[v] = (left, left - number())
        self.names = []
        while data[at : at + 1] == b"i":
            end = data.index(b"\n", at)
            self.names.append(data[at:end].decode().split(" ", 1)[1])
            at = end + 1
        assert data[at : at + 1] == b"c", "no extensions"
        at += 1
        self.origins: dict[int, list[int]] = {}
        while at < len(data) and data[at : at + 1] != b"\n":
            kind = data[at : at + 1]
            (size,) = struct.unpack(">I", data[at + 1 : at + 5])
            if kind == b"y":
                words = struct.unpack(f"<{size // 4}i", data[at + 5 : at + 5 + size])
                assert words[0] == -2, "the origins are in the old format"
                place = 1
                for v in range(self.inputs + 1 + int(ands)):
                    count = words[place]
                    self.origins[v] = [x // 2 for x in words[place + 1 : place + 1 + count]]
                    place += 1 + count
                assert place == len(words)
            at += 5 + size

    def simulate(self, inputs: list[int]) -> list[int]:
        values = [0, *inputs]
        for left, right in self.ands.values():
            values.append(
                (values[left >> 1] ^ (MASK if left & 1 else 0)) & (values[right >> 1] ^ (MASK if right & 1 else 0))
            )
        return values


def key(value: int) -> int | None:
    """The same for a signal and its inverse."""
    ones = value.bit_count()
    return min(value, value ^ MASK) if RARE < ones < PATTERNS - RARE else None


def cell_functions(models: str) -> dict[str, tuple]:
    """For each cell, code that computes its outputs from a dictionary of its inputs."""
    out = {}
    for text in re.findall(r"^module .*?^endmodule", models, re.MULTILINE | re.DOTALL):
        name = re.match(r"module \\?(\w+)", text)[1]
        if "always" in text:
            continue
        waiting, assigns, known = re.findall(r"assign (\w+) = (.*);", text), [], set(re.findall(r"input (\w+);", text))
        while waiting:
            ready = [
                a for a in waiting if known.issuperset(re.findall(r"\b[A-Za-z_]\w*", re.sub(r"1'h[01]", "", a[1])))
            ]
            if not ready:
                break
            assigns += ready
            known |= {t for t, _ in ready}
            waiting = [a for a in waiting if a not in ready]
        # This runs as Python, so nothing but names and operators may get through.
        assert all(re.fullmatch(r"(?:\w|1'h[01]|[ ~&|^()])+", e) for _, e in assigns), f"unexpected logic in {name}"
        body = "\n".join(
            f"{t} = {re.sub(r'1.h([01])', lambda m: 'M' if m[1] == '1' else '0', e).replace('~', 'M ^ ')}"
            for t, e in assigns
        )
        out[name] = (compile(body, name, "exec"), re.findall(r"output (\w+);", text))
    return out


def lines_of(ir: str) -> list[list[str]]:
    """The source ranges of each IR node, with the main one first."""
    files = {k: f for k, f in re.findall(r'^file (\d+) "(.*)"', ir, re.MULTILINE)}
    places = {k: f"{files[f]}:{rest}" for k, f, rest in re.findall(r"^src (\d+) = (\d+):(\S+)", ir, re.MULTILINE)}
    out = []
    # `synth` counts nodes in the order of the file.
    for main, others in re.findall(r"^ *%\d+ = .* !(\d+)(?: \((.*?)\))?$", ir, re.MULTILINE):
        out.append([places[main], *(places[o] for o in others.split(", ") if o)])
    assert len(out) == len(re.findall(r"^ *%\d+ =", ir, re.MULTILINE)), "a node has no source"
    return out


def ratio(part: int, whole: int) -> str:
    return f"{100 * part / whole:5.1f}%" if whole else "    -"


def check(options: argparse.Namespace, models: str, path: Path) -> tuple[str, int]:
    ir = path.read_text()
    lines = lines_of(ir)
    functions = cell_functions(models)
    with tempfile.TemporaryDirectory() as name:
        done = map_design(options, path, Path(f"{name}/out.v"), "--work", f"{name}/work")
        assert done.returncode == 0, done.stderr
        files = Path(re.search(r"^chosen .* files (\S+)", done.stdout, re.MULTILINE)[1])
        before, after = Graph(files / "logic.xaig"), Graph(files / "mapped.xaig")
        netlist = Path(f"{name}/out.v").read_text()

    assert before.origins, "no origins"
    random.seed(7)
    inputs = []
    for _ in range(before.inputs):
        # Wide gates only change if some patterns have mostly ones, and some mostly zeros.
        x, y, z = (random.getrandbits(PATTERNS) for _ in range(3))
        third = PATTERNS // 3
        low, high = (1 << third) - 1, ((1 << third) - 1) << third
        inputs.append(((x & y & z) & low) | ((x | y | z) & high) | (x & ~(low | high)))
    values = before.simulate(inputs)
    truth: dict[int, set[int]] = defaultdict(set)
    for v in range(1, len(values)):
        if (k := key(values[v])) is not None:
            truth[k].update(before.origins[v])

    # Which inputs each AND depends on, and which outputs it reaches, as bit sets, joined for each IR node.
    support = [0] + [1 << k for k in range(before.inputs)]
    for left, right in before.ands.values():
        support.append(support[left >> 1] | support[right >> 1])
    reach = [0] * len(support)
    for k, o in enumerate(before.outputs):
        reach[o >> 1] |= 1 << k
    for v in reversed(before.ands):
        for o in before.ands[v]:
            reach[o >> 1] |= reach[v]
    # Logic that the RTL repeats can end up as one gate, which then works for every copy.
    shared: dict[int, int] = defaultdict(int)
    for v, value in enumerate(values):
        shared[min(value, value ^ MASK)] |= reach[v]
    node_support, node_reach = defaultdict(int), defaultdict(int)
    for v in range(1, len(values)):
        for o in before.origins[v]:
            node_support[o] |= support[v]
            node_reach[o] |= shared[min(values[v], values[v] ^ MASK)]
    # Output values, to find where the netlist's gates end up.
    ends: dict[int, int] = defaultdict(int)
    for k, o in enumerate(before.outputs):
        value = values[o >> 1]
        ends[min(value, value ^ MASK)] |= 1 << k

    # The netlist.
    net_of_input, instances, problems, silent = {}, [], [], 0
    for source, hint, cell, instance, pins in re.findall(
        r'^  \(\* src = "([^"]*)"(.*?) \*\)\n  (\w+) \\(\S+) \((.*)\);$', netlist, re.MULTILINE
    ):
        nets = {p: n.strip() for p, n in re.findall(r"\.\\(\w+) \(((?:\\\S+ (?:\[\d+\])?)|1'b[01])\)", pins)}
        if not source:
            silent += 1
            problems.append(f"{instance} ({cell}) names no line")
        if register := re.search(r'register = "([^"]*)"', hint):
            # The output is always the last pin.
            net_of_input[register[1]] = list(nets.values())[-1]
        elif cell in functions:
            instances.append((source.split("|"), cell, instance, nets))
    net_value = {"1'b0": 0, "1'b1": MASK}
    net_support = {"1'b0": 0, "1'b1": 0}
    for k, n in enumerate(before.names):
        bit = re.fullmatch(r"(.*)(\[\d+\])", n)
        port = f"\\{bit[1]} {bit[2]}" if bit else f"\\{n}"
        for net in (net_of_input.get(n), port, f"\\{n}"):
            if net:
                net_value.setdefault(net, inputs[k])
                net_support.setdefault(net, 1 << k)
    waiting, order = instances, []
    while waiting:
        later = []
        for x in waiting:
            code, outputs = functions[x[1]]
            pins = {p: net_value.get(n) for p, n in x[3].items() if p not in outputs}
            if None in pins.values():
                later.append(x)
                continue
            scope = {"M": MASK, **pins}
            exec(code, {"__builtins__": {}}, scope)  # noqa: S102 (cell_functions checks what this can contain)
            for p in outputs:
                if p in x[3]:
                    net_value[x[3][p]] = scope[p] & MASK
                    net_support[x[3][p]] = 0
                    for q in pins:
                        net_support[x[3][p]] |= net_support[x[3][q]]
                    order.append((x, x[3][p]))
        assert len(later) < len(waiting), f"nothing drives an input of {later[0][2]}: {later[0][3]}"
        waiting = later
    # Which outputs each net reaches.
    net_reach: dict[str, int] = defaultdict(int)
    for (_, cell, _, nets), net in reversed(order):
        value = net_value[net]
        net_reach[net] |= ends.get(min(value, value ^ MASK), 0)
        for p, n in nets.items():
            if p not in functions[cell][1]:
                net_reach[n] |= net_reach[net]

    nodes_at: dict[str, set[int]] = defaultdict(set)
    for k, places in enumerate(lines):
        for p in places:
            nodes_at[p].add(k)
    same = right = new = related = 0
    for (source, cell, instance, nets), net in order:
        found = truth.get(k) if (k := key(net_value[net])) is not None else None
        # A tie cell has no function to go by. It only has to name a line.
        if not source[0] or all(p in functions[cell][1] for p in nets):
            continue
        if found:
            same += 1
            allowed = {p for o in found for p in lines[o]}
            if source[0] in allowed:
                right += 1
            else:
                problems.append(f"{instance} ({cell}) says {source[0]}, and it computes {sorted(allowed)[:3]}")
        elif not net_reach[net] and key(net_value[net]) is None:
            # It hardly ever changes, so the simulation can't say where it goes.
            pass
        else:
            new += 1
            if any(node_support[o] & net_support[net] and node_reach[o] & net_reach[net] for o in nodes_at[source[0]]):
                related += 1
            else:
                problems.append(f"{instance} ({cell}) says {source[0]}, which has nothing to do with it")

    abc_same = abc_right = 0
    for v, value in enumerate(after.simulate(inputs)):
        if v in after.ands and (k := key(value)) is not None and k in truth and after.origins.get(v):
            abc_same += 1
            allowed = {p for o in truth[k] for p in lines[o]}
            abc_right += lines[after.origins[v][0]][0] in allowed
    text = (
        f"{path.stem:24} {len(order):6} {ratio(same, len(order))} {ratio(right, same)} {ratio(related, new)}   {ratio(abc_right, abc_same)}"
        + "".join(f"\n    {p}" for p in problems[:5])
        + (f"\n    and {len(problems) - 5} more" if len(problems) > 5 else "")
    )
    is_good = silent == 0 and right >= RIGHT * same and related >= NEAR * new
    return text, int(not is_good)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("synth")
    parser.add_argument("abc")
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--ir", nargs="+", required=True)
    parser.add_argument("--map", default="")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        models = cell_models(options.liberty, Path(directory))
    print(
        f"{'':24} {'':6} {'same':>6} {'right':>6} {'new,':>6}   {'ABC,':>6}\n{'':24} {'gates':>6} {'func.':>6} {'line':>6} {'near':>6}   {'right':>6}"
    )
    failures = 0
    with ProcessPoolExecutor(5) as pool:
        for text, count in pool.map(partial(check, options, models), map(Path, options.ir)):
            print(text, flush=True)
            failures += count
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
