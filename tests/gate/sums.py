"""Sums and products in Verilog, built from single bits the way the mapper does it in `arith.blood`.

An equivalence check can't compare two multipliers that add their partial products in another order. So the reference
adds them like the mapper. Every step here keeps the exact value, modulo 2 to the number of columns. It doesn't have
to be the same as in the mapper for a proof to be right, only for it to finish.
"""

import re

ZERO, ONE = "1'b0", "1'b1"
# A number as its bits, lowest first, and whether the top one is a sign.
Number = tuple[list[str], bool]


def invert(a: str) -> str:
    return ONE if a == ZERO else ZERO if a == ONE else a[1:] if a[0] == "~" else f"~{a}"


class Gates:
    """New wires, each with a gate. Equal gates are shared."""

    def __init__(self, prefix: str):
        self.prefix = prefix
        self.lines: list[str] = []
        self.levels: dict[str, int] = {}
        self.known: dict[str, str] = {}

    def level(self, a: str) -> int:
        return self.levels.get(a.lstrip("~"), 0)

    def gate(self, a: str, op: str, b: str, cost: int) -> str:
        expr = " ".join((min(a, b), op, max(a, b)))
        if expr not in self.known:
            name = self.known[expr] = f"{self.prefix}{len(self.lines)}"
            self.lines.append(f"wire {name} = {expr};")
            self.levels[name] = max(self.level(a), self.level(b)) + cost
        return self.known[expr]

    def both(self, a: str, b: str) -> str:
        if ZERO in (a, b) or a == invert(b):
            return ZERO
        if a == ONE or a == b:
            return b
        return a if b == ONE else self.gate(a, "&", b, 1)

    def either(self, a: str, b: str) -> str:
        return invert(self.both(invert(a), invert(b)))

    def differ(self, a: str, b: str) -> str:
        if a in (ZERO, ONE):
            a, b = b, a
        if b in (ZERO, ONE):
            return a if b == ZERO else invert(a)
        flip = (a[0] == "~") != (b[0] == "~")
        a, b = a.lstrip("~"), b.lstrip("~")
        out = ZERO if a == b else self.gate(a, "^", b, 2)
        return invert(out) if flip else out


