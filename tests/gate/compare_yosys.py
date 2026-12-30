"""Compare our netlists with those from Yosys and ABC, both timed by OpenSTA.

    python3 tests/gate/compare_yosys.py IMPORTER SYNTH ABC STA LIBERTY... --script SCRIPT
        (--rtl FILES | --designs IBEX MOCK_ALU [modules]) [--dont-use NAMES] [--map OPTIONS]

SCRIPT is a mapping script for ABC, such as flow/scripts/abc_speed.script in OpenROAD-flow-scripts.

Both tools break ties by the order of things, so a single result is partly luck. Each tool runs several times
with its input in a different order, and the table has the median and the range. For Yosys, the wires and
cells are shuffled before ABC. Yosys also gets a choice of adders, and the one with the best median delay counts.

Both get the same cells, input drivers and output loads. The last two columns are for runs of ours that aim for the
speed of Yosys. Times are in ps, and area is in the library's unit.
"""

import argparse
import json
import os
import random
import re
import statistics
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from threading import BoundedSemaphore

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import TIMED_OUT, run
from check_designs import designs
from check_netlists import has_macros, map_report, read
from route import summarize

PERIOD = 1_000_000
# Runs have a time limit, so they shouldn't wait for a core after they start.
CORES = BoundedSemaphore(os.cpu_count() or 1)
ADDERS = {
    "default": "",
    "kogge-stone": "-extra-map +/choices/kogge-stone.v",
    "han-carlson": "-extra-map +/choices/han-carlson.v",
}


def time_netlist(options: argparse.Namespace, netlist: Path, top: str, clocks: list[str], report: dict) -> float:
    """The worst path between registers and ports.

    Reset pins aren't checked. Yosys leaves resets without buffers, which place and route would add.
    """
    script = netlist.with_suffix(".tcl")
    cell, start, end = report["input_driver"]
    ports = " ".join(clocks)
    script.write_text(
        "\n".join(
            [
                *(f"read_liberty {f}" for f in options.liberty),
                f"read_verilog {netlist}",
                f"link_design {top}",
                "set sta_recovery_removal_checks_enabled 0",
                "set_cmd_units -time ps -capacitance fF",
                f"create_clock -name c -period {PERIOD} " + (f"[get_ports {{{ports}}}]" if clocks else ""),
                "set_input_delay 0 -clock c [all_inputs -no_clocks]",
                "set_output_delay 0 -clock c [all_outputs]",
                f"set_driving_cell -lib_cell {cell} -from_pin {start} -pin {end} [all_inputs -no_clocks]",
                f"set_load {report['output_load'][0]} [all_outputs]",
                f'puts "DELAY [expr {PERIOD} - [worst_slack -max]]"',
                "report_checks -digits 3 -fields {slew cap}",
            ]
        )
    )
    done = run(options.sta, "-no_splash", "-exit", str(script))
    netlist.with_suffix(".log").write_text(done.stdout + done.stderr)
    found = re.search(r"^DELAY (\S+)", done.stdout, re.MULTILINE)
    assert found, done.stdout[-2000:] + done.stderr
    return float(found[1])


def shuffle_rtlil(text: str, seed: int) -> str:
    """The same design with its wires and cells in another order. Seed 0 changes nothing."""
    if not seed:
        return text
    # Attributes come before what they belong to.
    item = re.compile(r"(?:^  attribute .*\n)*(?:^  wire .*\n|^  cell .*\n(?:^    .*\n)*^  end\n)", re.MULTILINE)
    items, text = item.findall(text), item.sub("", text)
    assert items, "nothing to shuffle"
    assert not re.search(r"^  (wire|cell) ", text, re.MULTILINE), "missed a wire or cell"
    random.Random(seed).shuffle(items)
    # Wires have to be declared before their use.
    items.sort(key=lambda x: "\n  cell " in f"\n{x}")
    head, name, rest = re.split(r"^(module .*\n)", text, maxsplit=1, flags=re.MULTILINE)
    return head + name + "".join(items) + rest


