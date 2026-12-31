"""Check that mapped netlists do what the RTL does.

Each design is imported and mapped. The netlist is then simulated next to the RTL, and Yosys proves it
equivalent to the IR. The cell models come from Yosys's reading of the Liberty files, so a mistake in
our reading of a cell's function shows up here.

    python3 tests/gate/check_netlists.py IMPORTER SYNTH ABC LIBERTY... [--rtl FILES | --designs IBEX MOCK_ALU [modules] | --ir FILES]
        [--map OPTIONS] [--seconds N] [--break N]

If the options have `--keep`, `--keep-levels` or `--keep-from`, the design is imported with its hierarchy. With
`--keep-from`, a long `--period` stops the mapper from inlining modules because of slow paths. The simulation runs
the whole netlist. The proof takes each module by itself, with the modules it uses as black boxes.

With `--ir`, designs come as IR, and are only proved. That suits designs that take too long to simulate. `--seconds`
is how long each proof can take.

`--break` tests the proof itself. It inverts one input of a gate, N times for each module, and the proof has to fail.
"""

import argparse
import random
import re
import subprocess
import sys
import tempfile
from collections.abc import Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import cache, partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A RAM for the tests, which works with any standard cells.
TEST_RAM = Path(__file__).parent / "test_ram.lib"
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import (
    KEEP,
    PROOF_SECONDS,
    TIMED_OUT,
    TOO_SLOW,
    black_boxes,
    cut_instances,
    equivalence,
    instance_cells,
    report,
    run,
    simulate,
)
from check_designs import designs
from ir_to_verilog import convert

# A flop in a netlist, with the register bit that it holds. The output comes last.
FLOP = re.compile(
    r"""register = "(?P<register>[^"]*)", is_inverted = (?P<inverted>[01]) \*\)\n"""
    r"  (?P<cell>\w+) (?P<instance>\\\S+) .*\.\\(?P<pin>\w+) \((?P<output>\\\S+ (?:\[\d+\])?)\)\);"
)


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


def cell_models(liberty: list[str], directory: Path) -> str:
    out = directory / "cells.v"
    # Yosys can't read the cells of macros this way, and they have no function to check.
    cells = [f for f in liberty if not has_macros(f)]
    reads = "; ".join(f"read_liberty -ignore_miss_func -ignore_miss_dir -overwrite {f}" for f in cells)
    done = run("yosys", "-q", "-p", f"{reads}; write_rtlil {directory / 'cells.il'}; write_verilog -noattr {out}")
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
    # A note names its module, unless there's only one.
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


def show_registers(ir: str, netlist: str, notes: str) -> str:
    """The netlist with a wire for each register bit, under the bit's own name, for the proof to match up.

    Many flops only have an inverted output. The cells that read it now read the inverted wire instead. Otherwise
    they'd go around the signal that the proof matches, and little could be proved without a slow induction over
    the whole module.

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


def power_up(ir: str, netlist: str, models: str) -> str:
    """Statements that load the power-up values in the IR, which a real flop can't have."""
    out = ""
    flops = {f["register"]: f for f in FLOP.finditer(netlist)}
    outputs: dict[tuple[str, str], tuple[str, str]] = {}
    for _, _, value, bits in states(ir, flops):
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


