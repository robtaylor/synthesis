"""Place and route netlists from compare_yosys.py with OpenROAD-flow-scripts, and compare the results.

    python3 tests/gate/route.py DIRECTORY [--runs 5] [--jobs 3] [--platform asap7] [--utilization 50]
        [--equal-speed] [--flow DIR] [--global-only] [--clocks FILE]

DIRECTORY is what compare_yosys.py got as `--keep`. The flow runs in Docker, or without it with --flow. Each netlist is routed several
times with different random seeds, because a single run is noisy. For Yosys, each run takes another of its
netlists. Both tools get the same clock period, which
is well below the delay of either netlist before placement. The flow stops working on timing once the clock is
met, so a run that meets it says nothing about how fast the netlist can be, and counts as an error.
With --equal-speed, our netlists are the ones that only aimed for the speed of Yosys, to compare area.
The delay is the period minus the worst setup slack. Paths from and to ports are right only if the clock tree takes about
as long as `--latency` says. The delay between registers doesn't depend on that. Times are in ps.
"""

import argparse
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


@dataclass(frozen=True)
class Platform:
    """What differs between the platforms of OpenROAD-flow-scripts. All of their libraries have to use ps."""

    # The latency assumed for a small clock tree. Ports get it too, so that paths from and to them are comparable
    # with the ones between registers.
    latency: float
    # Designs with less cell area than this get a sparser die, because their rows are too short to fill well.
    small: float
    # How many fF the library's unit of capacitance has, because the constraints use that unit.
    capacitance: float = 1
    # Whether the flow's area of standard cells has fill and tap cells in it, because their LEF class doesn't tell.
    counts_fill: bool = False
    # More lines for the flow's configuration.
    settings: str = ""


PLATFORMS = {
    # The latency is what the flow's own designs assume.
    "asap7": Platform(latency=36, small=30),
    # One flavour of cells, which has to match the library that the netlists were made for. The latency is what the
    # clock tree of `sums` gets. The platform has no extraction rules, so the final delay uses the wires of the
    # global router.
    "gt2n": Platform(
        latency=90,
        small=8,
        capacitance=1000,
        counts_fill=True,
        settings="""export GT2N_USE_W = w13
export GT2N_USE_VT = svt
export MAX_ROUTING_LAYER = M7
""",
    ),
}
TOOLS = ("ours", "yosys")
# The utilization of small designs, in percent.
SPARSE = 20
# The runs that haven't finished.
RUNNING: set[subprocess.Popen] = set()
STARTING = threading.Lock()
STOPPING = threading.Event()


def summarize(
    top: str, clocks: list[str], netlists: dict, delays: dict, area: float, report: dict, macros: list[str]
) -> dict:
    """What `route` needs to know about a design. `netlists` and `delays` are by tool or version, `area` is the
    largest one, `report` comes from any of our netlists, and `macros` are Liberty files."""
    return {
        "top": top,
        "clocks": clocks,
        "netlists": netlists,
        "delays": delays,
        "area": area,
        "driver": report["input_driver"][0],
        "load": report["output_load"][0],
        "macros": macros,
    }


def read_clocks(path: Path, ports: list[str]) -> list[list[str]]:
    """The clock ports in groups that have nothing to do with each other.

    The file has a line `clock NAME` for each clock port of the design, and `sync NAME NAME...` for clocks whose
    paths to each other count. A comment starts with a `#` at the start of a word.
    """
    groups: list[list[str]] = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        place = f"{path}:{number}: error:"
        words = re.sub(r"(^|\s)#.*", "", line).split()
        if not words:
            continue
        kind, *names = words
        known = [name for group in groups for name in group]
        if kind == "clock" and len(names) == 1:
            assert names[0] in ports, f"{place} the design has no clock port {names[0]}, only {' '.join(ports)}"
            assert names[0] not in known, f"{place} {names[0]} is there twice"
            groups.append(names)
        elif kind == "sync" and len(set(names)) > 1:
            for name in names:
                assert name in known, f"{place} no line before this one says 'clock {name}'"
            apart = [group for group in groups if not set(group) & set(names)]
            groups = [*apart, [name for group in groups if group not in apart for name in group]]
        else:
            raise AssertionError(f"{place} expected 'clock NAME' or 'sync NAME NAME...'")
    missing = set(ports) - {name for group in groups for name in group}
    assert not missing, f"{path}: error: clock ports without a line: {' '.join(sorted(missing))}"
    # The order of the lines doesn't change the constraints, so that finished runs are used again.
    return sorted((sorted(group, key=ports.index) for group in groups), key=lambda group: ports.index(group[0]))