def shuffle_ir(text: str, seed: int) -> str:
    """The same design with its values and outputs in another order. Seed 0 changes nothing."""
    if not seed:
        return text
    lines = text.splitlines()
    places = [k for k, line in enumerate(lines) if re.match(r"\s*(%\d+ =|output )", line)]
    order = random.Random(seed).sample(places, len(places))
    shuffled = dict(zip(places, (lines[k] for k in order)))
    return "\n".join(shuffled.get(k, line) for k, line in enumerate(lines)) + "\n"


def yosys(
    options: argparse.Namespace, rtl: Path, top: str, clocks: list[str], report: dict, adder: str, directory: Path
) -> list:
    """The delay and area of a Yosys netlist for each seed. A run that takes too long counts as infinitely bad."""
    avoided = " ".join(f"-dont_use {n}" for n in options.dont_use.split(",") if n)
    flops = next(f for f in options.liberty if re.search(r"^\s*ff\s*\(", read(f), re.MULTILINE))
    # ABC only maps logic, so it doesn't get the macros.
    liberty = " ".join(f"-liberty {f}" for f in options.liberty if not has_macros(f))
    areas = " ".join(f"-liberty {f}" for f in options.liberty)
    constraints = directory / "abc.constr"
    # Constants need cells, because routers don't take them.
    ties = "hilomap -singleton " + " ".join(
        f"-{kind}cell {' '.join(report[name])}"
        for kind, name in (("hi", "tie_high"), ("lo", "tie_low"))
        if name in report
    )
    generic = directory / f"generic-{adder}.il"
    done = run(
        "yosys",
        "-p",
        (
            f"read_verilog -sv {rtl}; synth -flatten -top {top} {ADDERS[adder]}; "
            f"dfflibmap -liberty {flops} {avoided}; opt; select {top}; write_rtlil -selected {generic}"
        ),
    )
    if done.returncode == TIMED_OUT:
        return [(float("inf"), float("inf"))] * options.runs
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]

    def one(seed: int) -> tuple[float, float]:
        out, shuffled = directory / f"yosys-{adder}-{seed}.v", directory / f"generic-{adder}-{seed}.il"
        shuffled.write_text(shuffle_rtlil(generic.read_text(), seed))
        script = (
            f"read_rtlil {shuffled}; "
            f"abc -exe {options.reference_abc} {liberty} {avoided} -constr {constraints} -script {options.script}; "
            f"opt_clean -purge; setundef -zero; {ties}; stat {areas}; write_verilog -noattr -noexpr -nohex -nodec {out}"
        )
        with CORES:
            done = run("yosys", "-p", script, seconds=options.seconds)
        if done.returncode == TIMED_OUT:
            # ABC can loop for ever in its buffering or sizing.
            return float("inf"), float("inf")
        assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
        area = float(re.findall(r"Chip area for .*: +(\S+)", done.stdout)[-1])
        return time_netlist(options, out, top, clocks, report), area

    with ThreadPoolExecutor(options.runs) as pool:
        return list(pool.map(one, range(options.runs)))


def best_yosys(
    options: argparse.Namespace, rtl: Path, top: str, clocks: list[str], report: dict, directory: Path
) -> tuple[str, list]:
    """The adder with the best median delay, and the delay and area of each run with it."""
    (directory / "abc.constr").write_text(
        f"set_driving_cell {report['input_driver'][0]}\nset_load {report['output_load'][0]} [all_outputs]\n"
    )
    with ThreadPoolExecutor(len(ADDERS)) as pool:
        runs = dict(zip(ADDERS, pool.map(lambda a: yosys(options, rtl, top, clocks, report, a, directory), ADDERS)))
    adder = min(ADDERS, key=lambda a: statistics.median(r[0] for r in runs[a]))
    return adder, runs[adder]


def clocks_of(ir: str) -> list[str]:
    return re.findall(r'input "(\S+)" clock', ir)


def our_netlist(period: float, seed: int) -> str:
    return f"ours-{period:.0f}-{seed}.v"


