"""Map a few designs and compare the delay and area with the ones in results.json.

    python3 tests/gate/check_results.py IMPORTER SYNTH ABC IBEX LIBERTY... [--update]

IBEX is a checkout of https://github.com/lowRISC/ibex, and the Liberty files are those of ASAP7. The mapper always
gives the same result, so any difference comes from a change. If it's meant, `--update` writes the new numbers.
Times are in ps, and area is in the library's unit. The table is Markdown.
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "importer/tests"))

from check import KEEP, run
from check_designs import ibex_import
from check_netlists import TEST_RAM, map_report

RESULTS = Path(__file__).with_name("results.json")
# The options to map each design with.
RUNS = {
    "mac": ["", "--period 300"],
    "sums": [""],
    "boundaries": ["--keep-levels 9"],
    "hierarchy": ["--keep-levels 9"],
    "macros": ["--keep-levels 9"],
    "ibex_core": ["--period 1300", "--keep-levels 1", "--period 1300 --keep-levels 1"],
}


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc", "ibex"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--update", action="store_true")
    parser.set_defaults(map="", dont_use="")
    options = parser.parse_args()
    options.liberty.append(str(TEST_RAM))
    old = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    new = {}
    print("| Design | Options | Delay | Before | Area | Before | Time, s |\n|---|---|---|---|---|---|---|")
    with tempfile.TemporaryDirectory() as name:
        ir, out = Path(name, "in.ir"), Path(name, "out.v")
        for design, settings in RUNS.items():
            is_ibex = design.startswith("ibex")
            arguments = ibex_import(options.ibex, design) if is_ibex else [f"{ROOT}/importer/tests/rtl/{design}.sv"]
            imported = run(options.importer, KEEP, *arguments)
            assert imported.returncode == 0, imported.stderr
            ir.write_text(imported.stdout)
            for setting in settings:
                start = time.monotonic()
                found = map_report(options, ir, out, *setting.split())
                key = f"{design} {setting}".strip()
                now = new[key] = {k: round(float(found[k][0]), 2) for k in ("delay", "area")}
                was = old.get(key, {})
                cells = [
                    f"{now[k]} | {'same' if was.get(k) == now[k] else was.get(k, 'none')}" for k in ("delay", "area")
                ]
                print(f"| {design} | `{setting}` | {' | '.join(cells)} | {time.monotonic() - start:.0f} |", flush=True)
    if options.update:
        RESULTS.write_text(json.dumps(new, indent=2) + "\n")
        return 0
    if new != old:
        print("\nThe results changed. If that's meant, run this again with `--update` and commit results.json.")
    return int(new != old)


if __name__ == "__main__":
    sys.exit(main())
