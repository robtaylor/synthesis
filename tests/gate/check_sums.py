"""Check the sums that the proofs of netlists take as a reference against Python's own integers.

    python3 tests/gate/check_sums.py

`sums.py` builds them like the mapper does, so a mistake in both would make a wrong netlist pass. This makes up modules
with products, constants, selects, and sums inside of sums, and compares their bits for a few inputs each.
"""

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "importer/tests"))

from ir_to_verilog import convert
from sums import build_sums


def cut(value: int, width: int, signed: bool) -> int:
    """The number that the low bits of `value` stand for."""
    value &= (1 << width) - 1
    return value - (1 << width) if signed and value >> (width - 1) else value


class Made:
    """A made-up module, with the smallest and largest value of each of its values."""

    def __init__(self, choose: random.Random):
        self.choose = choose
        self.lines: list[str] = []
        self.ranges: list[tuple[int, int]] = []
        self.steps: list[tuple] = []
        for _ in range(choose.randint(2, 5)):
            width, signed = choose.randint(1, 8), choose.random() < 0.5
            self.add(f'input "i{len(self.lines)}"', width, signed, ("input", width, signed))
        for _ in range(choose.randint(1, 4)):
            self.add_sum()
            if choose.random() < 0.5:
                width, signed = choose.randint(1, 20), choose.random() < 0.5
                last = len(self.lines) - 1
                self.add("wrap", width, signed, ("wrap", width, signed, last), f" %{last}")
            if choose.random() < 0.3:
                self.add_choice()
        last = len(self.lines) - 1
        self.text = "\n".join(['module "t" {', *self.lines, f'  output "o" %{last}', "}"])

    def add(self, op: str, width: int, signed: bool, step: tuple, rest: str = "", typed: bool = True) -> None:
        kind = f" {'s' if signed else 'u'}{width}" if typed else ""
        self.lines.append(f"  %{len(self.lines)} = {op}{kind}{rest}")
        self.ranges.append((-(1 << width - 1), (1 << width - 1) - 1) if signed else (0, (1 << width) - 1))
        self.steps.append(step)

    def add_choice(self) -> None:
        """Some bits of a choice between the last value and another, with one more in front."""
        last, other = len(self.lines) - 1, self.choose.randrange(len(self.lines))
        width, signed = self.choose.randint(2, 12), self.choose.random() < 0.5
        self.add("slice", 1, False, ("slice", 1, False, other, 0), f" %{other}, 0")
        for k in (last, other):
            if self.choose.random() < 0.3:
                low = -(1 << width - 1) if signed else 0
                n = self.choose.randrange(low, low + (1 << width))
                self.add("const", width, signed, ("const", width, signed, n), f" {n}")
            else:
                self.add("wrap", width, signed, ("wrap", width, signed, k), f" %{k}")
        self.add(
            "mux", width, signed, ("mux", width, signed, last + 1), f" %{last + 1}, %{last + 2}, %{last + 3}", False
        )
        low = self.choose.randrange(width)
        self.add("slice", width - low, False, ("slice", width - low, False, last + 4, low), f" %{last + 4}, {low}")
        rest = f" %{last + 1}, %{last + 5}"
        self.add("concat", width - low + 1, False, ("concat", width - low + 1, False, last + 1, last + 5), rest, False)

    def factor(self) -> tuple[str, int]:
        """A value, mostly one of the last, or a constant."""
        if self.choose.random() < 0.2:
            n = self.choose.randint(-40, 40)
            return str(n), n
        k = max(self.choose.randrange(len(self.lines)) for _ in range(2))
        return f"%{k}", k

    def add_sum(self) -> None:
        terms, low, high = [], 0, 0
        for _ in range(self.choose.randint(1, 4)):
            minus = self.choose.random() < 0.4
            factors = [self.factor() for _ in range(self.choose.randint(1, 2))]
            ends = [1]
            for text, n in factors:
                ends = [a * b for a in ends for b in (self.ranges[n] if text[0] == "%" else (n,))]
            ends = [-e if minus else e for e in ends]
            low, high = low + min(ends), high + max(ends)
            terms.append((minus, factors))
        # The type of a sum has to hold every value it can have.
        signed = low < 0
        width = max(1, high.bit_length() + signed, (-low - 1).bit_length() + 1 if signed else 0)
        text = ", ".join(f"{'-' if m else '+'} {' * '.join(t for t, _ in f)}" for m, f in terms)
        self.add("sum", width, signed, ("sum", width, signed, terms), f" [{text}]")

    def values(self, inputs: list[int]) -> list[int]:
        """What each value is for these inputs."""
        out: list[int] = []
        for kind, width, signed, *rest in self.steps:
            if kind == "input":
                value = inputs[len(out)]
            elif kind == "wrap":
                value = out[rest[0]]
            elif kind == "const":
                value = rest[0]
            elif kind == "slice":
                value = out[rest[0]] >> rest[1]
            elif kind == "mux":
                value = out[rest[0] + (1 if out[rest[0]] else 2)]
            elif kind == "concat":
                value = out[rest[0]] << (width - 1) | out[rest[1]]
            else:
                value = 0
                for minus, factors in rest[0]:
                    product = 1
                    for text, n in factors:
                        product *= out[n] if text[0] == "%" else n
                    value += -product if minus else product
            out.append(cut(value, width, signed))
            assert kind != "sum" or out[-1] == value
        return out


def bit(known: dict[str, int], name: str) -> int:
    if name[0] == "~":
        return 1 - bit(known, name[1:])
    return int(name[-1]) if name.startswith("1'b") else known[name]


def main() -> int:
    choose = random.Random(1)
    checked = {False: 0, True: 0}
    for _ in range(1500):
        made = Made(choose)
        for booth in checked:
            built: dict[str, str] = {}
            # Any order of the additions has to give the same sum. The mapper gives no levels for what it merges.
            levels = [[choose.randrange(30) for _ in range(s[1] * (choose.random() < 0.9))] for s in made.steps]

            def sums(lines: list, values: dict, more: tuple = (booth, levels), built: dict = built) -> dict[str, str]:
                built.update(build_sums(lines, values, *more))
                return built

            convert(made.text, sums=sums)
            for _ in range(6):
                inputs = [choose.getrandbits(s[1]) for s in made.steps if s[0] == "input"]
                values = made.values(inputs)
                known = {f"n${k}[{i}]": v >> i & 1 for k, v in enumerate(values) for i in range(made.steps[k][1])}
                for target, verilog in built.items():
                    *gates, total = verilog.splitlines()
                    for line in gates:
                        name, a, op, b = re.fullmatch(r"wire (\S+) = (\S+) ([&^]) (\S+);", line).groups()
                        x, y = bit(known, a), bit(known, b)
                        known[name] = x & y if op == "&" else x ^ y
                    bits = [bit(known, b) for b in re.search(r"\{(.*)\};$", total)[1].split(", ")]
                    got = sum(b << i for i, b in enumerate(reversed(bits)))
                    k = int(target[1:])
                    # The wire has one more bit than the value, for the sign.
                    if got != values[k] & (1 << len(bits)) - 1:
                        print(f"%{k} is {values[k]}, but the sum gives {got} for {inputs} in\n{made.text}")
                        return 1
                    checked[booth] += 1
    assert min(checked.values()) > 1000
    print(f"ok  {checked[False]} plain sums and {checked[True]} with Booth's digits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