def map_ours(
    options: argparse.Namespace, directory: Path, top: str, clocks: list[str], period: float, seed: int
) -> tuple:
    """The delay by OpenSTA, the area and the report of our netlist."""
    ours, ir = directory / our_netlist(period, seed), directory / f"in-{seed}.ir"
    ir.write_text(shuffle_ir((directory / "in.ir").read_text(), seed))
    report = map_report(options, ir, ours, "--period", str(period))
    delay = time_netlist(options, ours, top, clocks, report)
    own = float(report["delay"][0])
    assert abs(own - delay) < 0.01 * delay, f"our timer says {own} and OpenSTA says {delay}"
    return delay, float(report["area"][0]), report


def compare(options: argparse.Namespace, arguments: list[str], rtl: Path) -> str:
    imported = run(options.importer, *arguments)
    if imported.returncode:
        return imported.stderr
    ir = imported.stdout
    top = re.search(r'^module "(.*)"', ir, re.MULTILINE).group(1)
    clocks = clocks_of(ir)
    seeds = range(options.runs)
    with nullcontext(tempfile.mkdtemp(dir=options.keep)) if options.keep else tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "in.ir").write_text(ir)
        # Ours uses every core by itself, so its runs go one at a time.
        ours = [map_ours(options, directory, top, clocks, 0, k) for k in seeds]
        report = ours[0][2]
        adder, theirs = best_yosys(options, rtl, top, clocks, report, directory)
        columns = [[r[k] for r in runs] for runs in (ours, theirs) for k in (0, 1)]
        middle = [statistics.median(c) for c in columns]
        our_delay, our_area, their_delay, their_area = middle
        if options.keep:
            netlists = {
                "ours": [our_netlist(0, k) for k in seeds],
                "equal": [our_netlist(their_delay, k) for k in seeds],
                "yosys": [f"yosys-{adder}-{k}.v" for k in seeds],
            }
            delays = {"ours": our_delay, "yosys": their_delay}
            macros = [f for f in options.liberty if has_macros(f)]
            summary = summarize(top, clocks, netlists, delays, max(our_area, their_area), report, macros)
            (directory / "summary.json").write_text(json.dumps(summary))
        text = f"{top:24} " + " | ".join(f"{m:6.1f} {min(c):6.1f}-{max(c):6.1f}" for m, c in zip(middle, columns))
        text += f" | {our_delay / their_delay:.3f} {our_area / their_area:.3f}"
        if their_delay < float("inf"):
            # The same speed as Yosys, to compare area alone.
            same = [map_ours(options, directory, top, clocks, their_delay, k) for k in seeds]
            slow, small = (statistics.median(r[k] for r in same) for k in (0, 1))
            text += f" | {slow / their_delay:.3f} {small / their_area:.3f}"
        print(f"{text}  {adder}", flush=True)
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc", "sta"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--script", required=True)
    parser.add_argument("--reference-abc", default="yosys-abc")
    parser.add_argument("--rtl", nargs="*", default=[])
    parser.add_argument("--designs", nargs="+")
    parser.add_argument("--dont-use", default="")
    parser.add_argument("--seconds", type=int, default=50, help="how long Yosys and ABC may take for one netlist")
    parser.add_argument(
        "--runs", type=int, default=5, help="runs for each tool, with the design in another order each time"
    )
    parser.add_argument("--map", default="")
    parser.add_argument("--keep", help="a directory to leave the netlists in, for route.py")
    options = parser.parse_args()
    print(
        f"{'':24} {'our delay':^20} | {'our area':^20} | {'Yosys delay':^20} | {'Yosys area':^20} | {'ratios':^11} | same speed"
    )
    if options.designs:
        ibex, mock_alu, *only = options.designs
        return designs(ibex, mock_alu, only, partial(compare, options))
    with ThreadPoolExecutor(4) as pool:
        problems = list(pool.map(lambda f: compare(options, [f], Path(f)), options.rtl))
    print("".join(problems), end="")
    return int(any(problems))


if __name__ == "__main__":
    sys.exit(main())
