"""Check the RAM macros that the mapper picks for memories in RTL.

Makes up memories and RAM macros, maps each memory with one macro, and simulates the netlist next to the
RTL. The macro's description is also its simulation model. It gives X where a real macro would give
something undefined, so an X in the netlist where the RTL has a value is an error too.

    python3 tests/gate/check_rams.py IMPORTER SYNTH ABC LIBERTY... [--count N] [--seed N]
"""

import argparse
import random
import re
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_netlists import cell_models, run, used_models

STEPS = 6000


def lane_writes(enable: str, mask: str, address: str, data: str, lanes: int, size: int) -> str:
    """Statements that write the lanes of `mem` whose bit of the mask is set."""
    lanes_of = [(k, f"[{k * size + size - 1}:{k * size}]") for k in range(lanes)]
    return " ".join(f"if ({enable} && {mask}[{k}]) mem[{address}]{b} <= {data}{b};" for k, b in lanes_of)


@dataclass
class Macro:
    """`kind` is `1rw`, `1r1w` or `2rw`. `style` says what a read gives while its word is written.

    A `busy` macro loses the word that it reads while it writes any other. `has_enable` and `has_write` say if a
    port has an enable of its own and one for writes besides the mask.
    """

    kind: str
    style: str
    words: int
    width: int
    lanes: int
    low_enable: bool
    low_write: bool
    has_enable: bool
    has_write: bool
    falling: bool

    def rtl(self) -> str:
        high, size = self.width - 1, self.width // self.lanes
        address = f"[{(self.words - 1).bit_length() - 1}:0]"
        has_mask = self.lanes > 1
        has_write = self.has_write or not has_mask
        enable, invert = "!" if self.low_enable else "", "~" if self.low_write else ""
        ports, blocks = [], []

        def write(p: str, when: str) -> str:
            if has_mask:
                return f"m = {invert}m{p}; " + lane_writes(when, "m", f"a{p}", f"d{p}", self.lanes, size)
            return f"if ({when}) mem[a{p}] <= d{p};"

        def inputs(p: str) -> str:
            mask = f"input logic [{self.lanes - 1}:0] m{p}," if has_mask else ""
            return f"{mask} input logic {address} a{p}, input logic [{high}:0] d{p}"

        if self.kind == "1r1w":
            ports.append(
                f"input logic clk, we, re, input logic {address} ar, {inputs('w')}, output logic [{high}:0] qr"
            )
            when = f"{invert}we"
            lost = {"old": "1'b0", "any": f"{when} && aw == ar", "busy": when}[self.style]
            blocks.append(("clk", f"{write('w', when)} if ({enable}re) qr <= ({lost}) ? {self.width}'bx : mem[ar];"))
        else:
            for p in ["x", "y"][: int(self.kind[0])]:
                ports.append(f"input logic clk{p}, {inputs(p)}, output logic [{high}:0] q{p}")
                ports += [f"input logic ce{p}"] * self.has_enable + [f"input logic we{p}"] * has_write
                ce = f"{enable}ce{p}" if self.has_enable else "1'b1"
                we = f"{invert}we{p}" if has_write else "1'b1"
                # Without an enable for writes, any bit of the mask makes it a write.
                writes = we if has_write else f"|({invert}m{p})"
                read = {
                    "old": f"if ({ce}) q{p} <= mem[a{p}];",
                    "any": f"if ({ce}) q{p} <= {writes} ? {self.width}'bx : mem[a{p}];",
                    "keep": f"if ({ce} && !({writes})) q{p} <= mem[a{p}];",
                }[self.style]
                blocks.append((f"clk{p}", f"{write(p, f'{ce} && {we}')} {read}"))
        edge = "negedge" if self.falling else "posedge"
        mask = f"logic [{self.lanes - 1}:0] m;"
        always = "\n".join(f"always @({edge} {c}) begin : write_{c} {mask} {b} end" for c, b in blocks)
        array = f"logic [{high}:0] mem [{self.words}];"
        return f"module ram ({', '.join(ports)});\n{array}\n{always}\nendmodule\n"


