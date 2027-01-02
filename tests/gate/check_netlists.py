"""Check that mapped netlists do what the RTL does.

Each design is imported and mapped. The netlist is then simulated next to the RTL, and ABC proves it
equivalent to the IR. The cell models come from Yosys's reading of the Liberty files, so a mistake in
our reading of a cell's function shows up here.

    python3 tests/gate/check_netlists.py IMPORTER SYNTH ABC LIBERTY... [--rtl FILES | --designs IBEX MOCK_ALU [modules] | --ir FILES]
        [--map OPTIONS] [--seconds N] [--must-finish] [--break N]

If the options have `--keep`, `--keep-levels` or `--keep-from`, the design is imported with its hierarchy. With
`--keep-from`, a long `--period` stops the mapper from inlining modules because of slow paths. The simulation runs
the whole netlist. The proof takes each module by itself, with the modules it uses as black boxes.

With `--ir`, designs come as IR, and are only proved. That suits designs that take too long to simulate. `--seconds`
is how long each proof can take, and `--must-finish` makes a proof that takes longer an error.

`--break` tests the proof itself. It inverts one input of a gate, N times for each module, and puts one register on the
other edge of its clock or on another clock, N times too. The proof has to fail each time.
"""

import argparse
import random
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import cache, partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A RAM for the tests, which works with any standard cells.
TEST_RAM = Path(__file__).parent / "test_ram.lib"
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import (
    DEEP_STACK,
    KEEP,
    PROOF_SECONDS,
    PROOFS,
    TIMED_OUT,
    TOO_SLOW,
    black_boxes,
    cut_instances,
    instance_cells,
    report,
    run,
    simulate,
)
from check_designs import designs
from graphs import Comparison, Different, Graph, bit_of, equivalent, read_side
from ir_to_verilog import convert
from sums import build_sums

# A flop in a netlist, with the register bit that it holds. The output comes last.
FLOP = re.compile(
    r"""register = "(?P<register>[^"]*)", is_inverted = (?P<inverted>[01]) \*\)\n"""
    r"  (?P<cell>\w+) (?P<instance>\\\S+) .*\.\\(?P<pin>\w+) \((?P<output>\\\S+ (?:\[\d+\])?)\)\);"
)

# For both ways to make products, how many gates come before each bit of each value.
Levels = tuple[list[list[int]], list[list[int]]]


@cache
def read(path: str) -> str:
    if path.endswith(".gz"):
        return run("gzip", "-dc", path).stdout
    return Path(path).read_text()


@cache
def has_macros(liberty: str) -> bool:
    return bool(re.search(r"^\s*memory\s*\(", read(liberty), re.MULTILINE))


def map_command(options: argparse.Namespace, ir: Path, out: Path, *extra: str) -> list[str]:
    files = [str(ir), str(out), *options.liberty]
    return [options.synth, "map", "--abc", options.abc, *extra, *options.map.split(), *files]


def map_design(options: argparse.Namespace, ir: Path, out: Path, *extra: str) -> subprocess.CompletedProcess:
    return run(*map_command(options, ir, out, *extra))


def map_report(options: argparse.Namespace, ir: Path, out: Path, *extra: str) -> dict[str, list[str]]:
    """Map a design that has to work, and return the words of each line of the report by the first one."""
    avoided = ["--dont-use", options.dont_use] if options.dont_use else []
    done = map_design(options, ir, out, *extra, *avoided)
    assert done.returncode == 0, done.stderr
    return {line.split()[0]: line.split()[1:] for line in done.stdout.splitlines()}


@cache
def gating_cells(liberty: str) -> dict[str, dict[str, str]]:
    """The clock gating cells of a library that rest low, with the pins for `clock`, `enable`, `out` and maybe `test`."""
    out = {}
    for cell in re.split(r"^\s*cell\s*\(", read(liberty), flags=re.MULTILINE)[1:]:
        kind = re.search(r"clock_gating_integrated_cell\s*:\s*\"?(\w+)", cell)
        if not kind or not kind[1].startswith("latch_posedge"):
            continue
        pins = {}
        for pin in re.split(r"^\s*pin\s*\(", cell, flags=re.MULTILINE)[1:]:
            if role := re.search(r"clock_gate_(clock|enable|test|out)_pin\s*:\s*\"?true", pin):
                pins[role[1]] = re.match(r"\"?(\w+)", pin)[1]
        out[re.match(r"\"?(\w+)", cell)[1]] = pins
    return out


@cache
def flop_clocks(liberty: str) -> dict[str, str]:
    """The clock pin of each flop in a library."""
    out = {}
    for cell in re.split(r"^\s*cell\s*\(", read(liberty), flags=re.MULTILINE)[1:]:
        if clock := re.search(r"clocked_on\s*:\s*\"?[\s!(]*(\w+)", cell):
            out[re.match(r"\"?(\w+)", cell)[1]] = clock[1]
    return out


def clock_gate_models(cells: dict[str, dict[str, str]]) -> str:
    """Models of clock gating cells, which Yosys leaves out. The latch is open while the clock is low."""
    out = ""
    for name, pins in cells.items():
        enables = [pins[role] for role in ("enable", "test") if role in pins]
        ports = "".join(f"input {p}, " for p in [pins["clock"], *enables])
        # `show_gates` connects the latch.
        out += f"module {name}({ports}output {pins['out']}, output reg held);\n"
        out += f"  always @* if (!{pins['clock']}) held = {' | '.join(enables)};\n"
        out += f"  assign {pins['out']} = {pins['clock']} & held;\nendmodule\n"
    return out


def cell_models(liberty: list[str], directory: Path) -> str:
    out, gates = directory / "cells.v", directory / "clock_gates.v"
    gates.write_text("".join(clock_gate_models(gating_cells(f)) for f in liberty))
    # Yosys can't read the cells of macros this way, and they have no function to check.
    cells = [f for f in liberty if not has_macros(f)]
    reads = "; ".join(f"read_liberty -ignore_miss_func -ignore_miss_dir -overwrite {f}" for f in cells)
    done = run(
        "yosys",
        "-q",
        "-p",
        f"{reads}; read_verilog -overwrite {gates}; proc; write_rtlil {directory / 'cells.il'}; write_verilog -noattr {out}",
    )
    assert done.returncode == 0, done.stderr
    return out.read_text()


def used_models(models: str, netlist: str, others: set[str]) -> str:
    """The models of the cells in the netlist. Reading a whole library for each design is slow."""
    used = set(re.findall(r"^  (\w+) \\", netlist, re.MULTILINE)) - {"input", "output", "wire", "assign"} - others
    found = [
        m
        for m in re.findall(r"^module .*?^endmodule\n", models, re.MULTILINE | re.DOTALL)
        if re.match(r"module \\?(\w+)", m).group(1) in used
    ]
    assert len(found) == len(used), "the netlist has a cell without a model"
    return "\n".join(found)