def constraints(platform: Platform, summary: dict, period: float, latency: float, groups: list[list[str]]) -> str:
    # Ports that share a clock are timed as synchronous, and the flow then repairs hold times between them.
    clocks = {f"c{number or ''}": " ".join(group) for number, group in enumerate(groups)}
    load = summary["load"]
    if platform.capacitance != 1:
        load = f"{float(load) / platform.capacitance:.6g}"
    lines = [f"create_clock -name io -period {period}", f"set_clock_latency {latency} [get_clocks io]"]
    inputs = "[all_inputs -no_clocks]" if clocks else "[all_inputs]"
    for name, members in clocks.items():
        lines += [
            f"create_clock -name {name} -period {period} [get_ports {{{members}}}]",
            f"set_clock_latency {latency} [get_clocks {name}]",
        ]
    # A single group would be cut off from `io` too.
    if len(clocks) > 1:
        lines.append("set_clock_groups -asynchronous " + " ".join(f"-group {name}" for name in clocks))
    return "\n".join(
        [
            *lines,
            f"set_input_delay 0 -clock io {inputs}",
            "set_output_delay 0 -clock io [all_outputs]",
            f"set_driving_cell -lib_cell {summary['driver']} {inputs}",
            f"set_load {load} [all_outputs]",
            f"set_false_path -hold -from {inputs}",
            "set_false_path -hold -to [all_outputs]\n",
        ]
    )


def run_flow(options: argparse.Namespace, root: Path, work: Path, log: TextIO) -> None:
    make = [f"DESIGN_CONFIG={root}/config.mk", f"WORK_HOME={root}/run", f"NUM_CORES={options.cores}", "finish"]
    if options.flow:
        command = ["make", "-C", str(options.flow), *make]
        seconds = options.seconds
    else:
        command = ["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{work.resolve()}:{root}"]
        command += ["-w", "/OpenROAD-flow-scripts/flow", options.image, "timeout", str(options.seconds), "make", *make]
        # The container stops by itself.
        seconds = None
    with STARTING:
        if STOPPING.is_set():
            return
        # Its own process group, so that the tools stop together with `make`.
        flow = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        RUNNING.add(flow)
    try:
        flow.wait(seconds)
    except subprocess.TimeoutExpired:
        os.killpg(flow.pid, signal.SIGTERM)
        flow.wait()
    finally:
        RUNNING.discard(flow)


def stop_all() -> None:
    """Stops all runs and lets no other start. Only the main thread gets a Ctrl-C."""
    with STARTING:
        STOPPING.set()
        for flow in list(RUNNING):
            if flow.poll() is None:
                os.killpg(flow.pid, signal.SIGTERM)


