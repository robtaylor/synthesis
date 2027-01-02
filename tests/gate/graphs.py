"""Logic as a graph of ANDs, and a check that two modules do the same, register by register."""

import json
import re
import time
from collections.abc import Callable, Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from check import DEEP_STACK, PROOFS, TIMED_OUT, run

# The name and the number of a bit.
Bit = tuple[str, int]
# What has to be the same: its name, and the literal on both sides.
Pair = tuple[str, int, int]
# How long to work on all outputs at once, and then on one word or bit.
TOGETHER, ALONE = 30, 20
CLOCKS = Path(__file__).with_name("clocks.v")


class Graph:
    """The logic of a design as ANDs of two literals, with every register cut into an input and an output."""

    def __init__(self, path: Path):
        data = path.read_bytes()
        line, at = data.split(b"\n", 1)[0].decode(), data.index(b"\n") + 1
        kind, largest, inputs, latches, outputs, ands = line.split()[:6]
        assert kind == "aig" and len(line.split()) == 6
        self.inputs, self.latches, self.ands = int(inputs), int(latches), int(ands)
        assert int(largest) == self.inputs + self.latches + self.ands

        def number() -> int:
            nonlocal at
            end = data.index(b"\n", at)
            value = int(data[at:end].split()[0])
            at = end + 1
            return value

        # What each register loads, and what each output is.
        self.next = [number() for _ in range(self.latches)]
        self.outputs = [number() for _ in range(int(outputs))]

        def difference() -> int:
            nonlocal at
            value = shift = 0
            while True:
                byte = data[at]
                at += 1
                value |= (byte & 127) << shift
                if byte < 128:
                    return value
                shift += 7

        self.gates = []
        for k in range(self.ands):
            left = 2 * (self.inputs + self.latches + k + 1) - difference()
            self.gates.append((left, left - difference()))

    def copy(self, into: dict[tuple[int, int], int], cut: int, start: list[int]) -> Callable[[int], int]:
        """Build the logic from the ANDs in `into`, and add those that are missing. Returns where each literal went.

        `start` has a literal for each input and then each register. The ANDs are numbered from `cut` + 1.
        """
        assert len(start) == self.inputs + self.latches
        new = [0, *start]
        for left, right in self.gates:
            a, b = new[left >> 1] ^ left & 1, new[right >> 1] ^ right & 1
            if a > b:
                a, b = b, a
            if a == 0 or a == b ^ 1:
                new.append(0)
            elif a == 1 or a == b:
                new.append(b)
            else:
                new.append(into.setdefault((a, b), 2 * (cut + 1 + len(into))))
        return lambda literal: new[literal >> 1] ^ literal & 1


def write_graph(path: Path, cut: int, gates: list[tuple[int, int]], outputs: list[int]) -> None:
    """Write what `outputs` need, with every register as an input."""
    needed = {literal >> 1 for literal in outputs}
    for k in range(len(gates) - 1, -1, -1):
        if cut + 1 + k in needed:
            needed |= {gates[k][0] >> 1, gates[k][1] >> 1}
    place = {k: k for k in range(cut + 1)}
    body = bytearray()

    def difference(value: int) -> None:
        while value > 127:
            body.append(value & 127 | 128)
            value >>= 7
        body.append(value)

    for k, (a, b) in enumerate(gates):
        if cut + 1 + k in needed:
            own = place[cut + 1 + k] = len(place)
            low, high = sorted(2 * place[x >> 1] | x & 1 for x in (a, b))
            difference(2 * own - high)
            difference(high - low)
    ports = "".join(f"{2 * place[x >> 1] | x & 1}\n" for x in outputs)
    count = len(place) - 1
    path.write_bytes(f"aig {count} {cut} 0 {len(outputs)} {count - cut}\n{ports}".encode() + body)