@dataclass
class Memory:
    """`kind` is like a macro's, `1rw2` for one write and one read that never happen at once, or `two` memories."""

    kind: str
    style: str
    words: int
    first: int
    width: int
    lanes: int
    has_enable: bool
    wide_address: bool
    falling: bool

    def rtl(self) -> str:
        high, size = self.width - 1, self.width // self.lanes
        bits = (self.first + self.words - 1).bit_length() + int(self.wide_address)
        ports = [f"input logic [{bits - 1}:0] a, b, input logic [{high}:0] d, e"]
        ports.append(f"input logic clk, other, en, en2, input logic [{self.lanes - 1}:0] we, we2")
        ports.append(f"output logic [{high}:0] q, q2")

        def port(clock: str, enable: str, mask: str, address: str, data: str, out: str) -> str:
            enable = enable if self.has_enable else "1'b1"
            # A write that isn't for this bank is a read. With `overlap`, some that are for it read too.
            write = f"({enable} && e[0])" if self.style in ("bank", "overlap") else enable
            read = {
                "old": f"if ({enable}) {out} <= mem[{address}];",
                "new": f"if ({enable}) {out} <= |{mask} ? {data} : mem[{address}];",
                "swapped": f"if ({enable}) {out} <= !(|{mask}) ? mem[{address}] : {data};",
                "keep": f"if ({enable} && !(|{mask})) {out} <= mem[{address}];",
                "bank": f"if ({enable} && !(|{mask} && e[0])) {out} <= mem[{address}];",
                "overlap": f"if ({enable} && !(|{mask} && e[1])) {out} <= mem[{address}];",
                "any": f"if ({enable}) {out} <= |{mask} ? {self.width}'bx : mem[{address}];",
            }[self.style]
            return f"always @(posedge {clock}) begin {lane_writes(write, mask, address, data, self.lanes, size)} {read} end"

        body = []
        if self.kind == "1rw":
            body = [port("clk", "en", "we", "a", "d", "q"), "assign q2 = q;"]
        elif self.kind == "2rw":
            body = [port("clk", "en", "we", "a", "d", "q"), port("other", "en2", "we2", "b", "e", "q2")]
        elif self.kind == "1rw2":
            body = [
                f"always @(posedge clk) if (en) begin {lane_writes('1', 'we', 'a', 'd', self.lanes, size)} end",
                "always @(posedge clk) if (!en) q <= mem[b];",
                "assign q2 = q;",
            ]
        elif self.kind == "two":
            # Both memories feed one register.
            other = lane_writes("en2", "we2", "a", "e", self.lanes, size).replace("mem[", "more[")
            body = [
                f"always @(posedge clk) begin {lane_writes('en', 'we', 'a', 'd', self.lanes, size)} {other} end",
                "always @(posedge clk) q <= en ? mem[b] : more[b];",
                "assign q2 = q;",
            ]
        else:
            enable = "en2" if self.has_enable else "1'b1"
            bypass = {
                "old": "mem[b]",
                "new": "en && |we && a == b ? d : mem[b]",
                "swapped": "!(en && |we && a == b) ? mem[b] : d",
            }.get(self.style, f"en && |we && a == b ? {self.width}'bx : mem[b]")
            body = [
                f"always @(posedge clk) begin {lane_writes('en', 'we', 'a', 'd', self.lanes, size)} end",
                f"always @(posedge clk) if ({enable}) q <= {bypass};",
                "assign q2 = q;",
            ]
        array = f"logic [{high}:0] mem [{self.first}:{self.first + self.words - 1}];"
        if self.kind == "two":
            array += array.replace("mem [", "more [")
        text = "\n".join(body)
        if self.falling:
            text = text.replace("posedge", "negedge")
        return f"module design_ ({', '.join(ports)});\n{array}\n{text}\nendmodule\n"