def route(options: argparse.Namespace, design: Path, summary: dict, tool: str, seed: int) -> dict:
    """The metrics of one run, or its error."""
    platform = PLATFORMS[options.platform]
    # Runs without Docker are kept apart, because their tools have other versions.
    folder = summary.get("folder", "route") + ("-native" if options.flow else "")
    folder += "-global" if options.global_only else ""
    work = design / folder / f"{tool}-{seed}"
    # Docker has the run in /work.
    root = work.resolve() if options.flow else Path("/work")
    netlists = summary["netlists"][tool]
    ports = summary["clocks"]
    groups = summary.get("groups", [ports] if ports else [])
    period = round(options.tightness * min(summary["delays"].values()), 1)
    utilization = min(options.utilization, SPARSE) if summary["area"] < platform.small else options.utilization
    macros = [Path(f) for f in summary.get("macros", [])]
    # Macros with a LEF file next to their library bring their own views. The flow has those of its own macros.
    own = [f for f in macros if f.with_suffix(".lef").exists()]
    views = "".join(
        f"export ADDITIONAL_{kind}S = "
        + " ".join(f"{root if f in own else place}/{f.stem}.{kind.lower()}" for f in macros)
        + "\n"
        for kind, place in (("LEF", "$(PLATFORM_DIR)/lef"), ("LIB", "$(PLATFORM_DIR)/lib/NLDM"))
    )
    if own:
        # They have no layout.
        views += "export GDS_ALLOW_EMPTY = .*\n"
    # The default channel of 20 um between macros doesn't fit in a small core. The flow's own small designs use this.
    views += "export RTLMP_MIN_CHANNEL_SIZE = 8 8\n"
    inputs = {
        "config.mk": f"""export PLATFORM = {options.platform}
export DESIGN_NAME = {summary["top"]}
export DESIGN_NICKNAME = d
export VERILOG_FILES = {root}/netlist.v
export SYNTH_NETLIST_FILES = {root}/netlist.v
export CORNER = {options.corner}
export SDC_FILE = {root}/constraint.sdc
export CORE_UTILIZATION = {utilization}
export CORE_ASPECT_RATIO = 1
export CORE_MARGIN = 1
export PLACE_DENSITY_LB_ADDON = 0.20
export GPL_RANDOM_SEED = {seed}
export GRT_SEED = {seed}
export OR_SEED = {seed}
{platform.settings}{views if macros else ""}{"export SKIP_DETAILED_ROUTE = 1" if options.global_only else ""}""",
        "constraint.sdc": constraints(platform, summary, period, options.latency or platform.latency, groups),
        "netlist.v": (design / netlists[seed % len(netlists)]).read_text(),
    }
    inputs |= {view.name: view.read_text() for f in own for view in (f, f.with_suffix(".lef"))}
    if options.flow:
        inputs["flow"] = f"{options.flow.resolve()}\n{os.environ.get('OPENROAD_EXE')}\n"
    same = work.exists() and all((work / n).exists() and (work / n).read_text() == t for n, t in inputs.items())
    if not same:
        # Only ever remove a directory that this script made.
        if work.exists():
            assert (work / "config.mk").exists(), f"{work} isn't a run"
            shutil.rmtree(work)
        work.mkdir(parents=True)
        for name, text in inputs.items():
            (work / name).write_text(text)
    found = list(work.glob("run/logs/**/6_report.json"))
    if not found:
        with (work / "log").open("w") as log:
            run_flow(options, root, work, log)
        found = list(work.glob("run/logs/**/6_report.json"))
    if not found:
        errors = re.findall(r"^\[ERROR.*", (work / "log").read_text(), re.MULTILINE)
        return {"error": (errors or ["no report"])[0]}
    metrics = json.loads(found[0].read_text())
    slack = metrics["finish__timing__setup__ws"]
    if slack >= 0:
        return {"error": f"met the clock of {period}, so the delay means nothing"}
    area = metrics["finish__design__instance__area__stdcell"]
    if platform.counts_fill:
        area -= metrics["finish__design__instance__area__class:other"]
    # Between registers, the real clock tree counts at both ends, so the assumed latency makes no difference.
    fastest = min((v for k, v in metrics.items() if re.fullmatch(r"finish__timing__fmax__clock:c\d*", k)), default=0)
    return {"delay": period - slack, "area": area, "inside": 1e12 / fastest if fastest else 0.0}


def spread(values: list[float]) -> str:
    return f"{statistics.median(values):8.1f} ({min(values):.1f}-{max(values):.1f})"


def clearly_faster(a: list[float], b: list[float]) -> bool:
    """Runs that don't overlap at all are taken as a real difference."""
    return max(a) < min(b)


