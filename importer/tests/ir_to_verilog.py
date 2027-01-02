"""Convert IR text to Verilog, so that other tools can check what the importer wrote.

Written from docs/spec/ir-text-format.md and not from the importer. Every value becomes a
signed wire wide enough for its exact integer, so Verilog's own width rules can't interfere.
"""

import re
import sys
from collections.abc import Callable
from pathlib import Path

TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|%\d+|#\d+|![0-9]+(?: \([^)]*\))?|-?\d+|\w+|[\[\]{}=,:*+-]')


class Value:
    def __init__(self, kind: str, width: int = 1, signed: bool = False, words: range = range(0), name: str = ""):
        self.kind, self.width, self.signed, self.words, self.name = kind, width, signed, words, name


def parse_type(tokens: list[str]) -> Value:
    head = tokens.pop(0)
    if head in ("clock", "reset"):
        return Value(head + (" " + tokens.pop(0) if head == "reset" else ""))
    return Value("data", int(head[1:]), head[0] == "s")


def convert(text: str, rename: str = "", sums: Callable[[list, dict], dict[str, str]] | None = None) -> str:
    """Return a Verilog module equivalent to the one module in `text`.

    `sums` can return other Verilog for some of the sums, given the tokens of each line and the type of each value.
    """
    lines = []
    name = ""
    for line in text.splitlines():
        tokens = TOKEN.findall(line)
        if tokens and tokens[0] == "module":
            name = tokens[1][1:-1]
        elif tokens and (tokens[0].startswith("%") or tokens[0] == "output"):
            lines.append([t for t in tokens if t[0] != "!"])
    values: dict[str, Value] = {}
    waiting = [t for t in lines if t[0] != "output"]
    # Types first, because a register can use a later value.
    while waiting:
        left = []
        for t in waiting:
            value = result_type(t[2], t[3:], values)
            if value:
                values[t[0]] = value
            else:
                left.append(t)
        assert len(left) < len(waiting), f"can't work out the types of {left[:3]}"
        waiting = left

    special = sums(lines, values) if sums else {}
    ports, wires, body = [], [], []
    # A register that an output of the same name shows is that output, so the two share a name.
    names = {t[0]: t[3] for t in lines if t[2] == "reg"}
    shown = {t[2] for t in lines if t[0] == "output" and names.get(t[2]) == t[1]}
    for t in lines:
        if t[0] == "output":
            v = values[t[2]]
            port = f"\\{t[1][1:-1]} "
            if names.get(t[2]) == t[1]:
                ports.append(f"output reg [{v.width - 1}:0] {port}")
                continue
            ports.append(f"output [{v.width - 1}:0] {port}")
            body.append(f"assign {port} = {ref(t[2])};")
            continue
        v = values[t[0]]
        if t[2] not in ("mem", "inst"):
            wires.append(f"wire signed [{v.width}:0] {ref(t[0])};")
        if t[2] == "inst":
            body.append(instance(t[3:], values, pins_of(lines, t[0])))
            continue
        body.append(special.get(t[0]) or define(t[0], t[2], t[3:], values, ports))
        if t[2] == "mem":
            wires.append(f"reg [{v.width - 1}:0] \\{t[3][1:-1]} [{v.words[0]}:{v.words[-1]}];")
        if t[2] == "reg" and t[0] not in shown:
            wires.append(f"reg [{v.width - 1}:0] \\{t[3][1:-1]} ;")
    return "module \\{} ({});\n{}\nendmodule\n".format(rename or name, ", ".join(ports), "\n".join(wires + body))


def ref(value: str) -> str:
    return "n$" + value[1:]  # RTL seldom has such names