def liberty(ports: list[tuple[str, str, int]], falling: bool) -> str:
    """A library with one cell called `ram`, with made-up timing."""
    clocks = [n for n, _, _ in ports if n.startswith("clk")]
    edge = "falling" if falling else "rising"
    types = {w for _, _, w in ports if w > 1}
    out = [
        'library (made_up) { delay_model : table_lookup; time_unit : "1ps"; capacitive_load_unit (1, ff);',
        "lu_table_template (d) { variable_1 : input_net_transition; variable_2 : total_output_net_capacitance;",
        'index_1 ("1, 100"); index_2 ("1, 100"); }',
        "lu_table_template (c) { variable_1 : related_pin_transition; variable_2 : constrained_pin_transition;",
        'index_1 ("1, 100"); index_2 ("1, 100"); }',
    ]
    out += [
        f"type (t{w}) {{ base_type : array; data_type : bit; bit_width : {w}; bit_from : {w - 1}; bit_to : 0; downto : true; }}"
        for w in types
    ]
    out.append("cell (ram) { area : 0.001; memory () { type : ram; }")
    table = 'values ("10, 20", "11, 21");'
    for name, direction, width in ports:
        clock = next((c for c in clocks if c[3:] == name[-1]), clocks[0])
        head = f"bus ({name}) {{ bus_type : t{width};" if width > 1 else f"pin ({name}) {{"
        if name in clocks:
            timing = "clock : true; capacitance : 1;"
        elif direction == "input":
            timing = (
                f'capacitance : 1; timing () {{ related_pin : "{clock}"; timing_type : setup_{edge};'
                f" rise_constraint (c) {{ {table} }} fall_constraint (c) {{ {table} }} }}"
            )
        else:
            timing = (
                f'timing () {{ related_pin : "{clock}"; timing_type : {edge}_edge;'
                f" cell_rise (d) {{ {table} }} cell_fall (d) {{ {table} }}"
                f" rise_transition (d) {{ {table} }} fall_transition (d) {{ {table} }} }}"
            )
        out.append(f"{head} direction : {direction}; {timing} }}")
    return "\n".join(out) + "\n} }\n"


def ports_of(ir: str) -> list[tuple[str, str, int]]:
    inputs = [(n, "input", int(w or 1)) for n, w in re.findall(r'= input "(\w+)" (?:u(\d+)|clock)', ir)]
    widths = dict(re.findall(r'(%\d+) = reg "\w+" u(\d+)', ir))
    return inputs + [(n, "output", int(widths[v])) for n, v in re.findall(r'^output "(\w+)" (%\d+)', ir, re.MULTILINE)]


def bench(memory: Memory) -> str:
    bits = (memory.first + memory.words - 1).bit_length() + int(memory.wide_address)
    high = memory.width - 1
    names = ["clk", "other", "en", "en2", "we", "we2", "a", "b", "d", "e"]
    ins = ", ".join(f".{n}({n})" for n in names)
    # Mostly a few addresses, so that reads find what was written.
    return f"""module bench;
reg clk = 0, other = 0, en = 0, en2 = 0; reg [{memory.lanes - 1}:0] we = 0, we2 = 0;
reg [{bits - 1}:0] a = 0, b = 0; reg [{high}:0] d = 0, e = 0;
wire [{high}:0] q, q2, p, p2;
integer n, k, seen = 0;
design_ rtl ({ins}, .q(q), .q2(q2));
gate net ({ins}, .q(p), .q2(p2));
initial begin
  for (n = 0; n < {STEPS}; n = n + 1) begin
    {{en, en2}} = $urandom; we = $urandom % 3 ? $urandom : 0; we2 = $urandom % 3 ? $urandom : 0;
    a = $urandom % 4 ? {memory.first} + $urandom % 3 * {max(1, memory.words // 3)} : $urandom;
    b = $urandom % 3 ? ($urandom % 2 ? a : {memory.first} + $urandom % 3 * {max(1, memory.words // 3)}) : $urandom;
    d = {{4{{$urandom}}}}; e = {{4{{$urandom}}}};
    #1 if ($urandom % 2) clk = 1; else other = 1;
    #1 for (k = 0; k < {memory.width}; k = k + 1) begin
      if (q[k] !== 1'bx) seen = seen + 1;
      if ((q[k] !== 1'bx && q[k] !== p[k]) || (q2[k] !== 1'bx && q2[k] !== p2[k])) begin
        $display("step %0d: RTL %h %h, netlist %h %h", n, q, q2, p, p2); $finish; end
    end
    #1 clk = 0; other = 0;
    #1;
  end
  if (seen < {STEPS}) $display("too few bits were compared: %0d", seen);
end
endmodule
"""