def add_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--platform", choices=PLATFORMS, default="asap7")
    parser.add_argument("--utilization", type=int, default=50)
    parser.add_argument("--corner", default="TC", help="has to match the libraries that the netlists were made for")
    parser.add_argument(
        "--tightness", type=float, default=0.75, help="the clock period, relative to the faster netlist"
    )
    parser.add_argument("--cores", type=int, default=2, help="how many each run may use")
    parser.add_argument("--seconds", type=int, default=3000, help="how long each run may take")
    parser.add_argument(
        "--latency",
        type=float,
        help="how long the clock takes to the registers. Large designs need more than the default",
    )
    parser.add_argument(
        "--global-only",
        action="store_true",
        help="leave out detailed routing, which takes the most time and memory, and time the wires of the global router",
    )
    parser.add_argument("--image", default="openroad/orfs:latest")
    parser.add_argument(
        "--flow",
        type=Path,
        help="run without Docker, with this `flow` directory of OpenROAD-flow-scripts. route.nix has it and the tools",
    )
    parser.add_argument("--only", nargs="*", default=[], help="modules to route, instead of all of them")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    add_options(parser)
    parser.add_argument("--equal-speed", action="store_true")
    parser.add_argument(
        "--clocks",
        type=Path,
        help="a file with a line 'clock NAME' for each clock port, and then 'sync NAME NAME...' for related ones. "
        "Paths between others aren't timed. If such a path was the slowest before placement, lower --tightness. "
        "Without the file, all clock ports are one clock. Use --only if the designs have different clock ports",
    )
    options = parser.parse_args()
    if options.flow:
        assert (options.flow / "Makefile").exists(), f"{options.flow} isn't the flow directory"
        assert not re.search(r"\s", str(options.directory.resolve())), "make can't handle spaces in paths"
    designs = {}
    for path in sorted(options.directory.glob("*/summary.json")):
        summary = json.loads(path.read_text())
        if options.equal_speed:
            theirs = summary["netlists"]["yosys"]
            summary["netlists"] = {"ours": summary["netlists"]["equal"], "yosys": theirs}
            summary["delays"] = {"yosys": summary["delays"]["yosys"]}
            summary["folder"] = "route-equal"
        if not options.only or summary["top"] in options.only:
            if options.clocks:
                summary["groups"] = read_clocks(options.clocks, summary["clocks"])
            designs[summary["top"]] = (path.parent, summary)
    assert designs, "nothing to route"
    seeds = range(1, options.runs + 1)
    failed = False
    with ThreadPoolExecutor(options.jobs) as pool:
        try:
            runs = {
                (top, tool, seed): pool.submit(route, options, *designs[top], tool, seed)
                for top in designs
                for seed in seeds
                for tool in TOOLS
            }
            for top in designs:
                results = {}
                for tool in TOOLS:
                    done = [runs[top, tool, seed].result() for seed in seeds]
                    results[tool] = [r for r in done if "error" not in r]
                    for error in sorted({r["error"] for r in done if "error" in r}):
                        failed = True
                        print(f"{top} {tool}: {error}")
                if not all(results.values()):
                    continue
                delays, areas, inside = (
                    {t: [r[k] for r in rs] for t, rs in results.items()} for k in ("delay", "area", "inside")
                )
                ratios = [statistics.median(x["ours"]) / statistics.median(x["yosys"]) for x in (delays, areas)]
                is_clear = any(clearly_faster(delays[x], delays[y]) for x, y in (TOOLS, TOOLS[::-1]))
                print(
                    f"{top:24} delay {spread(delays['ours'])} | {spread(delays['yosys'])} | {ratios[0]:.3f}"
                    f"{' ' if is_clear else '~'} area {spread(areas['ours'])} | {spread(areas['yosys'])} | {ratios[1]:.3f}"
                    f" between registers {spread(inside['ours'])} | {spread(inside['yosys'])}",
                    flush=True,
                )
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            stop_all()
            raise
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