def result_type(op: str, args: list[str], values: dict[str, Value]) -> Value | None:
    args = list(args)
    if op in ("input", "reg"):
        return parse_type(args[1:])
    if op == "mem":
        assert args[2] == "words"
        return Value("mem", int(args[1][1:]), words=range(int(args[3]), int(args[5]) + 1), name=args[0][1:-1])
    if op == "inst":
        return Value("inst")
    if op in ("sum", "wrap", "shl", "shr", "slice", "const", "any", "pin"):
        return parse_type(args)
    if op in ("eq", "ne", "lt", "le", "clock_level", "reset_level"):
        return Value("data")
    if op == "as_clock":
        return Value("clock")
    if op == "as_reset":
        return Value("reset " + args[0])
    operands = [a for a in args if a[0] == "%"]
    if any(a not in values for a in operands):
        return None
    if op == "concat":
        return Value("data", sum(values[a].width for a in operands))
    if op == "read":
        return Value("data", values[operands[0]].width)
    if op in ("and", "or", "xor", "not"):
        return Value("data", values[operands[0]].width)
    if op in ("mux", "index"):
        return values[operands[1]]
    raise ValueError(f"unknown operation {op}")


def define(target: str, op: str, args: list[str], values: dict[str, Value], ports: list[str]) -> str:
    v, out = values[target], ref(target)
    operands = [a for a in args if a[0] == "%"]

    def bits(a: str) -> str:
        return f"{ref(a)}[{values[a].width - 1}:0]"

    def integer(expr: str) -> str:
        """`expr` gives the low bits. Add the sign bit that makes it the right integer."""
        body = f"wire [{v.width - 1}:0] {out}_b = {expr};"
        top = f"{out}_b[{v.width - 1}]" if v.signed else "1'b0"
        return f"{body} assign {out} = {{{top}, {out}_b}};"

    def literal(text: str, width: int) -> str:
        n = int(text)
        return f"({'-' if n < 0 else ''}{width}'sd{abs(n)})"

    if op == "input":
        port = f"\\{args[0][1:-1]} "
        ports.append(f"input [{v.width - 1}:0] {port}")
        return integer(port)
    if op == "const":
        return f"assign {out} = {literal(args[1], v.width + 2)};"
    if op == "any":
        return integer(f"{{{v.width}{{1'bx}}}}")
    if op == "sum":
        expr = " ".join(a if a[0] in "%+-*" and not a[1:].isdigit() else ref(a) if a[0] == "%"
                        else literal(a, int(a).bit_length() + 2) for a in args[2:-1] if a != ",")
        return f"assign {out} = {expr};"
    if op == "pin":
        return f"assign {out}[{v.width}] = {f'{out}[{v.width - 1}]' if v.signed else 0};"
    if op == "wrap":
        return integer(ref(operands[0]))
    if op in ("eq", "ne", "lt", "le"):
        sign = {"eq": "==", "ne": "!=", "lt": "<", "le": "<="}[op]
        return integer(f"{ref(operands[0])} {sign} {ref(operands[1])}")
    if op in ("shl", "shr"):
        return f"assign {out} = {ref(operands[0])} {'<<<' if op == 'shl' else '>>>'} {bits(operands[1])};"
    if op == "slice":
        low = int(args[-1])
        assert low + v.width <= values[operands[0]].width, "slice out of range"
        return integer(f"{ref(operands[0])}[{low + v.width - 1}:{low}]")
    if op == "concat":
        return integer("{" + ", ".join(bits(a) for a in operands) + "}")
    if op == "not":
        return integer(f"~{bits(operands[0])}")
    if op in ("and", "or", "xor"):
        return integer({"and": " & ", "or": " | ", "xor": " ^ "}[op].join(bits(a) for a in operands))
    if op == "mux":
        return f"assign {out} = {bits(operands[0])} ? {ref(operands[1])} : {ref(operands[2])};"
    if op == "index":
        choices = operands[1:-1]
        select = values[operands[0]].width
        expr = "".join(f"{bits(operands[0])} == {select}'d{i} ? {ref(a)} : " for i, a in enumerate(choices))
        return f"assign {out} = {expr}{ref(operands[-1])};"
    if op in ("clock_level", "reset_level", "as_clock", "as_reset"):
        return integer(bits(operands[0]))
    if op == "reg":
        return register(target, args, values, integer)
    if op == "mem":
        return memory(target, args[6:], values)
    if op == "read":
        m, at = values[operands[0]], values[operands[1]]
        assert m.kind == "mem" and not at.signed, "a read takes a memory and an unsigned address"
        return integer(f"{within(operands[1], m.words)} ? \\{m.name} [{bits(operands[1])}] : {m.width}'bx")
    raise ValueError(f"unknown operation {op}")