def check(options: argparse.Namespace, models: str, macro: Macro, memory: Memory) -> tuple[str, str]:
    """The mapper's verdict, and what's wrong."""
    with tempfile.TemporaryDirectory() as name:
        d = Path(name)
        (d / "ram.sv").write_text(macro.rtl())
        (d / "design.sv").write_text(memory.rtl())
        for part in ("ram", "design"):
            done = run(options.importer, str(d / f"{part}.sv"), "--max-array-bits", "0")
            if done.returncode:
                return "", done.stderr
            (d / f"{part}.ir").write_text(done.stdout)
        (d / "ram.lib").write_text(liberty(ports_of((d / "ram.ir").read_text()), macro.falling))
        mapped = run(
            options.synth, "map", "--abc", options.abc, "--recipe", "&nf", "--rams", str(d / "ram.ir"),
            str(d / "design.ir"), str(d / "out.v"), *options.liberty, str(d / "ram.lib"),
        )  # fmt: skip
        if mapped.returncode:
            if "written on two clocks" in mapped.stderr:
                return "two clocks", ""
            return "", mapped.stderr
        verdict = re.search(r"^memory \S+ (.*)", mapped.stdout, re.MULTILINE)[1]
        netlist = (d / "out.v").read_text()
        cells = used_models(models, netlist, {"ram"})
        (d / "net.v").write_text(cells + netlist.replace("module \\design_ (", "module gate ("))
        (d / "bench.sv").write_text(bench(memory))
        files = [str(d / f) for f in ("bench.sv", "net.v", "ram.sv", "design.sv")]
        built = run("iverilog", "-g2012", "-s", "bench", "-o", str(d / "sim"), *files)
        if built.returncode:
            return verdict, built.stderr
        return verdict, run("vvp", "-n", str(d / "sim")).stdout


def pick(r: random.Random) -> tuple[Macro, Memory]:
    kind = r.choice(["1rw", "1r1w", "2rw"])
    lanes = r.choice([1, 1, 2, 4])
    macro = Macro(
        kind,
        r.choice(["old", "any", "busy"] if kind == "1r1w" else ["old", "any", "keep", "keep"]),
        r.choice([4, 6, 8, 16]),
        lanes * r.choice([2, 4]),
        lanes,
        r.random() < 0.3,
        r.random() < 0.4,
        r.random() < 0.7,
        r.random() < 0.5,
        r.random() < 0.15,
    )
    lanes = r.choice([1, 1, 2, 3])
    kind = r.choice(["1rw", "1rw", "1r1w", "1r1w", "2rw", "1rw2", "two"])
    # The others only make a difference if one port reads and writes.
    banks = ["bank", "overlap"] if kind in ("1rw", "2rw") else []
    memory = Memory(
        kind,
        r.choice(["old", "new", "swapped", "keep", "any", *banks]),
        r.choice([3, 4, 7, 8, 13, 16]),
        r.choice([0, 0, 0, 1, 5]),
        lanes * r.choice([2, 3, 4, 8]),
        lanes,
        r.random() < 0.7,
        r.random() < 0.3,
        # Another edge than the macro's is always refused.
        macro.falling != (r.random() < 0.05),
    )
    return macro, memory


def main() -> int:
    parser = argparse.ArgumentParser()
    for name in ("importer", "synth", "abc"):
        parser.add_argument(name)
    parser.add_argument("liberty", nargs="+")
    parser.add_argument("--count", type=int, default=150)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args()
    r = random.Random(options.seed)
    cases = [pick(r) for _ in range(options.count)]
    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(6) as pool:
        models = cell_models(options.liberty, Path(directory))
        results = list(pool.map(lambda c: check(options, models, *c), cases))
    verdicts: Counter[str] = Counter()
    failed = 0
    for (macro, memory), (verdict, problem) in zip(cases, results, strict=True):
        # Which kinds were matched shows what the run covered.
        is_ram = verdict.startswith("ram ")
        verdicts[f"ram: {memory.kind} {memory.style} on {macro.kind} {macro.style}" if is_ram else verdict] += 1
        if problem:
            failed += 1
            print(f"{macro}\n{memory}\n{verdict}\n{problem[-1500:]}\n")
    for verdict, count in verdicts.most_common():
        print(f"{count:4} {verdict}")
    print(f"{len(cases) - failed} of {len(cases)} ok")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