class Side:
    """One of the two modules, as a graph with names."""

    def __init__(self, graph: Graph, clocks: Graph, names: str, ports: dict, side: str):
        """`names` and `ports` are what Yosys writes with `write_aiger -map` and `write_json`.

        `clocks` is the same graph, but every register loads its own clock, as `clocks.v` makes it.
        """
        self.graph = graph
        self.clocks = clocks

        def places(kind: str) -> dict[Bit, int]:
            lines = re.findall(rf"^{kind} (\d+) (\d+) (.*)$", names, re.MULTILINE)
            found = {bit_of(name, int(k)): int(place) for place, k, name in lines}
            # Otherwise one of them wouldn't be compared.
            assert len(found) == len(lines), f"two {kind}s have the same name"
            return found

        self.inputs = places("input")
        # A signal without a driver is an input without a name.
        self.free = set(range(graph.inputs)) - set(self.inputs.values())
        for k in self.free:
            self.inputs[f"{side}'s own", k] = k
        self.literals = {bit: graph.outputs[k] for bit, k in places("output").items()}
        # The map leaves out the outputs that are constant.
        listed = [bit_of(n, k + p.get("offset", 0)) for n, p in ports.items() for k in range(len(p["bits"]))]
        assert len(set(listed)) == len(listed), "two ports have the same name"
        for name, port in ports.items():
            if port["direction"] != "input":
                for k, value in enumerate(port["bits"]):
                    bit = bit_of(name, k + port.get("offset", 0))
                    if value in ("0", "1"):
                        self.literals[bit] = int(value)
                    assert bit in self.literals, f"{name}[{k}] isn't in the map"
        # The latches of clock gates. Yosys models each one as a register that stores the output of the latch.
        self.stores: dict[int, list[tuple[int, int]]] = {}
        for k, literal in enumerate(graph.next):
            self.stores.setdefault(literal >> 1, []).append((k, literal & 1))

    def register_behind(self, bit: Bit, known: Collection[int]) -> tuple[int, int] | None:
        """The one register that an output shows, and whether it's inverted. A reset can be in between.

        Registers in `known` only count if there's no other.
        """
        literal = self.literals[bit]
        if bit[0].startswith("held$"):
            found = self.stores.get(literal >> 1, [])
            return (found[0][0], found[0][1] ^ literal & 1) if len(found) == 1 else None
        first = self.graph.inputs + self.graph.latches + 1
        found, seen, todo = set(), set(), [literal]
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            # A register and its reset need less than this.
            if len(seen) > 200:
                return None
            if x >> 1 >= first:
                todo += [y ^ x & 1 for y in self.graph.gates[(x >> 1) - first]]
            elif x >> 1 > self.graph.inputs:
                found.add(((x >> 1) - self.graph.inputs - 1, x & 1))
        if len(found) > 1:
            found = {f for f in found if f[0] not in known}
        return found.pop() if len(found) == 1 else None


def bit_of(name: str, k: int) -> Bit:
    """Yosys gives a bit that has its own wire as `x[3]`, and otherwise the bit 3 of `x`."""
    own = re.fullmatch(r"(.*)\[(\d+)\]", name)
    return (own[1], int(own[2])) if own and k in (0, int(own[2])) else (name, k)


def read_side(commands: str, stem: Path, seconds: int) -> Side | str:
    """The module that these Yosys commands read, or what went wrong."""
    graph, clocks, names, clock_names, ports = (
        stem.with_suffix(x) for x in (".aig", ".clocks.aig", ".map", ".clocks.map", ".json")
    )
    script = (
        f"{commands}; techmap; dffunmap; setundef -zero; aigmap; setattr -unset init; design -save whole; "
        f"techmap -max_iter 1 -map {CLOCKS}; write_aiger -map {names} {graph}; select o:*; write_json -selected {ports}; "
        f"design -load whole; techmap -max_iter 1 -D CLOCKS -map {CLOCKS}; write_aiger -map {clock_names} {clocks}"
    )
    with PROOFS:
        done = run(*DEEP_STACK, "yosys", "-q", "-p", script, seconds=seconds)
    if done.returncode:
        return "" if done.returncode == TIMED_OUT else f"Yosys fails: {done.stderr[-500:]}"
    if names.read_text() != clock_names.read_text():
        return "Yosys numbers the two graphs of a module in different ways"
    (module,) = [m for m in json.loads(ports.read_text())["modules"].values() if m["ports"]]
    return Side(Graph(graph), Graph(clocks), names.read_text(), module["ports"], stem.name)


