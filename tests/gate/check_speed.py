"""Measure the time and memory of the mapper next to an older one and Yosys, all on the same computer.

    python3 tests/gate/check_speed.py IMPORTER SYNTH ABC IBEX SCRIPT LIBERTY... --before SYNTH
        [--runs N] [--designs NAMES]

IBEX, SCRIPT and the Liberty files are those of check_results.py. The tables are Markdown.

The programs take turns, and the quickest of N runs counts. Only the ratios mean something, because CI's computers
differ. They still vary by several percent, so this shows a trend and never fails because something is slow.

The older mapper gets the IR of the new importer. If it can't read that, its columns say "n/a".

Yosys maps each design once in each run, with its default adders. compare_yosys.py runs it 15 times and takes the best adders.
Turning SystemVerilog into the Verilog that Yosys reads isn't counted.

Memory comes from one more run of each mapper. It's the peak of the largest process, so that of ABC if the mapper needs less.
"""

import argparse
import re
import resource
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import run
from check_netlists import map_command, map_design, map_report, read
from check_results import import_arguments, plain_verilog, rtl_of

DESIGNS = ("mac", "sums", "ibex_core")


def timed(job: Callable[[], object]) -> tuple[float, float]:
    """The time that a job takes, and the CPU time of the programs that it starts."""

    def used() -> float:
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime

    start, before = time.monotonic(), used()
    job()
    return time.monotonic() - start, used() - before


# In a Python of its own, because the system only tells the peak of all children so far.
PEAK = "import resource, subprocess, sys; subprocess.run(sys.argv[1:], stdout=subprocess.DEVNULL, check=True); "
PEAK += "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"


def peak(command: list[str]) -> float:
    """The most memory that a command needs, in MB."""
    done = run(sys.executable, "-c", PEAK, *command)
    assert done.returncode == 0, done.stderr[-2000:]
    # Linux counts in KiB, and macOS in bytes.
    return int(done.stdout) * (1 if sys.platform == "darwin" else 1024) / 1e6


def yosys_script(options: argparse.Namespace, rtl: Path, top: str, report: dict, directory: Path) -> str:
    """What compare_yosys.py does with a design, in one go and without shuffling it."""
    constraints = directory / "abc.constr"
    constraints.write_text(
        f"set_driving_cell {report['input_driver'][0]}\nset_load {report['output_load'][0]} [all_outputs]\n"
    )
    flops = next(f for f in options.liberty if re.search(r"^\s*ff\s*\(", read(f), re.MULTILINE))
    liberty = " ".join(f"-liberty {f}" for f in options.liberty)
    return (
        f"read_verilog -sv {rtl}; synth -flatten -top {top}; dfflibmap -liberty {flops}; opt; "
        f"abc -exe yosys-abc {liberty} -constr {constraints} -script {options.script}; opt_clean -purge; "
        f"setundef -zero; hilomap -singleton -hicell {' '.join(report['tie_high'])} "
        f"-locell {' '.join(report['tie_low'])}; write_verilog -noattr {directory / 'yosys.v'}"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc", "ibex", "script"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--before", required=True, help="the older mapper")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--designs", nargs="+", default=DESIGNS)
    parser.set_defaults(map="", dont_use="")
    options = parser.parse_args()
    older = argparse.Namespace(**{**vars(options), "synth": options.before})
    print("Seconds, with CPU seconds in brackets. Ratios below 1 mean that we're faster.\n")
    columns = ("Design", "Import", "Map", "Map before", "Yosys", "Map, relative to before", "All, relative to Yosys")
    columns += ("Memory of map, MB", "Memory before, MB")
    print(f"| {' | '.join(columns)} |\n|{'---|' * len(columns)}")
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        ir, out, rtl = (directory / f for f in ("in.ir", "out.v", "plain.v"))

        def succeed(*command: str) -> str:
            done = run(*command)
            assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
            return done.stdout

        # The driver, load and tie cells only depend on the library, so a small design tells them for all.
        ir.write_text(succeed(options.importer, str(rtl_of("hierarchy"))))
        surroundings = map_report(options, ir, out)

        def measure(design: str) -> str:
            importing = [options.importer, *import_arguments(options, design)]
            ir.write_text(succeed(*importing))
            rtl.write_text(plain_verilog(options, design))
            script = yosys_script(options, rtl, design, surroundings, directory)
            failed = []

            def map_before() -> None:
                if map_design(older, ir, out).returncode:
                    failed.append(design)

            jobs = [
                lambda: succeed(*importing),
                lambda: map_report(options, ir, out),
                map_before,
                lambda: succeed("yosys", "-q", "-p", script),
            ]
            turns = [[timed(job) for job in jobs] for _ in range(options.runs)]
            best = [min(times) for times in zip(*turns)]
            imported, ours, before, yosys = (wall for wall, _ in best)
            cells = [f"{wall:.1f} ({cpu:.1f})" for wall, cpu in best]
            ratios = [f"{ours / before:.2f}", f"{(imported + ours) / yosys:.2f}"]
            if failed:
                cells[2] = ratios[0] = "n/a"
            memory = [f"{peak(map_command(options, ir, out)):.0f}"]
            memory.append("n/a" if failed else f"{peak(map_command(older, ir, out)):.0f}")
            return f"| {' | '.join([design, *cells, *ratios, *memory])} |"

        for design in options.designs:
            print(measure(design), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
