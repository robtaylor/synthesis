"""Check how often our timing before placement picks the RTL that's fastest after routing.

    python3 tests/gate/pick_variants.py IMPORTER SYNTH ABC LIBERTY... --work DIRECTORY [--dont-use NAMES] [--runs 5]
        [--jobs 5] [--only NAMES]

Each directory in tests/gate/variants has the same function written in several ways. Every version is mapped
several times with its input shuffled, and each of those netlists is routed with another seed. All versions of
a function get the same clock. One version counts as faster than another if the ranges of their routed
delays don't overlap. Routing runs that are already in DIRECTORY are used again if their input is the same.
"""

import argparse
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
from pathlib import Path

from check_netlists import map_report, run
from compare_yosys import shuffle_ir
from route import add_options, clearly_faster, route, spread, summarize

VARIANTS = Path(__file__).resolve().parent / "variants"


def prepare(options: argparse.Namespace, design: Path) -> dict:
    """Map every version of a function, and describe the netlists as route.py expects."""
    work = options.work / design.name
    work.mkdir(parents=True, exist_ok=True)
    netlists, delays, areas, report = {}, {}, [], {}
    for rtl in sorted(design.glob("*.sv")):
        imported = run(options.importer, str(rtl))
        assert imported.returncode == 0, imported.stderr
        found = []
        for k in range(options.runs):
            ir, out = work / f"{rtl.stem}-{k}.ir", work / f"{rtl.stem}-{k}.v"
            ir.write_text(shuffle_ir(imported.stdout, k))
            report = map_report(options, ir, out)
            found.append(float(report["delay"][0]))
            areas.append(float(report["area"][0]))
        netlists[rtl.stem] = [f"{rtl.stem}-{k}.v" for k in range(options.runs)]
        delays[rtl.stem] = statistics.median(found)
    return summarize(design.name, [], netlists, delays, max(areas), report, [])


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--dont-use", default="")
    parser.add_argument("--map", default="")
    add_options(parser)
    options = parser.parse_args()
    designs = [d for d in sorted(VARIANTS.iterdir()) if d.is_dir() and (not options.only or d.name in options.only)]
    summaries = {d.name: prepare(options, d) for d in designs}
    failed = False
    pairs = right = compared = picked = 0
    with ThreadPoolExecutor(options.jobs) as pool:
        runs = {
            (name, version): [
                pool.submit(route, options, options.work / name, s, version, k) for k in range(options.runs)
            ]
            for name, s in summaries.items()
            for version in s["netlists"]
        }
        for name, s in summaries.items():
            routed = {}
            for version in s["netlists"]:
                done = [r.result() for r in runs[name, version]]
                errors = {r["error"] for r in done if "error" in r}
                if errors:
                    failed = True
                    print(f"{name} {version}: {min(errors)}")
                else:
                    routed[version] = [r["delay"] for r in done]
            before = s["delays"]
            for version, delays in routed.items():
                print(f"{name:12}{version:14}{before[version]:8.1f} before, {spread(delays)} after", flush=True)
            for x, y in permutations(routed, 2):
                if clearly_faster(routed[x], routed[y]):
                    pairs += 1
                    right += before[x] < before[y]
                    if before[x] >= before[y]:
                        print(f"{name}: {x} is faster than {y}, but we expected otherwise")
            # Without all versions, there's no telling which one is best.
            if len(routed) == len(s["netlists"]):
                compared += 1
                choice = min(routed, key=lambda v: before[v])
                # A choice is fine unless another version is clearly faster.
                picked += not any(clearly_faster(d, routed[choice]) for d in routed.values())
    print(f"{right} of {pairs} clear differences predicted, and the best version picked for {picked} of {compared}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