def pair_registers(gold: Side, gate: Side) -> dict[int, tuple[Bit, int | None, int]]:
    """For each register of `gold`, its name and the register in `gate` with that name, or None for a constant.

    The number after it is whether it's inverted, or the constant. These are only guesses, which `Comparison` proves.
    """
    found: dict[int, tuple[Bit, int | None, int]] = {}
    used: set[int] = set()
    todo = [b for b in gate.literals if b in gold.literals]
    while True:
        # A reset can come from another register, which has to be found first.
        before, taken, left = set(found), set(used), []
        for bit in todo:
            own, other = gold.register_behind(bit, before), gate.register_behind(bit, taken)
            value = gate.literals[bit]
            if not own or value > 1 and not other:
                left.append(bit)
            elif own[0] not in found:
                found[own[0]] = (bit, other[0], own[1] ^ other[1]) if other else (bit, None, value ^ own[1])
                used |= {other[0]} if other else set()
        if len(found) == len(before):
            return found
        todo = left


class Different(Exception):
    """The modules don't do the same."""


def equivalent(
    abc: str, cut: int, ands: list[tuple[int, int]], pairs: list[Pair], stem: Path, limit: float, deadline: float
) -> bool:
    """Whether ABC proves that these literals of one graph are equal, within `limit` seconds and before the deadline.

    The ANDs are numbered from `cut` + 1, and all before that can have any value.
    """
    pairs = [p for p in pairs if p[1] != p[2]]
    if not pairs:
        return True
    if time.monotonic() >= deadline:
        return False
    first = cut + 1
    needed = {x >> 1 for p in pairs for x in p[1:]} | {0}
    todo = list(needed)
    while todo:
        v = todo.pop()
        if v >= first:
            more = {x >> 1 for x in ands[v - first]} - needed
            needed |= more
            todo += more
    inputs = sorted(v for v in needed if 0 < v < first)
    own = sorted(v for v in needed if v >= first)
    place = {v: k for k, v in enumerate([0, *inputs, *own])}

    def moved(x: int) -> int:
        return 2 * place[x >> 1] | x & 1

    gates = [(moved(a), moved(b)) for a, b in (ands[v - first] for v in own)]
    sides = [stem.with_name(f"{stem.name}.{k}.aig") for k in (1, 2)]
    for k, path in enumerate(sides):
        write_graph(path, len(inputs), gates, [moved(p[k + 1]) for p in pairs])
    with PROOFS:
        seconds = min(limit, deadline - time.monotonic())
        if seconds <= 0:
            return False
        done = run(abc, "-s", "-c", f"&r {sides[0]}; &cec -C 100000 {sides[1]}", seconds=seconds)
    for path in sides:
        path.unlink()
    if "Networks are equivalent" in done.stdout:
        return True
    if "NOT EQUIVALENT" in done.stdout:
        which = re.search(r"zero-based number (\d+)", done.stdout)
        raise Different(f"different: {pairs[int(which[1])][0] if which else 'an output'}")
    assert done.returncode == TIMED_OUT or "UNDECIDED" in done.stdout, (
        f"ABC fails: {done.stdout[-300:]}{done.stderr[-300:]}"
    )
    return False