def prove(
    boxes: str,
    ir: str,
    netlist: str,
    models: Path,
    top: str,
    directory: Path,
    seconds: int,
    unread: Iterable[str],
    given: dict[str, str],
) -> str:
    """Prove that a module of the netlist does what `ir` does.

    Its outputs in `unread` don't count, and its inputs in `given` always have that value, in Verilog.
    """
    gold, gate = directory / "gold.v", directory / "gate.v"
    # The proof pairs signals by name, and both sides number their nets. An instance can be called `n0` too.
    netlist = re.sub(r"\\n(\d+) (?!\()", r"\\net\1 ", netlist)
    wanted = convert(ir)
    # The name of a register that's also an output is taken in the netlist, so both sides get another one for it.
    aliases = "".join(
        f"wire {bits} {name}$state = {name} ;\n"
        for bits, name in re.findall(r"output reg (\[\d+:0\]) (\\\S+)", wanted.splitlines()[0])
    )
    gold.write_text(boxes + wanted.replace("endmodule", aliases + "endmodule"))
    gate.write_text(boxes + netlist)
    drop = "".join(f"; delete -output {top}/w:{port}" for port in unread)
    drop += "".join(
        f"; delete -input {top}/w:{port}; cd {top}; connect -nounset -set {port} {v}; cd .."
        for port, v in given.items()
    )
    # Yosys also matches wires that aren't ports, but only if they have the same name.
    hide = "".join(f"; cd {top}; rename {port} {port}$unread; cd .." for port in unread)
    # The mapper picks 0 for every undefined value.
    prepare = f"flatten; memory -nordff; opt_clean{cut_instances(ir)}; async2sync; setundef -zero"
    read = f"hierarchy -check -top {top}; proc"
    proof = equivalence(
        top,
        f"read_verilog -sv {gold}; {read}{drop}; {prepare}; splitnets",
        # Without `-noopt`, Yosys joins the two inverters that `show_registers` puts around a register's name.
        f"read_rtlil {models}; read_verilog -sv {gate}; {read} -noopt{drop}{hide}; {prepare}",
        f"tee -q -o {directory}/status equiv_status; equiv_status -assert",
        seconds,
    )
    if proof.returncode == TIMED_OUT:
        return TOO_SLOW
    if not proof.returncode:
        return ""
    status = directory / "status"
    unproven = re.findall(r"Unproven \$equiv \S+ (.*)", status.read_text()) if status.exists() else []
    return (proof.stdout + proof.stderr)[-500:].strip() + "\n" + "\n".join(unproven[:8])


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
    boxes: str,
    parts: dict[str, str],
    netlist: dict[str, str],
    notes: str,
    models: Path,
    directory: Path,
    seconds: int,
    breaks: int,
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
        return prove(boxes + used, parts[name], shown, models, name, own, seconds, unread[name], given[name])

    with ThreadPoolExecutor(4) as pool:
        problems = dict(zip(netlist, pool.map(one, netlist, netlist.values()), strict=True))
        choose = random.Random(1)
        broken = [(n, break_one(netlist[n], choose)) for n, p in problems.items() if not p for _ in range(breaks)]
        broken = [(n, text) for n, text in broken if text != netlist[n]]
        missed = [n for (n, _), p in zip(broken, pool.map(lambda b: one(*b), broken), strict=True) if not p]
    wrong = "\n".join(f"{name}: {p}" for name, p in problems.items() if p not in ("", TOO_SLOW))
    if broken:
        print(f"{list(netlist)[-1]}: {len(broken) - len(missed)} of {len(broken)} wrong netlists found", flush=True)
        if len(missed) * 4 > len(broken):
            wrong += f"\nthe proof accepts wrong versions of {', '.join(sorted(set(missed)))}"
    return wrong, [name for name, p in problems.items() if p == TOO_SLOW]


def simulate_netlist(
    rtl: Path, ir: str, parts: dict[str, str], netlist: dict[str, str], models: str, directory: Path
) -> str:
    *children, top = netlist
    # The RTL has a model of each instance. The one from Liberty is empty.
    cells = used_models(models, "".join(netlist.values()), instance_cells(ir))
    started = {n: t.replace("endmodule", power_up(parts[n], t, cells) + "endmodule") for n, t in netlist.items()}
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
    return simulate(rtl, top, parts[top], directory, netlist=cells + renamed)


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
        if rtl:
            boxes = black_boxes(rtl.read_text())
            if problem := simulate_netlist(rtl, ir, parts, netlist, models, directory):
                return problem
        wrong, slow = prove_modules(
            boxes, parts, netlist, mapped.stderr, options.cells, directory, options.seconds, options.breaks
        )
        if wrong or not slow:
            return wrong
        return f"{TOO_SLOW if rtl else 'the proof ran out of time'}: {', '.join(slow)}"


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