class Heap:
    """Bits to add, by weight. Everything is modulo 2 to the number of columns."""

    def __init__(self, width: int, gates: Gates, booth: bool):
        self.columns: list[list[str]] = [[] for _ in range(width)]
        self.constant, self.gates, self.booth = 0, gates, booth

    def push(self, column: int, bit: str, negative: bool) -> None:
        """Subtracting b is the same as adding !b and subtracting 1."""
        if column >= len(self.columns) or bit == ZERO:
            return
        weight = -(1 << column) if negative else 1 << column
        if bit == ONE:
            self.constant += weight
            return
        self.columns[column].append(invert(bit) if negative else bit)
        self.constant += weight if negative else 0

    def add(self, x: Number, shift: int, negative: bool) -> None:
        bits, signed = x
        for i, bit in enumerate(bits):
            self.push(i + shift, bit, negative != (signed and i + 1 == len(bits)))

    def add_scaled(self, x: Number, factor: int, negative: bool) -> None:
        """Adds a number times a constant, with digits -1, 0 and 1."""
        shift = 0
        while factor:
            if factor & 1:
                digit = 2 - (factor & 3)
                self.add(x, shift, negative != (digit < 0))
                factor -= digit
            factor >>= 1
            shift += 1

    def add_product(self, x: Number, y: Number, negative: bool) -> None:
        if len(y[0]) > len(x[0]):
            x, y = y, x
        if self.booth and len(y[0]) > 3:
            self.add_booth(x, y, negative)
            return
        for j, b in enumerate(y[0]):
            is_top = y[1] and j + 1 == len(y[0])
            for i, a in enumerate(x[0]):
                if i + j < len(self.columns):
                    is_sign = x[1] and i + 1 == len(x[0])
                    self.push(i + j, self.gates.both(a, b), negative != (is_top != is_sign))

    def add_booth(self, x: Number, y: Number, negative: bool) -> None:
        """Each pair of bits of `y` chooses -2, -1, 0, 1 or 2 times `x`."""
        gates = self.gates

        def bit(n: Number, i: int) -> str:
            return n[0][i] if 0 <= i < len(n[0]) else n[0][-1] if n[1] and i > 0 else ZERO

        wide = len(x[0]) + (not x[1])
        for d in range((len(y[0]) + (1 if y[1] else 2)) // 2):
            below, low, high = (bit(y, 2 * d + k) for k in (-1, 0, 1))
            one = gates.differ(low, below)
            two = gates.both(invert(one), gates.differ(high, low))
            for i in range(wide + 1):
                if 2 * d + i < len(self.columns):
                    chosen = gates.either(gates.both(one, bit(x, i)), gates.both(two, bit(x, i - 1)))
                    self.push(2 * d + i, gates.differ(chosen, high), negative != (i == wide))
            # The row was inverted, not negated, so it's one short.
            self.push(2 * d, high, negative)

    def rows(self) -> tuple[list[str], list[str]]:
        """Two numbers with the same sum. Each column adds the three bits that arrive first, until two are left."""
        gates = self.gates
        first, second = [], []
        for i, column in enumerate(self.columns):
            if self.constant >> i & 1:
                column.append(ONE)
        for i, column in enumerate(self.columns):
            bits = list(column)

            def earliest(bits: list[str] = bits) -> str:
                k = min(range(len(bits)), key=lambda k: gates.level(bits[k]))
                bits[k], bits[-1] = bits[-1], bits[k]
                return bits.pop()

            while len(bits) > 2:
                a, b, c = earliest(), earliest(), earliest()
                half = gates.differ(a, b)
                bits.append(gates.differ(half, c))
                if i + 1 < len(self.columns):
                    self.columns[i + 1].append(gates.either(gates.both(a, b), gates.both(half, c)))
            bits += [ZERO] * (2 - len(bits))
            first.append(bits[0])
            second.append(bits[1])
        return first, second


def prefix_steps(arrival: list[int]) -> list[tuple[int, int, int]]:
    """The steps of the fastest prefix adder: each one joins the bits `top..split` and `split-1..bottom`.

    Every carry takes as few new steps as it can without being late.
    """
    deadline = max(arrival, default=0)
    while (steps := schedule(arrival, deadline)) is None:
        deadline += 1
    return steps


def schedule(arrival: list[int], deadline: int) -> list[tuple[int, int, int]] | None:
    """The steps if every carry has to be there by `deadline`, or None if there's no way."""
    ready = {(i, i): t for i, t in enumerate(arrival)}
    steps = []
    never = 1_000_000
    for top in range(1, len(arrival)):
        plans: dict[tuple[int, int], tuple[int, int]] = {}

        def plan(bottom: int, deadline: int, top: int = top, plans: dict = plans) -> tuple[int, int]:
            """How many new steps this needs, and where to split."""
            if ready.get((top, bottom), never) <= deadline:
                return 0, 0
            if top == bottom or deadline == 0:
                return never, 0
            if (bottom, deadline) not in plans:
                best = never, 0
                for split in range(top, bottom, -1):
                    if ready.get((split - 1, bottom), never) < deadline:
                        cost = plan(split, deadline - 1)[0] + 1
                        if cost < best[0]:
                            best = cost, split
                        if cost <= 2:
                            break
                plans[bottom, deadline] = best
            return plans[bottom, deadline]

        if plan(0, deadline)[0] >= never:
            return None
        todo, bottom, left = [], 0, deadline
        while ready.get((top, bottom), never) > left:
            split = plan(bottom, left)[1]
            todo.append((split, bottom))
            bottom, left = split, left - 1
        for split, bottom in reversed(todo):
            ready[top, bottom] = max(ready[top, split], ready[split - 1, bottom]) + 1
            steps.append((top, split, bottom))
    return steps


def add(gates: Gates, x: list[str], y: list[str]) -> list[str]:
    """The sum of two numbers of the same width."""
    half = [gates.differ(a, b) for a, b in zip(x, y, strict=True)]
    # Whether each span makes a carry, and whether it passes one on.
    makes = {(i, i): gates.both(a, b) for i, (a, b) in enumerate(zip(x, y, strict=True))}
    passes = {(i, i): h for i, h in enumerate(half)}
    # A step is two levels of logic.
    arrival = [(max(gates.level(a), gates.level(b)) + 1) // 2 for a, b in zip(x, y, strict=True)]
    for top, split, bottom in prefix_steps(arrival[:-1]):
        high, low = (top, split), (split - 1, bottom)
        makes[top, bottom] = gates.either(makes[high], gates.both(passes[high], makes[low]))
        if bottom:
            passes[top, bottom] = gates.both(passes[high], passes[low])
    return [h if i == 0 else gates.differ(h, makes[i - 1, 0]) for i, h in enumerate(half)]


def build_sums(lines: list[list[str]], values: dict, booth: bool) -> dict[str, str]:
    """Verilog for each sum of more than two numbers, for `convert`. There's only one order to add two.

    `lines` has the tokens of each line of the IR, and `values` the type of each value.
    """
    nodes = {t[0]: t[2:] for t in lines if t[0] != "output"}
    uses: dict[str, int] = {}
    for t in lines:
        for a in t[1:]:
            uses[a] = uses.get(a, 0) + 1
    # About when each bit arrives. Only the order of the additions depends on it.
    levels: dict[str, list[int]] = {}

    def terms(target: str) -> list[tuple[bool, str, str]]:
        """The sign and the one or two factors of each term."""
        text = " ".join(nodes[target][2:-1])
        found = re.findall(r"([+-]) (%?-?\d+)(?: \* (%?-?\d+))?", text)
        assert sum(t in "+-" for t in nodes[target]) == len(found), text
        return [(sign == "-", a, b) for sign, a, b in found]

    def inner_sum(a: str, width: int) -> str:
        """The sum behind `a` if nothing else needs it. Cutting its value to `width` bits or more doesn't matter."""
        while a[0] == "%" and uses[a] == 1:
            if nodes[a][0] == "sum":
                return a
            if nodes[a][0] != "wrap" or values[a].width < width:
                return ""
            a = nodes[a][2]
        return ""

    def count(target: str) -> int:
        """How many numbers this adds, where a product is many."""
        width, total = values[target].width, 0
        for _, a, b in terms(target):
            inner = "" if b else inner_sum(a, width)
            total += count(inner) if inner else 3 if a[0] == b[:1] == "%" else 1
        return total

    def build(target: str) -> str:
        width, name = values[target].width, target[1:]
        gates = Gates(f"n${name}_")
        heap = Heap(width, gates, booth)

        def number(a: str) -> Number:
            bits = [f"n${a[1:]}[{k}]" for k in range(values[a].width)]
            gates.levels.update(zip(bits, levels[a]))
            return bits, values[a].signed

        def fill(target: str, negative: bool) -> None:
            for minus, a, b in terms(target):
                minus = minus != negative
                if b and a[0] == b[0] == "%":
                    heap.add_product(number(a), number(b), minus)
                elif a[0] == "%" and not b:
                    if inner := inner_sum(a, width):
                        fill(inner, minus)
                    else:
                        heap.add(number(a), 0, minus)
                elif "%" in (a + b):
                    value, factor = (a, b) if a[0] == "%" else (b, a)
                    heap.add_scaled(number(value), int(factor), minus)
                else:
                    heap.add_scaled(([ONE], False), int(a) * int(b or 1), minus)

        fill(target, False)
        bits = add(gates, *heap.rows())
        levels[target] = [gates.level(b) for b in bits]
        top = bits[-1] if values[target].signed else ZERO
        total = f"assign n${name} = {{{', '.join([top, *reversed(bits)])}}};"
        return "\n".join([*gates.lines, total])

    out = {}
    for target, (op, *args) in nodes.items():
        if op in ("mem", "inst"):
            continue
        width = values[target].width
        known = (a in levels or nodes[a][0] in ("mem", "inst") for a in args if a[0] == "%")
        assert op == "reg" or all(known), f"{target} uses a value that comes after it"
        if op == "sum":
            verilog = build(target)
            if count(target) > 2:
                out[target] = verilog
            continue
        operands = [a for a in args if a in levels and op != "reg"]

        def latest(k: int, operands: list[str] = operands) -> int:
            return max((levels[a][min(k, len(levels[a]) - 1)] for a in operands), default=0)

        if op == "mux":
            control, *sides = operands
            # A side that's constant needs fewer gates, and two of them none.
            varied = [a for a in sides if nodes[a][0] != "const"]
            levels[target] = [max(levels[control][0], latest(k, varied)) + len(varied) for k in range(width)]
        elif op in ("wrap", "and", "or", "xor", "not"):
            cost = {"and": 1, "or": 1, "xor": 2}.get(op, 0)
            levels[target] = [latest(k) + cost for k in range(width)]
        elif op == "slice":
            low = int(args[-1])
            levels[target] = [latest(low + k) for k in range(width)]
        elif op == "concat":
            levels[target] = [x for a in reversed(operands) for x in levels[a]]
            assert len(levels[target]) == width
        else:
            levels[target] = [max((x for a in operands for x in levels[a]), default=0)] * width
    return out
