"""A small Liberty reader and writer for the tests, kept apart from the reader under test."""

from __future__ import annotations

import gzip
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

STATEMENT = re.compile(
    r"""\s*(?:
        (?P<end>\}) | ; |
        (?P<name>[\w.\[\]-]+)\s*(?:
            :[ \t]*(?P<value>"[^"]*"|[^;\n}]*) |
            \((?P<args>(?:"[^"]*"|[^")])*)\)\s*(?P<open>\{)?
        )
    )""",
    re.VERBOSE,
)
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
# Bulky groups that the reader under test ignores.
DROPPED = {"internal_power", "receiver_capacitance", "output_current_rise", "output_current_fall"}
DELAY = ("cell_rise", "cell_fall", "rise_transition", "fall_transition")
CHECK = ("rise_constraint", "fall_constraint")


@dataclass
class Group:
    name: str
    args: str
    # Attributes in order, as [name, text, is in parentheses].
    attributes: list[list] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)

    def text(self, name: str) -> str:
        return next((a[1].strip().strip('"') for a in self.attributes if a[0] == name), "")

    def all(self, *names: str) -> Iterator[Group]:
        return (g for g in self.groups if g.name in names)

    @property
    def label(self) -> str:
        return self.args.strip(' "')

    def write(self) -> str:
        parts = [f"{self.name} ({self.args}) {{\n"]
        parts += [f"{n} ({v});\n" if listed else f"{n} : {v};\n" for n, v, listed in self.attributes]
        parts += [g.write() for g in self.groups]
        return "".join([*parts, "}\n"])


def read(path: Path) -> Group:
    data = path.read_bytes()
    text = (gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).decode()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"\\[ \t\r]*\n", " ", text)
    stack = [Group("file", "")]
    at = 0
    while match := STATEMENT.match(text, at):
        at = match.end()
        if match["end"]:
            done = stack.pop()
            if done.name not in DROPPED:
                stack[-1].groups.append(done)
        elif match["open"]:
            stack.append(Group(match["name"], match["args"]))
        elif match["name"]:
            listed = match["args"] is not None
            stack[-1].attributes.append([match["name"], match["args"] if listed else match["value"], listed])
    assert not text[at:].strip() and len(stack) == 1, f"can't read {path} at {text[at : at + 40]!r}"
    return stack[0].groups[0]


def exponent(unit: str) -> int:
    """The power of ten of a unit such as 1ns or 10ps, counted from 1e-15."""
    amount, prefix = re.fullmatch(r"([\d.]*)\s*([fpnum]?)\w+", unit.strip().lower()).groups()
    power = Decimal(amount or 1).log10()
    assert power == int(power), f"{unit} isn't a power of ten"
    return int(power) + {"f": 0, "p": 3, "n": 6, "u": 9, "m": 12, "": 15}[prefix]


@dataclass
class Units:
    """Exponents of the library's units, counted from 1 ps, 1 fF and 1 pW."""

    time: int
    load: int
    power: int

    @staticmethod
    def of(library: Group) -> Units:
        amount, unit = library.text("capacitive_load_unit").replace('"', "").split(",")
        load = exponent(f"{Decimal(amount).normalize():f}{unit.strip()}")
        return Units(exponent(library.text("time_unit")) - 3, load, exponent(library.text("leakage_power_unit")) - 3)


@dataclass
class Pin:
    direction: str
    is_three_state: bool
    # For each related pin, the timing groups that lead from it.
    related: dict[str, list[Group]]


def pins(cell: Group, shared: Group | None = None) -> dict[str, Pin]:
    """The pins of a cell. Those in a bus or bundle take what they don't say from it."""
    out: dict[str, Pin] = {}
    for g in cell.all("pin", "bus", "bundle"):
        if g.name != "pin":
            out |= pins(g, g)
            continue
        related: dict[str, list[Group]] = {}
        for timing in [*g.all("timing"), *(shared.all("timing") if shared else [])]:
            for name in timing.text("related_pin").split():
                related.setdefault(name, []).append(timing)
        direction = g.text("direction") or (shared.text("direction") if shared else "")
        for name in g.args.replace('"', "").split(","):
            out[name.strip()] = Pin(direction, bool(g.text("three_state")), related)
    return out


def axes(table: Group, templates: dict[str, Group]) -> dict[str, list[float]]:
    """The points of each axis of a table, by what the axis means. Empty for a single value."""
    template = templates.get(table.label)
    out: dict[str, list[float]] = {}
    for k in "12":
        if template and (meaning := template.text(f"variable_{k}")):
            points = table.text(f"index_{k}") or template.text(f"index_{k}")
            out[meaning] = [float(x) for x in NUMBER.findall(points)]
    return out


def templates(library: Group) -> dict[str, Group]:
    return {t.label: t for t in library.all("lu_table_template")}


def run(*command: object) -> str:
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, check=False)
    if done.returncode:
        sys.exit(done.stderr)
    return done.stdout