class Comparison:
    """All that has to be the same for `gate` to do what `gold` does, with the logic of both in one graph.

    Registers that are paired start with the same value. Then all outputs have to be the same, and what those registers
    load, and their clocks. All others can have any value.
    """

    def __init__(self, gold: Side, gate: Side, shown: Collection[Bit]):
        """`shown` has the outputs that aren't ports, but signals inside that help to pair the registers."""
        # The reference can lack a register that's always the same.
        if wrong := [b for b in gold.literals.keys() ^ gate.literals.keys() if b in gold.literals or b not in shown]:
            raise Different(f"only one side has {sorted(wrong)[:8]}")
        inputs = {b: 2 * (k + 1) for k, b in enumerate(sorted(gold.inputs.keys() | gate.inputs.keys()))}
        first = len(inputs) + 1
        self.cut = len(inputs) + gate.graph.latches + gold.graph.latches
        self.gates: dict[tuple[int, int], int] = {}

        def start(side: Side, registers: Iterable[int]) -> list[int]:
            places = {k: inputs[b] for b, k in side.inputs.items()}
            return [places[k] for k in range(side.graph.inputs)] + list(registers)

        pairs = pair_registers(gold, gate)
        # What the proof assumes: the register of the netlist for each name.
        self.assumed = {bit: (other, flip) for bit, other, flip in pairs.values()}
        self.constants = {bit: gate.literals[bit] for bit, other, _ in pairs.values() if other is None}
        own = [2 * (first + gate.graph.latches + k) for k in range(gold.graph.latches)]
        for k, (_, other, flip) in pairs.items():
            own[k] = flip if other is None else 2 * (first + other) ^ flip
        other_start = start(gate, (2 * (first + k) for k in range(gate.graph.latches)))
        right, right_clocks = (g.copy(self.gates, self.cut, other_start) for g in (gate.graph, gate.clocks))
        left, left_clocks = (g.copy(self.gates, self.cut, start(gold, own)) for g in (gold.graph, gold.clocks))
        # A register has to have the same number in both graphs of a side. Only those that an output shows are paired.
        for side, one, two in ((gate, right, right_clocks), (gold, left, left_clocks)):
            shows = zip(side.graph.outputs, side.clocks.outputs, strict=True)
            assert all(one(a) == two(b) for a, b in shows), "the registers of the two graphs are in another order"
        # A register that never changes has no value that the netlist could show.
        idle = {b for b in shown if b in gold.literals and (gold.literals[b] >> 1) - 1 in gold.free}
        self.pairs = [
            (f"{b[0]}[{b[1]}]", left(gold.literals[b]), right(gate.literals[b])) for b in gold.literals if b not in idle
        ]
        for k, ((name, bit), other, flip) in pairs.items():
            loads = flip if other is None else right(gate.graph.next[other]) ^ flip
            self.pairs.append((f"what {name}[{bit}] loads", left(gold.graph.next[k]), loads))
            # A constant needs no clock.
            if other is not None:
                clocks = left_clocks(gold.clocks.next[k]), right_clocks(gate.clocks.next[other])
                self.pairs.append((f"the clock of {name}[{bit}]", *clocks))
        self.list = list(self.gates)

    def check(self, abc: str, pairs: list[Pair], stem: Path, limit: float, deadline: float) -> bool:
        """Whether ABC proves these within `limit` seconds and before the deadline."""
        return equivalent(abc, self.cut, self.list, pairs, stem, limit, deadline)

    def prove_together(self, abc: str, stem: Path, deadline: float) -> bool:
        """Prove everything at once, if that doesn't take long."""
        # There can be another version to try, and then single words.
        limit = min(TOGETHER, (deadline - time.monotonic()) / 4)
        return self.check(abc, self.pairs, stem, limit, deadline)

    def prove_apart(self, abc: str, names: Collection[str] | None, stem: Path, deadline: float) -> list[str]:
        """Prove what's in `names`, or everything, word by word. Returns the names that weren't proved in time."""
        wanted = None if names is None else set(names)
        assert wanted is None or wanted <= {p[0] for p in self.pairs}
        pairs = [p for p in self.pairs if wanted is None or p[0] in wanted]
        words: dict[str, list[Pair]] = {}
        for p in pairs:
            words.setdefault(re.sub(r"\[\d+\](?= loads$|$)", "", p[0]), []).append(p)

        def one(item: tuple[int, list[Pair]]) -> list[str]:
            k, word = item
            if self.check(abc, word, stem.with_suffix(f".{k}"), ALONE, deadline):
                return []
            bits = enumerate(word) if len(word) > 1 else ()
            return [
                p[0] for i, p in bits if not self.check(abc, [p], stem.with_suffix(f".{k}-{i}"), ALONE, deadline)
            ] or ([] if len(word) > 1 else [word[0][0]])

        with ThreadPoolExecutor(8) as pool:
            return [name for names in pool.map(one, enumerate(words.values())) for name in names]