def states(ir: str, flops: Iterable[str]) -> Iterator[tuple[str, int | None, int | None, list[str]]]:
    """Every register, and every word of a memory: name, reset value, power-up value and the flop of each bit.

    `flops` has the names in the netlist. A memory whose parts have their own enables has a register for each part.
    """

    def bits(name: str, width: int) -> list[str]:
        return [name] if width == 1 else [f"{name}[{k}]" for k in range(width)]

    for name, width, rest in re.findall(r'= reg "([^"]*)" [us](\d+)(.*)', ir):
        reset = re.search(r"reset (?:a?sync) %\d+ to (-?\d+)", rest)
        init = re.search(r" init (-?\d+) ", rest)
        yield name, int(reset[1]) if reset else None, int(init[1]) if init else None, bits(name, int(width))
    parts: dict[str, int] = {}
    for flop in flops:
        if part := re.match(r"(.*)\[\d+\]\.(\d+)(\[\d+\])?$", flop):
            parts[part[1]] = max(parts.get(part[1], 1), int(part[2]) + 1)
    for name, width, first, last, init in re.findall(
        r'= mem "([^"]*)" u(\d+) words (\d+) to (\d+).* init (any|\[.*?\])', ir
    ):
        count = parts.get(name, 1)
        values = [None] * (int(last) - int(first) + 1) if init == "any" else [int(v) for v in init[1:-1].split(",")]
        for word, value in zip(range(int(first), int(last) + 1), values, strict=True):
            whole = f"{name}[{word}]"
            names = [whole] if count == 1 else [f"{whole}.{k}" for k in range(count)]
            yield whole, None, value, [b for n in names for b in bits(n, int(width) // count)]


def settled_bits(registers: dict[str, tuple[int | None, list[str]]], notes: str, module: str) -> dict[str, str]:
    """What the mapper uses instead of the register bits that it left out: a constant, or the name of another bit."""
    # A note names its module, unless there's only one. Those with more after that are for `claims_of`.
    end = rf"(?: in {re.escape(module)})?$"
    span = r"(\S+?)(?:\[(\d+)(?::(\d+))?\])?"
    # The names of words of a memory end in an index too, so the name can only be split if it isn't known as it is.
    whole = {bit: [bit] for _, bits in registers.values() for bit in bits} | {n: b for n, (_, b) in registers.items()}

    def bits_of(text: str) -> list[str]:
        if text in whole:
            return whole[text]
        name, high, low = re.fullmatch(span, text).groups()
        return whole[name][int(low or high) : int(high) + 1] if name in whole and high else []

    settled = {}
    for text, value in re.findall(rf"note: (\S+) is always ([01]){end}", notes, re.MULTILINE):
        settled |= dict.fromkeys(bits_of(text), f"1'b{value}")
    for text, other in re.findall(rf"note: (\S+) is the same as (\S+){end}", notes, re.MULTILINE):
        settled |= dict(zip(bits_of(text), bits_of(other), strict=True))
    stuck = {
        b
        for t in re.findall(rf"note: (\S+) never leaves its reset value{end}", notes, re.MULTILINE)
        for b in bits_of(t)
    }
    for reset, bits in registers.values():
        if reset is not None:
            settled |= {bit: f"1'b{reset >> k & 1}" for k, bit in enumerate(bits) if bit in stuck}
    return settled


# What `prove_claims` says about a wrong claim.
DIFFERENT = "the design does something else"
# What to call the proof of all claims when it runs out of time.
AROUND = "what's around the modules"

# Register bits that the mapper leaves out only because of what's around their module, by name and bit, with the value
# to use instead. The value of an unread bit is None, and the mapper takes 0.
Claims = dict[str, dict[int, int | None]]


def claims_of(ir: str, notes: str) -> Claims:
    """What the mapper says about the registers of a module that only holds in this design."""
    module = re.search(r'^module "([^"]*)"', ir, re.MULTILINE)[1]
    end = rf"(?: in {re.escape(module)})? as used here$"
    found = {}
    for text, why in re.findall(
        rf"note: (\S+) (is always [01]|never leaves its reset value|is never read){end}", notes, re.MULTILINE
    ):
        found[text] = why
    claims: Claims = {}
    for name, width, rest in re.findall(r'= reg "([^"]*)" [us](\d+)(.*)', ir):
        reset = re.search(r"reset (?:a?sync) %\d+ to (-?\d+)", rest)
        for text in [t for t in found if t.startswith(name)]:
            span = re.fullmatch(r"(?:\[(\d+)(?::(\d+))?\])?", text.removeprefix(name))
            if not span:
                continue
            high, low = span.groups()
            why = found.pop(text)
            for k in range(int(low or high), int(high) + 1) if high else range(int(width)):
                value = None if why == "is never read" else int(reset[1]) >> k & 1 if "reset" in why else int(why[-1])
                claims.setdefault(name, {})[k] = value
    assert not found, f"notes about registers that {module} doesn't have: {found}"
    return claims


def force(verilog: str, claims: Claims) -> str:
    """The module that `convert` wrote, but whatever reads these register bits gets the claimed values.

    The registers stay, under other names. The old names only show the bits without a claim.
    """
    header, body = verilog.split("\n", 1)
    for name, bits in claims.items():
        old, own = f"\\{name} ", f"\\{name}$own "
        size = re.search(rf"reg (\[(\d+):0\]) {re.escape(old)}", verilog)
        width = int(size[2]) + 1
        is_port = f"output {size[0]}" in header
        shown = [f"1'b{bits[k] or 0}" if k in bits else f"{own}[{k}]" for k in range(width)]
        whole = "{" + ", ".join(reversed(shown)) + "}"
        lines = []
        reads = 0
        for line in body.splitlines():
            # Ports of instances can have the same name.
            if line.startswith("\\"):
                lines.append(line)
                continue
            # The name for the proof that `prove` gives a register that's a port.
            if line.startswith(f"wire {size[1]} \\{name}$state "):
                continue
            reads += f"_b = {old};" in line
            lines.append(line.replace(f"_b = {old};", f"_b = {whole};").replace(old, own))
        assert reads == 1, f"{name} isn't read in one place"
        if is_port:
            header = header.replace(f"output {size[0]}", f"output {size[1]} {old}")
            lines.insert(0, f"reg {size[1]} {own};\nassign {old} = {whole};")
        state = f"{name}$state" if is_port else name
        lines[0:0] = [f"wire \\{state}[{k}] = {shown[k]};" for k in range(width) if k not in bits]
        body = "\n".join(lines) + "\n"
    return f"{header}\n{body}"


def nodes_of(ir: str) -> dict[str, str]:
    """What makes each node of a module, by its number."""
    return dict(re.findall(r"^\s*%(\d+) = (.*)$", ir, re.MULTILINE))


def gate_ands(nodes: dict[str, str], gates: Collection[str]) -> dict[str, str]:
    """The ANDs that model a clock gate with a register in `gates`, and that register, as nodes."""
    held = {v for v, op in nodes.items() if (reg := re.match(r'reg "([^"]*)"', op)) and reg[1] in gates}

    def source(node: str) -> str:
        while made := re.match(r"(?:as_clock|clock_level) %(\d+)", nodes[node]):
            node = made[1]
        return node

    out = {}
    for v, op in nodes.items():
        if not (both := re.match(r"and %(\d+), %(\d+)(?!,)", op)):
            continue
        for level, reg in (both.groups(), both.groups()[::-1]):
            if reg in held and source(level) == source(re.search(r" clock negedge %(\d+)", nodes[reg])[1]):
                out[v] = reg
    return out


def with_latches(verilog: str, nodes: dict[str, str], ands: dict[str, str]) -> str:
    """The module that `convert` wrote, with a latch in front of each AND that the mapper replaced by a clock gate.

    A real clock gate takes its enable while the clock is off, and not only at the falling edge. The mapper checks that
    the enable can't change in between, and the simulation compares it with the RTL.
    """
    if not ands:
        return verilog
    names = {re.match(r'reg "([^"]*)"', nodes[r])[1]: r for r in ands.values()}
    # The clock and the enable of each register.
    parts = {
        names[name]: (clock, enable)
        for clock, name, enable in re.findall(r"always @\(negedge (\S+)\) \\(\S+)  <= ([^;]*);", verilog)
        if name in names
    }
    lines = verilog.splitlines()
    found = 0
    for k, line in enumerate(lines):
        made = re.match(r"wire \[0:0\] n\$(\d+)_b = ", line)
        if not made or made[1] not in ands:
            continue
        reg = ands[made[1]]
        clock, enable = parts[reg]
        latch = f"\\held$gate{made[1]} "
        assert line.count(f"n${reg}[0:0]") == 1, line
        lines[k] = f"reg {latch}; always @* if (!{clock}) {latch} = {enable}; " + line.replace(f"n${reg}[0:0]", latch)
        found += 1
    assert found == len(ands), "a clock gate of the IR isn't in the Verilog"
    return "\n".join(lines) + "\n"


def show_gates(ir: str, netlist: str, gates: Collection[str], liberty: list[str]) -> tuple[str, str]:
    """The netlist with a name for the latch of each clock gate, the same as in `with_latches`, and any problem.

    The proof compares the latches by name. So this pairs the clock gates up, by the flops, instances and other clock
    gates behind them. It finds those that have another clock gate than in `ir`, or that have one on one side only. Every
    clock gate that's in use has to be paired, because the proof would ignore its enable otherwise.
    """
    cells = {cell: pins for f in liberty for cell, pins in gating_cells(f).items()}
    clock_pins = {cell: pin for f in liberty for cell, pin in flop_clocks(f).items()}
    nodes = nodes_of(ir)
    ands = gate_ands(nodes, gates)

    @cache
    def gates_behind(node: str) -> frozenset[str]:
        """The last clock gates that a clock of the IR goes through, also if there's logic after them."""
        out, seen, waiting = set(), set(), [node]
        while waiting:
            if (v := waiting.pop()) in seen:
                continue
            seen.add(v)
            if v in ands:
                out.add(v)
            elif not re.match(r"(?:reg|mem|inst|input|pin|const) ", nodes[v]):
                waiting += re.findall(r"%(\d+)", nodes[v])
        return frozenset(out)

    registers, instances = {}, {}
    for op in nodes.values():
        if found := re.match(r'(?:reg|mem) "([^"]*)"', op):
            clocks = re.findall(r"(?:pos|neg)edge %(\d+)", op)
            registers[found[1]] = frozenset().union(*map(gates_behind, clocks))
        elif found := re.match(r'inst "([^"]*)" of "[^"]*" \[(.*?)\]', op):
            # Only what's a clock in this module, or a gated one that's passed on as data. The proof compares the rest.
            ports = dict(re.findall(r'"([^"]*)": %(\d+)', found[2]))
            instances[found[1]] = {
                p: v for p, v in ports.items() if v in ands or re.match(r"as_clock|input .* clock ", nodes[v])
            }

    lines = {m[2]: m for m in re.finditer(r"^  (\w+|\\\S+ ) ?(\\\S+) \(.*\);$", netlist, re.MULTILINE)}
    pins = {name: re.findall(r"\.\\(\S+) \((\\\S+ (?:\[\d+\])?)\)", m[0]) for name, m in lines.items()}
    flops = {f["instance"]: f["register"] for f in FLOP.finditer(netlist)}
    # The output of a cell comes last. Flops and instances of the IR end a clock.
    driver = {p[-1][1]: name for name, p in pins.items() if p and name not in flops and name[1:] not in instances}

    @cache
    def cells_behind(net: str) -> frozenset[str]:
        """The same for a net."""
        out, seen, waiting = set(), set(), [net]
        while waiting:
            if (name := driver.get(waiting.pop())) is None or name in seen:
                continue
            seen.add(name)
            if lines[name][1] in cells:
                out.add(name)
            else:
                waiting += [n for _, n in pins[name][:-1]]
        return frozenset(out)

    def register_of(name: str) -> str:
        """The register or memory that a flop belongs to. Flops are called `x`, `x[bit]`, `x[word][bit]` or `x[word].part`."""
        while name not in registers:
            shorter = re.sub(r"(\[\d+\]|\.\d+)$", "", name)
            assert shorter != name, f"no register for {name}"
            name = shorter
        return name

    # What has to be the same: a description, the clock gates in the netlist and those in the IR.
    rules = []
    for name, original in flops.items():
        original = register_of(original)
        clock = dict(pins[name])[clock_pins[lines[name][1]]]
        rules.append((original, cells_behind(clock), registers[original]))
    for name, ports in instances.items():
        # It can be called something else if it's never used.
        have = dict(pins.get(f"\\{name}", []))
        rules += [(f"{p} of {name}", cells_behind(have[p]), gates_behind(v)) for p, v in ports.items() if p in have]
    named: dict[str, str] = {}
    waiting = list({(have, want): (what, have, want) for what, have, want in rules}.values())
    while waiting:
        later = []
        for what, have, want in waiting:
            if len(have) != len(want):
                return netlist, f"{what} has {len(have)} clock gates and needs {len(want)}"
            left = [g for g in have if g not in named]
            free = want - {named[g] for g in have if g in named}
            if len(free) != len(left):
                return netlist, f"{what} has another clock gate"
            if len(left) == 1:
                [named[left[0]]] = free
                clock = dict(pins[left[0]])[cells[lines[left[0]][1]]["clock"]]
                reg = nodes[ands[named[left[0]]]]
                before = gates_behind(re.search(r"negedge %(\d+)", reg)[1])
                later.append((f"the clock gate of {what}", cells_behind(clock), before))
            elif left:
                later.append((what, have, want))
        if len(later) == len(waiting) and later == waiting:
            break
        waiting = later
    if len(set(named.values())) != len(named):
        return netlist, "two clock gates are the same one in the IR"
    used = {net for name, p in pins.items() for _, net in (p if name in flops or name[1:] in instances else p[:-1])}
    for name, m in lines.items():
        if m[1] in cells and name not in named and pins[name][-1][1] in used:
            return netlist, f"nothing shows which clock gate {name[1:]} is"

    # The braces keep `break_one` away from the pin.
    shown, count = re.subn(
        r"^(  \w+ )(\\\S+)( \()",
        lambda m: f"{m[0]}.held ({{\\held$gate{named[m[2]]} }}), " if m[2] in named else m[0],
        netlist,
        flags=re.MULTILINE,
    )
    assert count >= len(named)
    wires = "".join(f"wire \\held$gate{v} ;\n" for v in named.values())
    return shown.replace("endmodule", wires + "endmodule"), ""


def show_registers(ir: str, netlist: str, notes: str) -> str:
    """The netlist with a wire for each register bit, under the bit's own name, for the proof to match up.

    Many flops only have an inverted output. The cells that read it now read the inverted wire instead. Otherwise
    they'd go around the signal that the proof matches, and the registers couldn't be paired.

    Bits that the mapper says are constant show that value, and those that are the same as another bit show that one.
    Those that are never read are left out.
    """
    held = {f["register"]: f for f in FLOP.finditer(netlist)}
    registers = {name: (reset, bits) for name, reset, _, bits in states(ir, held)}
    settled = settled_bits(registers, notes, re.search(r'^module "([^"]*)"', ir, re.MULTILINE)[1])
    nets = set(re.findall(r"^  (?:input|output|wire) (?:\[.*?\] )?\\(\S+) ;", netlist, re.MULTILINE))
    ports = set(re.findall(r"^  (?:input|output) (?:\[.*?\] )?\\(\S+) ;", netlist, re.MULTILINE))
    wires = ""
    # The new net of each inverted output.
    moved = {}
    # What to call each bit. Yosys splits a register of one bit into `x[0]` too.
    names = {
        bit: f"{name}$state[{k}]" if name in ports else f"{name}[{k}]"
        for name, (_, bits) in registers.items()
        for k, bit in enumerate(bits)
    }
    for bit, shown in names.items():
        if bit not in held or shown in nets:
            continue
        value = held[bit]["output"]
        if held[bit]["inverted"] == "1":
            moved[bit] = f"\\{shown}$flop "
            wires += f"  assign {value} = ~\\{shown} ;\n"
            value = f"~{moved[bit]}"
        wires += f"  (* keep *) wire \\{shown} = {value};\n"
    for bit in settled:
        if bit in held:
            continue
        # The bit that's used instead can have been left out too.
        value = settled[bit]
        while value in settled and value not in held:
            value = settled[value]
        if value in held:
            value = f"\\{names[value]} "
        # Nothing reads the bit if there's no flop for the other one either.
        if names[bit] not in nets and value not in names:
            wires += f"  (* keep *) wire \\{names[bit]} = {value};\n"

    def move(flop: re.Match) -> str:
        output = moved.get(flop["register"])
        return f"{flop[0].removesuffix(flop['output'] + '));')}{output}));" if output else flop[0]

    netlist = FLOP.sub(move, netlist)
    # Verilog wants a net declared before it's used.
    header, body = netlist.split(");\n", 1)
    declared = "".join(f"  wire {net};\n" for net in moved.values())
    return f"{header});\n{declared}{body}".replace("endmodule", wires + "endmodule")


def power_up(ir: str, netlist: str, models: str, zeros: Collection[str]) -> str:
    """Statements that load the power-up values in the IR, which a real flop can't have, and 0 in the registers `zeros`."""
    out = ""
    flops = {f["register"]: f for f in FLOP.finditer(netlist)}
    outputs: dict[tuple[str, str], tuple[str, str]] = {}
    for name, _, value, bits in states(ir, flops):
        if name in zeros:
            value = 0
        for k, bit in enumerate(bits):
            if value is None or bit not in flops:
                continue
            inverted, cell, instance, pin = flops[bit].group("inverted", "cell", "instance", "pin")
            if (cell, pin) not in outputs:
                model = re.search(rf"^module \\?{cell}\b.*?^endmodule", models, re.MULTILINE | re.DOTALL)[0]
                outputs[cell, pin] = re.search(rf"assign {pin} = (~?)(\w+);", model).groups()
            invert, state = outputs[cell, pin]
            level = (value >> k & 1) ^ int(inverted) ^ (invert == "~")
            out += f"  initial {instance} .{state} = {level};\n"
    return out


def levels_of(synth: str, liberty: list[str], ir: str, seconds: int) -> Levels | None:
    """How many gates the mapper has before each bit of each value, in the order of the file, or None if it's slow.

    First with plain partial products, and then with Booth's.
    """
    if " = sum " not in ir:
        return [], []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory, "module.ir")
        path.write_text(ir)
        done = run(synth, "levels", str(path), *liberty, seconds=seconds)
    if done.returncode == TIMED_OUT:
        return None
    assert done.returncode == 0, done.stderr
    rows = [[*map(int, line.split())] for line in done.stdout.splitlines()]
    return rows[: len(rows) // 2], rows[len(rows) // 2 :]


def prove(
    abc: str,
    levels: Levels | None,
    boxes: str,
    ir: str,
    netlist: str,
    models: Path,
    top: str,
    directory: Path,
    seconds: int,
    unread: Iterable[str],
    given: dict[str, str],
    claims: Claims,
    gates: Collection[str] = (),
) -> str:
    """Prove that a module of the netlist does what `ir` does, if `claims` holds.

    The registers in `gates` model clock gates, and the netlist has real ones.

    `levels` is what `levels_of` says for this module.

    Its outputs in `unread` don't count, and its inputs in `given` always have that value, in Verilog.
    """
    if levels is None:
        return TOO_SLOW
    gate = directory / "gate.v"
    # The proof pairs signals by name, and both sides number their nets. An instance can be called `n0` too.
    netlist = re.sub(r"\\n(\d+) (?!\()", r"\\net\1 ", netlist)
    nodes = nodes_of(ir) if gates else {}

    def wanted(booth: bool) -> str:
        sums = partial(build_sums, booth=booth, levels=levels[booth]) if levels[booth] else None
        return with_latches(convert(ir, sums=sums), nodes, gate_ands(nodes, gates))

    # The mapper builds all products of a module in one of these ways, and only a similar one can be compared with it.
    versions = list(dict.fromkeys(wanted(booth) for booth in (False, True)))
    gold = [directory / f"gold{k}.v" for k in range(len(versions))]
    # The name of a register that's also an output is taken in the netlist, so both sides get another one for it.
    aliases = "".join(
        f"wire {bits} {name}$state = {name} ;\n"
        for bits, name in re.findall(r"output reg (\[\d+:0\]) (\\\S+)", versions[0].splitlines()[0])
    )
    for path, text in zip(gold, versions, strict=True):
        path.write_text(boxes + force(text.replace("endmodule", aliases + "endmodule"), claims))
    gate.write_text(boxes + netlist)
    drop = "".join(f"; delete -output {top}/w:{port}" for port in unread)
    drop += "".join(
        f"; delete -input {top}/w:{port}; cd {top}; connect -nounset -set {port} {v}; cd .."
        for port, v in given.items()
    )
    # The latches of clock gates are compared as outputs.
    drop += "".join(
        f"; expose {top}/w:{name}" for name in re.findall(r"^wire \\(held\$gate\d+) ;", netlist, re.MULTILINE)
    )
    # The mapper picks 0 for every undefined value.
    prepare = f"flatten; memory -nordff; opt_clean{cut_instances(ir)}; async2sync; setundef -zero"
    read = f"hierarchy -check -top {top}; proc"
    shown = directory / "shown"
    names = re.findall(r"^  \(\* keep \*\) wire \\(\S+) =", netlist, re.MULTILINE)
    shown.write_text("".join(f"{top}/{n}\n" for n in names))
    labels = {bit_of(n, 0) for n in names}
    expose = f"select -set shown -read {shown}; select -set shown @shown {top}/i:* %d; expose @shown"
    # Without `-noopt`, Yosys joins the two inverters that `show_registers` puts around a register's name.
    other = read_side(
        f"read_rtlil {models}; read_verilog -sv {gate}; {read} -noopt{drop}; {prepare}; {expose}", gate, seconds
    )
    deadline = time.monotonic() + seconds
    # Every version does exactly what `ir` does, so each output can be proved with any of them.
    if isinstance(other, str):
        return other or TOO_SLOW
    starts = power_up_values(ir)
    sides = []
    for path in gold:
        # A register that never changes is a signal without a driver in Yosys, which can have any value.
        free = "setundef -undriven -anyseq"
        own = read_side(f"read_verilog -sv {path}; {read}{drop}; {prepare}; splitnets; {free}; {expose}", path, seconds)
        if isinstance(own, str):
            return own or TOO_SLOW
        sides.append(own)
    try:
        comparisons = []
        for path, own in zip(gold, sides, strict=True):
            comparisons.append(Comparison(own, other, labels))
            for (name, k), value in comparisons[-1].constants.items():
                start = starts.get(re.sub(r"\$(own|state)$", "", name))
                if start is not None and start >> k & 1 != value:
                    return f"{name}[{k}] has another power-up value"
            if comparisons[-1].prove_together(abc, path, deadline):
                return ""
        left = None
        for k, (path, comparison) in enumerate(zip(gold, comparisons, strict=True)):
            if k and comparison.assumed != comparisons[k - 1].assumed:
                # Results that assume something else can't be put together.
                left = None
            # Leave as much time for each of the others.
            share = (deadline - time.monotonic()) / (len(gold) - k)
            left = comparison.prove_apart(abc, left, path, time.monotonic() + share)
            if not left:
                return ""
    except Different as problem:
        return str(problem)
    print(f"{top}: no proof in time for {len(left)} bits, such as {', '.join(left[:3])}", flush=True)
    return TOO_SLOW


def power_up_values(ir: str) -> dict[str, int]:
    """The power-up value of each register that has one."""
    return {n: int(v) for n, v in re.findall(r'= reg "([^"]*)" .* init (-?\d+)', ir)}


class Whole:
    """The flat design as a graph."""

    def __init__(self, boxes: str, flat: str, directory: Path, seconds: int):
        self.start = power_up_values(flat)
        # What went wrong while the graph was built.
        self.problem = ""
        top = re.search(r'^module "([^"]*)"', flat, re.MULTILINE)[1]
        # Yosys leaves the clocks of registers out, so each one that the design makes is an output too. So are the
        # resets. Then what a register loads at the next clock says enough about a reset that doesn't wait for it.
        clocks = re.findall(r"^\s*%(\d+) = as_(?:clock|reset) ", flat, re.MULTILINE)
        flat = flat.replace(" reset async ", " reset sync ")
        header, body = convert(flat).split("\n", 1)
        shown = "".join(f", output clock${n}" for n in clocks)
        assigns = "".join(f"assign clock${n} = n${n}[0];\n" for n in clocks)
        source, graph, names = directory / "whole.v", directory / "whole.aig", directory / "whole.map"
        source.write_text(f"{boxes}{header.removesuffix(');')}{shown});\n{assigns}{body}")
        # Nothing may be cleaned up before every register has its name in the graph.
        script = (
            f"read_verilog -sv {source}; hierarchy -check -top {top}; proc -noopt; flatten; memory_collect; memory_map"
            f"{cut_instances(flat)}; async2sync; dffunmap; setundef -zero; splitnets -ports; techmap; dffunmap; "
            f"setundef -zero; aigmap; setattr -unset init; write_aiger -map {names} {graph}"
        )
        with PROOFS:
            done = run(*DEEP_STACK, "yosys", "-q", "-p", script, seconds=seconds)
        if done.returncode:
            self.problem = TOO_SLOW if done.returncode == TIMED_OUT else "Yosys fails: " + done.stderr[-500:]
            return
        self.graph = Graph(graph)
        text = names.read_text()
        self.outputs = dict(re.findall(r"^output (\d+) \d+ (.*)$", text, re.MULTILINE))
        # The number of each register bit.
        self.place = {
            (name.removesuffix(f"[{bit}]"), int(bit)): int(k)
            for k, bit, name in re.findall(r"^latch (\d+) (\d+) (.*)$", text, re.MULTILINE)
        }


def prove_claims(abc: str, whole: Whole, claims: Claims, directory: Path, seconds: int) -> str:
    """Prove that the whole design does the same when these register bits have the claimed values.

    Let all registers have any value, except for those that are claimed to be constant, which have that one. Then those
    have to load it again. Whatever the unread ones have can't change an output, a clock, or what any other register
    loads. So if the design starts like that, it goes on like that. A register can start with any value, unless it has a
    power-up value, and then that has to be the claimed one.
    """
    place, graph = whole.place, whole.graph
    constant, unread = {}, {}
    for name, bits in claims.items():
        for k, value in bits.items():
            if (name, k) not in place:
                return f"{name}[{k}] isn't in the graph"
            if value is not None and name in whole.start and whole.start[name] >> k & 1 != value:
                return f"{DIFFERENT}, because {name}[{k}] has another power-up value"
            (unread if value is None else constant)[place[name, k]] = value or 0
    gates: dict[tuple[int, int], int] = {}
    cut = graph.inputs + graph.latches

    def start(given: dict[int, int]) -> list[int]:
        return [given.get(k - graph.inputs, 2 * (k + 1)) for k in range(cut)]

    before = graph.copy(gates, cut, start(constant))
    after = graph.copy(gates, cut, start(constant | unread))
    pairs = [(whole.outputs.get(str(k), "an output"), before(x), after(x)) for k, x in enumerate(graph.outputs)]
    known = {k: f"{name}[{bit}]" for (name, bit), k in place.items() if "$" not in name}
    for k, x in enumerate(graph.next):
        if k in constant:
            pairs.append((known[k], before(x), constant[k]))
        if k not in unread:
            pairs.append((known.get(k, "?"), before(x), after(x)))
    try:
        done = equivalent(abc, cut, list(gates), pairs, directory / "claims", seconds, time.monotonic() + seconds)
    except Different as problem:
        return f"{DIFFERENT}: {problem}"
    return "" if done else TOO_SLOW


def paths_of(ir: str, kept: Collection[str], top: str) -> dict[str, list[str]]:
    """Where each kept module is in the design: what comes before the names of its registers, for each use."""
    uses = {n: re.findall(r'= inst "([^"]*)" of "([^"]*)"', text) for n, text in split_modules(ir).items()}
    out: dict[str, list[str]] = {name: [] for name in kept}
    waiting = [(top, "")]
    while waiting:
        name, path = waiting.pop()
        if name in out:
            out[name].append(path)
        waiting += [(of, f"{path}{instance}.") for instance, of in uses[name] if of in uses]
    return out


def names_in(ir: str, registers: list[tuple[str, str]], top: str) -> list[str]:
    """What registers are called in `top` once all is inlined into it, given each one's name and module."""
    paths = paths_of(ir, {module for _, module in registers}, top)
    return [path + name for name, module in registers for path in paths[module]]


def split_modules(text: str) -> dict[str, str]:
    """The modules of an IR file or of a netlist, by name."""
    found = re.finditer(r'^module (?:"([^"]*)"|\\(\S+) ).*?^(?:}|endmodule)\n', text, re.MULTILINE | re.DOTALL)
    return {m[1] or m[2]: m[0] for m in found}


def flattened(synth: str, ir: str, kept: Collection[str], directory: Path) -> dict[str, str]:
    """Each module in `kept`, with all that it uses inlined except for the others in `kept`."""
    modules = split_modules(ir)
    header = ir[: ir.index("\nmodule ") + 1]
    path = directory / "part.ir"
    out = {}
    for top in kept:
        wanted = [top]
        for name in wanted:
            used = instance_cells(modules[name]) & modules.keys() - set(kept) - set(wanted)
            wanted += sorted(used)
        path.write_text(header + "\n".join(modules[n] for n in wanted))
        done = run(synth, "flatten", str(path))
        assert done.returncode == 0, done.stderr
        out[top] = done.stdout
    return out


def black_box(ir: str) -> str:
    """A module with the ports of the one in `ir`, and nothing in it."""
    header = convert(ir).splitlines()[0].replace("output reg ", "output ")
    return f"(* blackbox *)\n{header}\nendmodule\n"


def unread_outputs(parts: dict[str, str], netlist: dict[str, str]) -> dict[str, list[str]]:
    """The outputs of each module that nothing in the netlist connects. The mapper doesn't care what they do."""
    connected: dict[str, set[str]] = {}
    for text in netlist.values():
        for module, pins in re.findall(r"^  \\(\S+)  \\\S+ \((.*)\);$", text, re.MULTILINE):
            connected.setdefault(module, set()).update(re.findall(r"\.\\(\S+) \((?!\))", pins))
    # The top module isn't used, and all its outputs count.
    return {
        name: [o for o in re.findall(r'^\s*output "([^"]*)"', parts[name], re.MULTILINE) if o not in connected[name]]
        if name in connected
        else []
        for name in netlist
    }


def given_constants(parts: dict[str, str]) -> dict[str, dict[str, str]]:
    """The inputs of each module that have the same constant in every use, with its value in Verilog.

    The mapper builds these into the module, so it only has to work with them. The proof of the parent shows
    that it does give them. Parents come after what they use.
    """
    # None where uses differ.
    given: dict[str, dict[str, str | None]] = {name: {} for name in parts}
    for name, ir in reversed(parts.items()):
        values = {}
        for node, port in re.findall(r'^\s*(%\d+) = input "([^"]*)" [us]\d+', ir, re.MULTILINE):
            if value := given[name].get(port):
                values[node] = value
        for node, width, value in re.findall(r"^\s*(%\d+) = const [us](\d+) (-?\d+)", ir, re.MULTILINE):
            values[node] = f"{width}'d{int(value) % 2 ** int(width)}"
        # The mapper picks 0 for every undefined value.
        for node, width in re.findall(r"^\s*(%\d+) = any [us](\d+)", ir, re.MULTILINE):
            values[node] = f"{width}'d0"
        for child, pins in re.findall(r'= inst "[^"]*" of "([^"]*)" \[(.*?)\]', ir):
            for port, node in re.findall(r'"([^"]*)": (%\d+)', pins):
                if child in given:
                    value = values.get(node)
                    given[child][port] = value if given[child].get(port, value) == value else None
    return {name: {port: v for port, v in ports.items() if v} for name, ports in given.items()}


def break_one(netlist: str, choose: random.Random) -> str:
    """The netlist with one input of one gate inverted."""
    flops = {f["instance"] for f in FLOP.finditer(netlist)}
    pins = [
        gate.start(2) + pin.start(1)
        for gate in re.finditer(r"^  \w+ (\\\S+) (\(.*\);)$", netlist, re.MULTILINE)
        if gate[1] not in flops
        # The output comes last.
        for pin in re.finditer(r"\((\\\S+ (?:\[\d+\])?)\), ", gate[2])
    ]
    if not pins:
        return netlist
    at = choose.choice(pins)
    return f"{netlist[:at]}~{netlist[at:]}"


def break_clock(netlist: str, clock_pins: dict[str, str], choose: random.Random) -> str:
    """The netlist with one register on the other edge of its clock, or on another clock of the module."""
    flops = [(f.start(), f.end(), clock_pins[f["cell"]]) for f in FLOP.finditer(netlist)]
    if not flops:
        return netlist
    start, end, pin = choose.choice(flops)
    at = netlist.index(f".\\{pin} (", start, end) + len(f".\\{pin} (")
    own = netlist[at : netlist.index(")", at)]
    nets = {re.search(rf"\.\\{re.escape(p)} \(([^)]*)\)", netlist[a:b])[1] for a, b, p in flops}
    new = choose.choice([f"~{own}", *sorted(nets - {own})])
    return netlist[:at] + new + netlist[at + len(own) :]


def see_through(parts: dict[str, str]) -> dict[str, str]:
    """The same modules, but an output that's an input of its module is read from what's connected to that input.

    The mapper does this too, so netlists leave such outputs open. `parts` has children first.
    """
    same: dict[tuple[str, str], str] = {}
    out = {}
    for name, text in parts.items():
        uses = {
            v: (of, dict(re.findall(r'"([^"]*)": (%\d+)', pins)))
            for v, of, pins in re.findall(r'^\s*(%\d+) = inst "[^"]*" of "([^"]*)" \[(.*?)\]', text, re.MULTILINE)
        }
        instead = {
            v: uses[use][1][same[uses[use][0], pin]]
            for v, use, pin in re.findall(r'^\s*(%\d+) = pin \S+ (%\d+) "([^"]*)"', text, re.MULTILINE)
            if use in uses and (uses[use][0], pin) in same
        }

        def last(match: re.Match, instead: dict[str, str] = instead) -> str:
            value = match[0]
            while value in instead:
                value = instead[value]
            return value

        # What a line defines comes before its `=`.
        lines = [re.match(r"(\s*%\d+ = )?(.*)", line, re.DOTALL).groups("") for line in text.splitlines(keepends=True)]
        text = "".join(head + re.sub(r"%\d+", last, rest) for head, rest in lines)
        inputs = dict(re.findall(r'^\s*(%\d+) = input "([^"]*)" [us]\d+ ', text, re.MULTILINE))
        same |= {
            (name, o): inputs[v]
            for o, v in re.findall(r'^\s*output "([^"]*)" (%\d+)', text, re.MULTILINE)
            if v in inputs
        }
        out[name] = text
    return out


def prove_modules(
    abc: str,
    levels_of: Callable[[str], Levels | None],
    boxes: str,
    parts: dict[str, str],
    netlist: dict[str, str],
    notes: str,
    models: Path,
    directory: Path,
    seconds: int,
    breaks: int,
    claims: dict[str, Claims],
    gates: dict[str, set[str]],
    clock_pins: dict[str, str],
) -> tuple[str, list[str]]:
    """Prove each module of the netlist by itself, with the other modules that it uses as black boxes.

    `parts` has the IR of what each one does. If every module does that for all inputs that it can get here, whatever
    the modules in it do, then so does the design.

    With `breaks`, that many wrong versions of each proved module have to fail too, apart from a few whose error
    makes no difference.

    Returns what's wrong, and the modules whose proof ran out of time.
    """
    parts = see_through(parts)
    unread = unread_outputs(parts, netlist)
    given = given_constants(parts)
    *children, _ = netlist
    stubs = {name: black_box(parts[name]) for name in children}

    def one(name: str, text: str) -> str:
        own = Path(tempfile.mkdtemp(dir=directory))
        used = "".join(stubs[c] for c in sorted(instance_cells(parts[name]) & stubs.keys()))
        shown = show_registers(parts[name], text, notes)
        more = (unread[name], given[name], claims[name], gates[name])
        return prove(abc, levels[name], boxes + used, parts[name], shown, models, name, own, seconds, *more)

    with ThreadPoolExecutor(4) as pool:
        levels = dict(zip(netlist, pool.map(lambda name: levels_of(parts[name]), netlist), strict=True))
        problems = dict(zip(netlist, pool.map(one, netlist, netlist.values()), strict=True))
        choose = random.Random(1)
        good = [n for n, p in problems.items() if not p for _ in range(breaks)]
        faults = {
            "netlists": [(n, break_one(netlist[n], choose)) for n in good],
            "clocks": [(n, break_clock(netlist[n], clock_pins, choose)) for n in good],
        }
        faults = {kind: [(n, text) for n, text in made if text != netlist[n]] for kind, made in faults.items()}
        # Running out of time doesn't count as finding one.
        missed = {
            kind: [n for (n, _), p in zip(made, pool.map(lambda b: one(*b), made), strict=True) if p in ("", TOO_SLOW)]
            for kind, made in faults.items()
        }
    wrong = "\n".join(f"{name}: {p}" for name, p in problems.items() if p not in ("", TOO_SLOW))
    for kind, made in faults.items():
        if made:
            found = len(made) - len(missed[kind])
            print(f"{list(netlist)[-1]}: {found} of {len(made)} wrong {kind} found", flush=True)
        # An inverted input can make no difference, but a wrong clock always does.
        if len(missed[kind]) * 4 > (len(made) if kind == "netlists" else 0):
            wrong += f"\nthe proof accepts wrong {kind} in {', '.join(sorted(set(missed[kind])))}"
    return wrong, [name for name, p in problems.items() if p == TOO_SLOW]


def check_claims(
    options: argparse.Namespace,
    boxes: str,
    ir: str,
    parts: dict[str, str],
    netlist: dict[str, str],
    claims: dict[str, Claims],
    directory: Path,
) -> tuple[str, list[str]]:
    """Prove what the proofs of the modules assume. With `--break`, more claims that are wrong have to fail."""
    top = list(netlist)[-1]
    flat = flattened(options.synth, ir, [top], directory)[top]
    paths = paths_of(ir, netlist, top)
    whole = Whole(boxes, flat, directory, max(options.seconds, 600))
    if whole.problem:
        return ("", [AROUND]) if whole.problem == TOO_SLOW else (whole.problem, [])

    def one(claims: dict[str, Claims]) -> str:
        everywhere = {f"{path}{r}": bits for name in claims for path in paths[name] for r, bits in claims[name].items()}
        return prove_claims(options.abc, whole, everywhere, directory, options.seconds)

    problem = one(claims)
    if problem:
        return ("", [AROUND]) if problem == TOO_SLOW else (f"wrong claim: {problem}", [])
    # Any register that the netlist has should do something.
    held = {(name, f["register"]) for name, text in netlist.items() for f in FLOP.finditer(text)}
    bits = [
        (name, r, k)
        for name, part in parts.items()
        for r, width in re.findall(r'= reg "([^"]*)" [us](\d+)', part)
        for k in range(int(width))
        if (name, r if width == "1" else f"{r}[{k}]") in held
    ]
    choose = random.Random(1)
    tries = choose.sample(bits, min(options.breaks, len(bits)))
    missed = []
    for name, r, k in tries:
        value = choose.choice((0, 1, None))
        problem = one(claims | {name: claims[name] | {r: claims[name].get(r, {}) | {k: value}}})
        assert problem in ("", TOO_SLOW) or problem.startswith(DIFFERENT), problem
        if not problem.startswith(DIFFERENT):
            missed.append(f"{r}[{k}] in {name} is {'never read' if value is None else value}")
    if tries:
        # Some can be true, because the mapper doesn't find everything. Others can run out of time.
        accepted = f", but not that {', '.join(missed)}" if missed else ""
        print(f"{top}: {len(tries) - len(missed)} of {len(tries)} wrong claims found{accepted}", flush=True)
    return (f"the proof accepts wrong claims about {', '.join(missed)}" if len(missed) * 4 > len(tries) else ""), []


def simulate_netlist(
    rtl: Path,
    ir: str,
    parts: dict[str, str],
    netlist: dict[str, str],
    models: str,
    directory: Path,
    modelled: list[tuple[str, str]],
) -> str:
    *children, top = netlist
    # The RTL has a model of each instance. The one from Liberty is empty.
    cells = used_models(models, "".join(netlist.values()), instance_cells(ir))
    started = {
        n: t.replace("endmodule", power_up(parts[n], t, cells, names_in(ir, modelled, n)) + "endmodule")
        for n, t in netlist.items()
    }
    started[top] = started[top].replace(f"module \\{top} (", "module gate (", 1)
    renamed = "".join(started.values())
    # The RTL has modules with these names too.
    for child in children:
        renamed = re.sub(
            rf"^(module|  )(?= ?\\{re.escape(child)} )( ?)\\\S+ ",
            rf"\1\2\\{child}__mapped ",
            renamed,
            flags=re.MULTILINE,
        )
    return simulate(rtl, top, parts[top], directory, netlist=cells + renamed, clock_gates=names_in(ir, modelled, top))


def check(options: argparse.Namespace, models: str, ir: str, rtl: Path | None) -> str:
    """Map a design and check the netlist. Without RTL, it's only proved, and the proof has to finish."""
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "in.ir").write_text(ir)
        out = directory / "out.v"
        mapped = map_design(options, directory / "in.ir", out)
        if mapped.returncode:
            return mapped.stderr
        # The top module comes last.
        netlist = split_modules(out.read_text())
        if "--keep" in options.map and len(netlist) == 1:
            print(f"{', '.join(netlist)}: no modules kept", flush=True)
        parts = flattened(options.synth, ir, netlist.keys(), directory)
        boxes = ""
        # The registers that became clock gates, and the module that each one is in.
        replaced = re.findall(r"note: a clock gate is used for (\S+) in ([^\s,]+)", mapped.stderr)
        # With those that stay registers.
        modelled = re.findall(r"note: (\S+) in (\S+) looks like it models a clock gate", mapped.stderr)
        modelled += replaced
        if rtl:
            boxes = black_boxes(rtl.read_text())
            # With `--clock-gates trust`, the netlist may differ from the RTL.
            is_exact = "although the netlist can differ from the RTL" not in mapped.stderr
            if is_exact and (problem := simulate_netlist(rtl, ir, parts, netlist, models, directory, modelled)):
                return problem
        claims = {name: claims_of(part, mapped.stderr) for name, part in parts.items()}
        gates = {}
        for name, part in parts.items():
            # A register is in one kept module only, but the paths go into the others too.
            gates[name] = set(re.findall(r'= reg "([^"]*)"', part)).intersection(names_in(ir, replaced, name))
        for name in parts:
            if gates[name]:
                netlist[name], problem = show_gates(parts[name], netlist[name], gates[name], options.liberty)
                if problem:
                    return f"{name}: {problem}"
        wrong, slow = prove_modules(
            options.abc,
            lambda text: levels_of(options.synth, options.liberty, text, options.seconds),
            boxes,
            parts,
            netlist,
            mapped.stderr,
            options.cells,
            directory,
            options.seconds,
            options.breaks,
            claims,
            gates,
            {cell: pin for f in options.liberty for cell, pin in flop_clocks(f).items()},
        )
        if any(claims.values()):
            more, more_slow = check_claims(options, boxes, ir, parts, netlist, claims, directory)
            wrong, slow = "\n".join(filter(None, (wrong, more))), slow + more_slow
        if wrong or not slow:
            return wrong
        return f"{TOO_SLOW if rtl and not options.must_finish else 'the proof ran out of time'}: {', '.join(slow)}"


def check_import(options: argparse.Namespace, models: str, arguments: list[str], rtl: Path) -> str:
    imported = run(options.importer, *arguments, *([KEEP] if "--keep" in options.map else []))
    return imported.stderr if imported.returncode else check(options, models, imported.stdout, rtl)


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--rtl", nargs="*", default=[])
    parser.add_argument("--designs", nargs="+")
    parser.add_argument("--ir", nargs="+", type=Path)
    parser.add_argument("--map", default="")
    parser.add_argument("--seconds", type=int, default=PROOF_SECONDS)
    parser.add_argument("--must-finish", action="store_true")
    parser.add_argument("--break", type=int, default=0, dest="breaks")
    options = parser.parse_args()
    options.liberty.append(str(TEST_RAM))
    with tempfile.TemporaryDirectory() as directory:
        options.cells = Path(directory, "cells.il")
        models = cell_models(options.liberty, Path(directory))
        if options.ir:
            return report({p.name: partial(check, options, models, p.read_text(), None) for p in options.ir})
        examine = partial(check_import, options, models)
        if options.designs:
            ibex, mock_alu, *only = options.designs
            return designs(ibex, mock_alu, only, examine)
        # A memory that's written on two clocks needs a macro, and the mapper can't choose one yet.
        tests = sorted(
            set((ROOT / "importer/tests/rtl").glob("[!b]*.sv")) - {ROOT / "importer/tests/rtl/two_clocks.sv"}
        )
        paths = [Path(f) for f in options.rtl] or tests
        return report({p.name: partial(examine, [str(p)], p) for p in paths})


if __name__ == "__main__":
    sys.exit(main())