def pins_of(lines: list[list[str]], target: str) -> list[tuple[str, str]]:
    """The port and the value of each output of an instance."""
    return [(t[5], t[0]) for t in lines if t[2:3] == ["pin"] and t[4] == target]


def instance(args: list[str], values: dict[str, Value], pins: list[tuple[str, str]]) -> str:
    name, of, cell, *rest = args
    assert of == "of" and rest[0] == "[" and rest[-1] == "]"
    inputs = [(rest[k], rest[k + 2]) for k in range(1, len(rest) - 1, 4)]
    ports = [f".\\{port[1:-1]} ({ref(v)}[{values[v].width - 1}:0])" for port, v in inputs + pins]
    return f"\\{cell[1:-1]} \\{name[1:-1]} ({', '.join(ports)});"


def within(value: str, words: range) -> str:
    return f"{ref(value)} >= 40'sd{words[0]} && {ref(value)} <= 40'sd{words[-1]}"


def memory(target: str, rest: list[str], values: dict[str, Value]) -> str:
    v = values[target]
    name = f"\\{v.name} "
    out = []
    writes: dict[tuple[str, str], list[str]] = {}
    while rest[0] == "write":
        _, edge, clock, _, at, _, data, _, enable, *rest = rest
        parts = values[enable].width
        size = v.width // parts
        assert parts * size == v.width and values[data].width == v.width
        for k in range(parts):
            low = f"{k * size} +: {size}"
            writes.setdefault((edge, clock), []).append(
                f"if ({ref(enable)}[{k}] && {within(at, v.words)}) "
                f"{name}[{ref(at)}[{values[at].width - 1}:0]][{low}] <= {ref(data)}[{low}];")
    for (edge, clock), lines in writes.items():
        out.append(f"always @({edge} {ref(clock)}[0]) begin {' '.join(lines)} end")
    assert rest[0] == "init"
    if rest[1] != "any":
        contents = [t for t in rest[2:-1] if t != ","]
        assert len(contents) == len(v.words)
        words = " ".join(f"{name}[{k}] = {v.width}'d{value};" for k, value in zip(v.words, contents))
        out.append(f"initial begin {words} end")
    return " ".join(out)


def register(target: str, args: list[str], values: dict[str, Value], integer) -> str:
    v = values[target]
    name = f"\\{args[0][1:-1]} "
    fields = args[2:]
    assert fields[0] == "clock"
    edge, clock = fields[1], fields[2]
    rest = fields[3:]
    entry = {}
    while rest:
        key = rest.pop(0)
        if key == "reset":
            entry["reset"] = (rest.pop(0), rest.pop(0))
        else:
            entry[key] = rest.pop(0)
    events = f"{edge} {ref(clock)}[0]"
    load = f"{name} <= {ref(entry['next'])};"
    if "enable" in entry:
        load = f"if ({ref(entry['enable'])}[0]) {load}"
    if "reset" in entry:
        kind, signal = entry["reset"]
        high = values[signal].kind == "reset high"
        if kind == "async":
            events += f" or {'posedge' if high else 'negedge'} {ref(signal)}[0]"
        load = (f"if ({'' if high else '!'}{ref(signal)}[0]) {name} <= {v.width}'d{int(entry['to']) % 2**v.width};"
                f" else {load}")
    init = "" if entry["init"] == "any" else f" initial {name} = {v.width}'d{int(entry['init']) % 2**v.width};"
    return f"{init} always @({events}) {load} {integer(name)}"


if __name__ == "__main__":
    sys.stdout.write(convert(Path(sys.argv[1]).read_text()))
