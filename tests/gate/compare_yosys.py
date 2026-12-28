"""Compare our netlists with those from Yosys and ABC, both timed by OpenSTA.

    python3 tests/gate/compare_yosys.py IMPORTER SYNTH ABC STA LIBERTY... --script SCRIPT
        (--rtl FILES | --designs IBEX MOCK_ALU [modules]) [--dont-use NAMES] [--map OPTIONS]

SCRIPT is a mapping script for ABC, such as flow/scripts/abc_speed.script in OpenROAD-flow-scripts. Yosys
runs once for each of its adders, and the fastest result counts. Both tools get the same cells, input
drivers and output loads. The last two columns are for a second run of ours that aims for the speed of Yosys. Times are in ps, and area is in the library's unit.
"""

import argparse
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import TIMED_OUT, run
from check_designs import designs
from check_netlists import map_design

PERIOD = 1_000_000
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


def yosys(
    options: argparse.Namespace, rtl: Path, top: str, clocks: list[str], report: dict, adder: str, directory: Path
) -> tuple:
    out = directory / f"yosys-{adder}.v"
    constraints = directory / "abc.constr"
    constraints.write_text(
        f"set_driving_cell {report['input_driver'][0]}\nset_load {report['output_load'][0]} [all_outputs]\n"
    )
    avoided = " ".join(f"-dont_use {n}" for n in options.dont_use.split(",") if n)
    flops = next(f for f in options.liberty if re.search(r"^\s*ff\s*\(", read(f), re.MULTILINE))
    liberty = " ".join(f"-liberty {f}" for f in options.liberty)
    done = run(
        "yosys",
        "-p",
        f"read_verilog -sv {rtl}; synth -flatten -top {top} {ADDERS[adder]}; "
        f"dfflibmap -liberty {flops} {avoided}; opt; "
        f"abc -exe {options.reference_abc} {liberty} {avoided} -constr {constraints} -script {options.script}; opt_clean -purge; "
        f"setundef -zero; stat {liberty}; write_verilog -noattr -noexpr -nohex -nodec {out}",
        seconds=options.seconds,
    )
    if done.returncode == TIMED_OUT:
        # ABC can loop for ever in its buffering or sizing.
        return float("inf"), float("inf")
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
    area = float(re.findall(r"Chip area for .*: +(\S+)", done.stdout)[-1])
    return time_netlist(options, out, top, clocks, report), area


def read(path: str) -> str:
    if path.endswith(".gz"):
        return run("gzip", "-dc", path).stdout
    return Path(path).read_text()


def map_ours(
    options: argparse.Namespace, directory: Path, top: str, clocks: list[str], period: float
) -> tuple[float, float, dict]:
    """The delay by OpenSTA, the area and the report of our netlist."""
    ours = directory / f"ours-{period:.0f}.v"
    avoided = ["--dont-use", options.dont_use] if options.dont_use else []
    done = map_design(options, directory / "in.ir", ours, "--period", str(period), *avoided)
    assert done.returncode == 0, done.stderr
    report = {line.split()[0]: line.split()[1:] for line in done.stdout.splitlines()}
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
    clocks = re.findall(r'input "(\S+)" clock', ir)
    with nullcontext(tempfile.mkdtemp(dir=options.keep)) if options.keep else tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "in.ir").write_text(ir)
        delay, area, report = map_ours(options, directory, top, clocks, 0)
        with ThreadPoolExecutor(3) as pool:
            results = dict(
                zip(ADDERS, pool.map(lambda a: yosys(options, rtl, top, clocks, report, a, directory), ADDERS))
            )
        adder = min(results, key=lambda a: results[a])
        their_delay, their_area = results[adder]
        text = f"{top:24} {delay:8.1f} {area:9.1f} | {their_delay:8.1f} {their_area:9.1f} | {delay / their_delay:6.3f} {area / their_area:6.3f}"
        if their_delay < float("inf"):
            # The same speed as Yosys, to compare area alone.
            slow, small, _ = map_ours(options, directory, top, clocks, their_delay)
            text += f" | {slow / their_delay:6.3f} {small / their_area:6.3f}"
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
    parser.add_argument("--map", default="")
    parser.add_argument("--keep", help="a directory for the working files, instead of the usual temporary one")
    options = parser.parse_args()
    print(
        f"{'':24} {'ours':^18} | {'Yosys':^18} | {'ratio':^13} | same speed\n"
        f"{'':24} {'delay':>8} {'area':>9} | {'delay':>8} {'area':>9} | {'delay':>6} {'area':>6} | {'delay':>6} {'area':>6}"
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
