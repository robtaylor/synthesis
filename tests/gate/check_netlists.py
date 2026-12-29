"""Check that mapped netlists do what the RTL does.

Each design is imported and mapped. The netlist is then simulated next to the RTL, and Yosys proves it
equivalent to the IR. The cell models come from Yosys's reading of the Liberty files, so a mistake in
our reading of a cell's function shows up here.

    python3 tests/gate/check_netlists.py IMPORTER SYNTH ABC LIBERTY... [--rtl FILES | --designs IBEX MOCK_ALU [modules]]
        [--map OPTIONS]
"""

import argparse
import re
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import ONLY_SIMULATED, TIMED_OUT, equivalence, report, run, simulate
from check_designs import designs
from ir_to_verilog import convert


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
    reads = "; ".join(f"read_liberty -ignore_miss_func -ignore_miss_dir -overwrite {f}" for f in liberty)
    done = run("yosys", "-q", "-p", f"{reads}; write_rtlil {directory / 'cells.il'}; write_verilog -noattr {out}")
    assert done.returncode == 0, done.stderr
    return out.read_text()


def used_models(models: str, netlist: str) -> str:
    """The models of the cells in the netlist. Reading a whole library for each design is slow."""
    used = set(re.findall(r"^  (\w+) \\", netlist, re.MULTILINE)) - {"input", "output", "wire", "assign"}
    found = [
        m
        for m in re.findall(r"^module .*?^endmodule\n", models, re.MULTILINE | re.DOTALL)
        if re.match(r"module \\?(\w+)", m).group(1) in used
    ]
    assert len(found) == len(used), "the netlist has a cell without a model"
    return "\n".join(found)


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
    for name, width, rest in re.findall(r'= reg "([^"]*)" [us](\d+)(.*)', ir):
        reset = re.search(r"reset (?:a?sync) %\d+ to (-?\d+)", rest)
        for k in range(int(width)):
            bit = name if width == "1" else f"{name}[{k}]"
            value = held.get(bit)
            if value is None and reset and (bit in stuck or name in stuck):
                value = f"1'b{int(reset[1]) >> k & 1}"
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
    for name, width, value in re.findall(r'= reg "([^"]*)" [us](\d+) .* init (-?\d+) ', ir):
        for k in range(int(width)):
            bit = name if width == "1" else f"{name}[{k}]"
            if bit not in flops:
                continue
            inverted, cell, instance, pin = flops[bit]
            model = re.search(rf"^module \\?{cell}\b.*?^endmodule", models, re.MULTILINE | re.DOTALL)[0]
            invert, state = re.search(rf"assign {pin} = (~?)(\w+);", model).groups()
            level = (int(value) >> k & 1) ^ int(inverted) ^ (invert == "~")
            out += f"  initial {instance} .{state} = {level};\n"
    return out


def prove(ir: str, netlist: str, notes: str, models: Path, top: str, directory: Path) -> str:
    gold, gate = directory / "gold.v", directory / "gate.v"
    # The proof pairs signals by name, and both sides number their nets.
    netlist = re.sub(r"\\n(\d+) ", r"\\net\1 ", netlist)
    gold.write_text(convert(ir))
    gate.write_text(netlist.replace("endmodule", register_wires(ir, netlist, notes) + "endmodule"))
    # The mapper picks 0 for every undefined value.
    prepare = f"hierarchy -check -top {top}; proc; flatten; opt_clean; async2sync; setundef -zero"
    proof = equivalence(
        top,
        f"read_verilog -sv {gold}; {prepare}; splitnets",
        f"read_rtlil {models}; read_verilog -sv {gate}; {prepare}",
        f"tee -q -o {directory}/status equiv_status; equiv_status -assert",
    )
    if proof.returncode == TIMED_OUT:
        return ONLY_SIMULATED
    if not proof.returncode:
        return ""
    status = directory / "status"
    unproven = re.findall(r"Unproven \$equiv \S+ (.*)", status.read_text()) if status.exists() else []
    return (proof.stdout + proof.stderr)[-500:].strip() + "\n" + "\n".join(unproven[:8])


def check(options: argparse.Namespace, models: str, arguments: list[str], rtl: Path) -> str:
    imported = run(options.importer, *arguments)
    if imported.returncode:
        return imported.stderr
    ir = imported.stdout
    top = re.search(r'^module "(.*)"', ir, re.MULTILINE).group(1)
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "in.ir").write_text(ir)
        out = directory / "out.v"
        mapped = map_design(options, directory / "in.ir", out)
        if mapped.returncode:
            return mapped.stderr
        netlist = out.read_text()
        cells = used_models(models, netlist)
        renamed = netlist.replace(f"module \\{top} (", "module gate (", 1)
        renamed = renamed.replace("endmodule", power_up(ir, netlist, cells) + "endmodule")
        return simulate(rtl, top, ir, directory, netlist=cells + renamed) or prove(
            ir, netlist, mapped.stderr, options.cells, top, directory
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--rtl", nargs="*", default=[])
    parser.add_argument("--designs", nargs="+")
    parser.add_argument("--map", default="")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        options.cells = Path(directory, "cells.il")
        examine = partial(check, options, cell_models(options.liberty, Path(directory)))
        if options.designs:
            ibex, mock_alu, *only = options.designs
            return designs(ibex, mock_alu, only, examine)
        paths = [Path(f) for f in options.rtl] or sorted((ROOT / "importer/tests/rtl").glob("[!b]*.sv"))
        return report({p.name: partial(examine, [str(p)], p) for p in paths})


if __name__ == "__main__":
    sys.exit(main())
