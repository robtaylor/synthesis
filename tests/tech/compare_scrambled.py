"""Check that names and units don't matter, by scrambling a library.

Usage: uv run tests/tech/compare_scrambled.py SYNTH LIBERTY...

Every cell, pin, template and library gets a meaningless name, and times, loads and leakage are written
in other units. The roles, areas and delays must then be the same to the last digit.
Numbers move as decimal text, so the scrambled library holds exactly the same values.
"""

import argparse
import random
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import liberty_text
from liberty_text import CHECK, DELAY, NUMBER, Group, Units

IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
# Attributes and groups whose text refers to pins or stored values.
WITH_PINS = {
    "function",
    "state_function",
    "three_state",
    "when",
    "related_pin",
    "next_state",
    "clocked_on",
    "enable",
    "data_in",
    "clear",
    "preset",
    "members",
    "power_down_function",
    "related_power_pin",
    "related_ground_pin",
    "related_pg_pin",
    "internal_node",
    "table",
}
PIN_GROUPS = {"pin", "bundle", "bus", "pg_pin", "ff", "latch", "ff_bank", "latch_bank", "statetable"}
CAPACITANCES = {"capacitance", "rise_capacitance", "fall_capacitance", "max_capacitance"}
OTHER_UNIT = {"1ps": "1ns", "1ns": "1ps", "1ff": "1pf", "1pf": "1ff", "1pw": "1nw", "1nw": "1pw", "1uw": "1nw"}


def swap(unit: str) -> tuple[str, int]:
    """Another unit, and how many places a number moves to be written in it."""
    new = OTHER_UNIT[unit.strip().lower()]
    return new, liberty_text.exponent(unit) - liberty_text.exponent(new)


def shift(text: str, places: int) -> str:
    return NUMBER.sub(lambda m: str(Decimal(m[0]).scaleb(places)), text)


class Scrambler:
    def __init__(self, libraries: list[Group]) -> None:
        cells = [c.label for library in libraries for c in library.all("cell")]
        pins = sorted(
            {
                name
                for library in libraries
                for cell in library.all("cell")
                for name in [*liberty_text.pins(cell), *(g.label for g in cell.all("bus", "bundle", "pg_pin"))]
            }
        )
        templates = sorted({t for library in libraries for t in liberty_text.templates(library)})
        numbers = iter(random.sample(range(10_000), len(cells) + len(pins) + len(templates)))
        self.cells = {c: f"q{next(numbers)}" for c in cells}
        self.pins = {p: f"z{next(numbers)}" for p in pins}
        self.templates = {t: f"t{next(numbers)}" for t in templates}

    def pins_in(self, text: str) -> str:
        return IDENTIFIER.sub(lambda m: self.pins.get(m[0], m[0]), text)

    def scramble(self, library: Group) -> None:
        """Renames everything in one library and changes its units."""
        amount, load_unit = library.text("capacitive_load_unit").replace('"', "").split(",")
        assert Decimal(amount) == 1, "only units of 1 can be changed"
        time, time_places = swap(library.text("time_unit"))
        load, load_places = swap(f"1{load_unit.strip()}")
        power, power_places = swap(library.text("leakage_power_unit"))
        self.places = Units(time_places, load_places, power_places)
        self.axes = {name: t for name, t in liberty_text.templates(library).items()}
        new = {"time_unit": time, "capacitive_load_unit": f"1,{load[1:]}", "leakage_power_unit": power}
        for a in library.attributes:
            a[1] = new.get(a[0], a[1])
        library.args = "scrambled"
        for g in library.groups:
            if g.name == "cell":
                g.args = self.cells[g.label]
                self.body(g)
            elif g.name == "lu_table_template":
                self.table(g)

    def body(self, group: Group) -> None:
        for a in group.attributes:
            if a[0] in WITH_PINS:
                a[1] = self.pins_in(a[1])
            elif a[0] in CAPACITANCES:
                a[1] = shift(a[1], self.places.load)
            elif a[0] == "cell_leakage_power" or (group.name == "leakage_power" and a[0] == "value"):
                a[1] = shift(a[1], self.places.power)
        for g in group.groups:
            if g.name in PIN_GROUPS:
                g.args = self.pins_in(g.args)
            if g.name in (*DELAY, *CHECK):
                self.table(g)
            else:
                self.body(g)

    def table(self, table: Group) -> None:
        template = self.axes.get(table.label)
        for a in table.attributes:
            if a[0] == "values":
                a[1] = shift(a[1], self.places.time)
            elif a[0].startswith("index_") and template:
                is_load = "capacitance" in template.text(a[0].replace("index", "variable"))
                a[1] = shift(a[1], self.places.load if is_load else self.places.time)
        table.args = self.templates.get(table.label, table.args)

    def listing(self, text: str) -> str:
        """What `synth cells` must print for the scrambled library, given what it prints for the original."""
        out = []
        for line in text.splitlines(keepends=True):
            name, rest = line.split(" ", 1)
            out.append(f"{self.cells.get(name, name)} {self.pins_in(rest)}")
        return "".join(out)


def compare(what: str, expected: str, found: str) -> bool:
    pairs = list(zip(expected.splitlines(), found.splitlines()))
    wrong = [(a, b) for a, b in pairs if a != b]
    for a, b in wrong[:3]:
        print(f"{what} differ:\n  expected {a}\n  found    {b}")
    print(f"{what}: {len(pairs)} lines, {len(wrong)} differ")
    return not wrong and len(expected.splitlines()) == len(found.splitlines()) > 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("synth", type=Path)
    parser.add_argument("libraries", type=Path, nargs="+")
    options = parser.parse_args()
    random.seed(1)
    libraries = [liberty_text.read(p) for p in options.libraries]
    scrambler = Scrambler(libraries)
    queries, renamed = [], []
    for library in libraries:
        for cell in library.all("cell"):
            for end, pin in liberty_text.pins(cell).items():
                for start in pin.related:
                    point = f"{random.uniform(0, 400):.3f} {random.uniform(0, 60):.3f}\n"
                    queries.append(f"{cell.label} {start} {end} {point}")
                    names = (scrambler.cells[cell.label], scrambler.pins[start], scrambler.pins[end])
                    renamed.append(f"{' '.join(names)} {point}")
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        copies = []
        for n, library in enumerate(libraries):
            scrambler.scramble(library)
            copies.append(work / f"{n}.liberty")
            copies[-1].write_text(library.write())
        (work / "queries").write_text("".join(queries))
        (work / "renamed").write_text("".join(renamed))
        same_cells = compare(
            "cells",
            scrambler.listing(liberty_text.run(options.synth, "cells", *options.libraries)),
            liberty_text.run(options.synth, "cells", *copies),
        )
        same_delays = compare(
            "delays",
            liberty_text.run(options.synth, "delays", work / "queries", *options.libraries),
            liberty_text.run(options.synth, "delays", work / "renamed", *copies),
        )
    return 0 if same_cells and same_delays else 1


if __name__ == "__main__":
    sys.exit(main())
