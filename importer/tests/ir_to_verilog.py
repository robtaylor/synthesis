"""Convert IR text to Verilog, so that other tools can check what the importer wrote.

Written from docs/spec/ir-text-format.md and not from the importer. Every value becomes a
signed wire wide enough for its exact integer, so Verilog's own width rules can't interfere.
"""

import re
import sys
from pathlib import Path

TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|%\d+|#\d+|![0-9]+(?: \([^)]*\))?|-?\d+|\w+|[\[\]{}=,:*+-]')


class Value:
    def __init__(self, kind: str, width: int = 1, signed: bool = False):
        self.kind, self.width, self.signed = kind, width, signed


def parse_type(tokens: list[str]) -> Value:
    head = tokens.pop(0)
    if head in ("clock", "reset"):
        return Value(head + (" " + tokens.pop(0) if head == "reset" else ""))
    return Value("data", int(head[1:]), head[0] == "s")


def convert(text: str, rename: str = "") -> str:
    """Return a Verilog module equivalent to the one module in `text`."""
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

    ports, wires, body = [], [], []
    # A register that an output of the same name shows is that output, so the two share a name.
    names = {t[0]: t[3] for t in lines if t[2] == "reg"}
    shown = {t[2] for t in lines if t[0] == "output" and names.get(t[2]) == t[1]}
    for t in lines:
        if t[0] == "output":
            v = values[t[2]]
            port = f"\\{t[1][1:-1]} "
            if t[2] in shown:
                ports.append(f"output reg [{v.width - 1}:0] {port}")
                continue
            ports.append(f"output [{v.width - 1}:0] {port}")
            body.append(f"assign {port} = {ref(t[2])};")
            continue
        v = values[t[0]]
        wires.append(f"wire signed [{v.width}:0] {ref(t[0])};")
        body.append(define(t[0], t[2], t[3:], values, ports))
        if t[2] == "reg" and t[0] not in shown:
            wires.append(f"reg [{v.width - 1}:0] \\{t[3][1:-1]} ;")
    return "module \\{} ({});\n{}\nendmodule\n".format(rename or name, ", ".join(ports), "\n".join(wires + body))


def ref(value: str) -> str:
    return "n" + value[1:]


def result_type(op: str, args: list[str], values: dict[str, Value]) -> Value | None:
    args = list(args)
    if op in ("input", "reg"):
        return parse_type(args[1:])
    if op in ("sum", "wrap", "shl", "shr", "slice", "const", "any"):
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
    raise ValueError(f"unknown operation {op}")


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
