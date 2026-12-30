"""Map a few designs, and compare the delay and area with stored ones and with those of Yosys.

    python3 tests/gate/check_results.py IMPORTER SYNTH ABC IBEX SCRIPT LIBERTY... [--update] [--yosys STA]

IBEX is a checkout of https://github.com/lowRISC/ibex, SCRIPT is flow/scripts/abc_speed.script in
OpenROAD-flow-scripts, and the Liberty files are those of ASAP7. Times are in ps, and area is in the library's unit.
The tables are Markdown.

The mapper always gives the same result, so any difference from results.json comes from a change. If it's meant,
`--update` writes the new numbers.

The results of Yosys are in yosys.json. Each has a key made from the version of Yosys and everything else that they
depend on. When a key is no longer right, `--yosys` makes those results again. That needs OpenSTA and sv2v, and the
version of Yosys in .github/tools.sh. The version of OpenSTA and sv2v isn't part of the key.
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import KEEP, run
from check_designs import ibex_import, ibex_verilog
from check_netlists import TEST_RAM, map_report
from compare_yosys import ADDERS, best_yosys

RESULTS, YOSYS = (Path(__file__).with_name(name) for name in ("results.json", "yosys.json"))
# Stands for the delay that Yosys gets, to compare the area at the same speed.
SAME = "--period yosys"
# The options to map each design with. Those with `SAME` are compared with Yosys.
RUNS = {
    "mac": ["", SAME, "--period 300"],
    "sums": ["", SAME],
    "boundaries": ["--keep-levels 9"],
    "hierarchy": ["--keep-levels 9"],
    "macros": ["--keep-levels 9"],
    "ibex_core": ["", SAME, "--period 1300", "--keep-levels 1", "--period 1300 --keep-levels 1"],
}
SEEDS = 5
# Long enough for any run that ends at all, because ABC can loop for ever.
SECONDS = 300


def yosys_key(options: argparse.Namespace, source: str, report: dict[str, list[str]]) -> str:
    """Changes with everything that the results of Yosys depend on."""
    version = re.search(r"git sha1 (\w+)", run("yosys", "-V").stdout)
    assert version, "Yosys doesn't tell its version"
    surroundings = [report.get(k) for k in ("input_driver", "output_load", "tie_high", "tie_low")]
    files = [hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in (options.script, *options.liberty)]
    parts = [version[1], source, surroundings, files, ADDERS, SEEDS, SECONDS]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def run_yosys(options: argparse.Namespace, design: str, ir: str, report: dict[str, list[str]], directory: Path) -> dict:
    """The medians of several runs with the design in another order each time."""
    rtl = directory / "plain.v"
    is_ibex = design.startswith("ibex")
    rtl.write_text(ibex_verilog(options.ibex, design) if is_ibex else rtl_of(design).read_text())
    settings = argparse.Namespace(
        **vars(options), sta=options.yosys, runs=SEEDS, seconds=SECONDS, reference_abc="yosys-abc"
    )
    adder, runs = best_yosys(settings, rtl, design, re.findall(r'input "(\S+)" clock', ir), report, directory)
    delays, areas = zip(*runs)
    assert max(delays) < float("inf"), f"a run of {design} took more than {SECONDS} s"
    return {
        "delay": round(statistics.median(delays), 2),
        "area": round(statistics.median(areas), 2),
        "delays": [round(min(delays), 2), round(max(delays), 2)],
        "adder": adder,
    }


def rtl_of(design: str) -> Path:
    return ROOT / f"importer/tests/rtl/{design}.sv"


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc", "ibex", "script"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--yosys", metavar="STA")
    parser.set_defaults(map="", dont_use="")
    options = parser.parse_args()
    options.liberty.append(str(TEST_RAM))
    old, theirs = (json.loads(p.read_text()) if p.exists() else {} for p in (RESULTS, YOSYS))
    new, stale, comparison = {}, [], []
    print("| Design | Options | Delay | Before | Area | Before | Time, s |\n|---|---|---|---|---|---|---|")
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        ir, out = directory / "in.ir", directory / "out.v"
        for design, settings in RUNS.items():
            is_ibex = design.startswith("ibex")
            arguments = ibex_import(options.ibex, design) if is_ibex else [str(rtl_of(design))]
            imported = run(options.importer, KEEP, *arguments)
            assert imported.returncode == 0, imported.stderr
            ir.write_text(imported.stdout)
            source = (
                run("git", "-C", options.ibex, "rev-parse", "HEAD").stdout if is_ibex else rtl_of(design).read_text()
            )
            for setting in settings:
                if setting == SAME and design not in theirs:
                    continue
                start = time.monotonic()
                period = setting.replace(SAME, f"--period {theirs.get(design, {}).get('delay')}")
                report = map_report(options, ir, out, *period.split())
                key = f"{design} {setting}".strip()
                now = new[key] = {k: round(float(report[k][0]), 2) for k in ("delay", "area")}
                was = old.get(key, {})
                cells = [
                    f"{now[k]} | {'same' if was.get(k) == now[k] else was.get(k, 'none')}" for k in ("delay", "area")
                ]
                print(f"| {design} | `{setting}` | {' | '.join(cells)} | {time.monotonic() - start:.0f} |", flush=True)
                if setting == "" and SAME in settings:
                    current = yosys_key(options, source, report)
                    if theirs.get(design, {}).get("key") != current:
                        if options.yosys:
                            theirs[design] = {
                                "key": current,
                                **run_yosys(options, design, imported.stdout, report, directory),
                            }
                        else:
                            stale.append(design)
            if design in theirs:
                yosys, fast, same = theirs[design], new[design], new[f"{design} {SAME}"]
                ratios = [mine[k] / yosys[k] for mine in (fast, same) for k in ("delay", "area")]
                low, high = yosys["delays"]
                comparison.append(
                    f"| {design} | {yosys['delay']} ({low} to {high}) | {yosys['area']} | "
                    + " | ".join(f"{r:.2f}" for r in ratios)
                    + " |"
                )
    print("\nOurs relative to Yosys, before placement. Below 1 is better:\n")
    print("| Design | Yosys delay | Yosys area | Delay | Area | Delay at its speed | Area at its speed |")
    print("|---|---|---|---|---|---|---|\n" + "\n".join(comparison))
    if options.yosys:
        YOSYS.write_text(json.dumps(theirs, indent=2) + "\n")
    if options.update:
        RESULTS.write_text(json.dumps(new, indent=2) + "\n")
        return 0
    if stale:
        print(f"\nThe results of Yosys for {', '.join(stale)} are out of date. Run this with `--yosys STA --update`.")
    if new != old:
        print("\nThe results changed. If that's meant, run this again with `--update` and commit results.json.")
    return int(new != old or bool(stale))


if __name__ == "__main__":
    sys.exit(main())
