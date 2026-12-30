"""Check that mapped netlists do what the RTL does.

Each design is imported and mapped. The netlist is then simulated next to the RTL, and Yosys proves it
equivalent to the IR. The cell models come from Yosys's reading of the Liberty files, so a mistake in
our reading of a cell's function shows up here.

    python3 tests/gate/check_netlists.py IMPORTER SYNTH ABC LIBERTY... [--rtl FILES | --designs IBEX MOCK_ALU [modules]]
        [--map OPTIONS]

If the options have `--keep`, `--keep-levels` or `--keep-from`, the design is imported with its hierarchy. With
`--keep-from`, a long `--period` stops the mapper from inlining modules because of slow paths. The netlist is compared
with the whole design, and not module by module.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from functools import cache, partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A RAM for the tests, which works with any standard cells.
TEST_RAM = Path(__file__).parent / "test_ram.lib"
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import (
    KEEP,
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


@cache
def read(path: str) -> str:
    if path.endswith(".gz"):
        return run("gzip", "-dc", path).stdout
    return Path(path).read_text()


@cache
def has_macros(liberty: str) -> bool:
    return bool(re.search(r"^\s*memory\s*\(", read(liberty), re.MULTILINE))


def map_design(options: argparse.Namespace, ir: Path, out: Path, *extra: str) -> subprocess.CompletedProcess:
    return run(
        options.synth, "map", "--abc", options.abc, *extra, *options.map.split(), str(ir), str(out), *options.liberty
    )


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


def register_wires(ir: str, netlist: str, notes: str) -> str:
    """Wires that show each register bit under its own name, for the proof to match up.

    Bits that the mapper says are stuck at their reset value show that value. Those that are never read
    are left out.
    """
    held = {}
    for name, inverted, output in re.findall(
        r'register = "([^"]*)", is_inverted = ([01]) \*\)\n.*\.\\\w+ \((\\\S+ (?:\[\d+\])?)\)\);', netlist
    ):
        held[name] = ("~" if inverted == "1" else "") + output
    stuck = set()
    for name, high, low in re.findall(r"note: (\S+?)(?:\[(\d+)(?::(\d+))?\])? never leaves its reset value", notes):
        stuck |= {f"{name}[{k}]" for k in range(int(low or high), int(high) + 1)} if high else {name}
    nets = set(re.findall(r"^  (?:input|output|wire) (?:\[.*?\] )?\\(\S+) ;", netlist, re.MULTILINE))
    ports = set(re.findall(r"^  (?:input|output) (?:\[.*?\] )?\\(\S+) ;", netlist, re.MULTILINE))
    out = ""
    for name, reset, _, bits in states(ir, held):
        for k, bit in enumerate(bits):
            value = held.get(bit)
            if value is None and reset is not None and (bit in stuck or name in stuck):
                value = f"1'b{reset >> k & 1}"
            # Yosys splits a register of one bit into `x[0]` too.
            if value is not None and name not in ports and f"{name}[{k}]" not in nets:
                out += f"  (* keep *) wire \\{name}[{k}] = {value};\n"
    return out


def power_up(ir: str, netlist: str, models: str) -> str:
    """Statements that load the power-up values in the IR, which a real flop can't have."""
    out = ""
    flops = {
        name: rest
        for name, *rest in re.findall(
            r'register = "([^"]*)", is_inverted = ([01]) \*\)\n  (\w+) (\\\S+) .*\.\\(\w+) \(\\\S+ (?:\[\d+\])?\)\);',
            netlist,
        )
    }
    outputs: dict[tuple[str, str], tuple[str, str]] = {}
    for _, _, value, bits in states(ir, flops):
        for k, bit in enumerate(bits):
            if value is None or bit not in flops:
                continue
            inverted, cell, instance, pin = flops[bit]
            if (cell, pin) not in outputs:
                model = re.search(rf"^module \\?{cell}\b.*?^endmodule", models, re.MULTILINE | re.DOTALL)[0]
                outputs[cell, pin] = re.search(rf"assign {pin} = (~?)(\w+);", model).groups()
            invert, state = outputs[cell, pin]
            level = (value >> k & 1) ^ int(inverted) ^ (invert == "~")
            out += f"  initial {instance} .{state} = {level};\n"
    return out


def prove(boxes: str, ir: str, netlist: str, models: Path, top: str, directory: Path) -> str:
    gold, gate = directory / "gold.v", directory / "gate.v"
    # The proof pairs signals by name, and both sides number their nets. An instance can be called `n0` too.
    netlist = re.sub(r"\\n(\d+) (?!\()", r"\\net\1 ", netlist)
    gold.write_text(boxes + convert(ir))
    gate.write_text(boxes + netlist)
    # The mapper picks 0 for every undefined value.
    prepare = f"hierarchy -check -top {top}; proc; flatten; memory -nordff; opt_clean{cut_instances(ir)}; async2sync; setundef -zero"
    proof = equivalence(
        top,
        f"read_verilog -sv {gold}; {prepare}; splitnets",
        f"read_rtlil {models}; read_verilog -sv {gate}; {prepare}",
        f"tee -q -o {directory}/status equiv_status; equiv_status -assert",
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


def flattened(synth: str, ir: str, top: str, directory: Path) -> str:
    """The module `top` with all that it uses inlined."""
    modules = split_modules(ir)
    wanted = [top]
    for name in wanted:
        wanted += [c for c in sorted(instance_cells(modules[name])) if c in modules and c not in wanted]
    path = directory / "part.ir"
    path.write_text(ir[: ir.index("\nmodule ") + 1] + "\n".join(modules[n] for n in wanted))
    done = run(synth, "flatten", str(path))
    assert done.returncode == 0, done.stderr
    return done.stdout


def check(options: argparse.Namespace, models: str, arguments: list[str], rtl: Path) -> str:
    keeps = "--keep" in options.map
    imported = run(options.importer, *arguments, *([KEEP] if keeps else []))
    if imported.returncode:
        return imported.stderr
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "in.ir").write_text(imported.stdout)
        out = directory / "out.v"
        mapped = map_design(options, directory / "in.ir", out)
        if mapped.returncode:
            return mapped.stderr
        netlist = split_modules(out.read_text())
        # The top module comes last.
        *children, top = netlist
        # Each module of the netlist, with the IR of what it does.
        parts = {
            n: flattened(options.synth, imported.stdout, n, directory) if keeps else imported.stdout for n in netlist
        }
        ir = parts[top]
        # The RTL has a model of each instance. The one from Liberty is empty.
        cells = used_models(models, "".join(netlist.values()), instance_cells(ir))
        shown = {
            n: t.replace("endmodule", register_wires(parts[n], t, mapped.stderr) + "endmodule")
            for n, t in netlist.items()
        }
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
        problem = simulate(rtl, top, ir, directory, netlist=cells + renamed) or prove(
            black_boxes(rtl.read_text()), ir, "".join(shown.values()), options.cells, top, directory
        )
        if keeps and not children:
            print(f"{rtl.name}: no modules kept", flush=True)
        kept = f" with {len(children)} modules kept" if children else ""
        return f"{problem}{kept}" if problem and problem != TOO_SLOW else problem


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--rtl", nargs="*", default=[])
    parser.add_argument("--designs", nargs="+")
    parser.add_argument("--map", default="")
    options = parser.parse_args()
    options.liberty.append(str(TEST_RAM))
    with tempfile.TemporaryDirectory() as directory:
        options.cells = Path(directory, "cells.il")
        examine = partial(check, options, cell_models(options.liberty, Path(directory)))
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
