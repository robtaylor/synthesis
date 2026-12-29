"""Import the LogikBench circuits, and simulate each one next to its RTL with Verilator.

    python3 importer/tests/check_logikbench.py build/synth-import LOGIKBENCH LAMBDALIB WORK [names] [--import-only]

LOGIKBENCH and LAMBDALIB are clones of zeroasiccorp/logikbench and siliconcompiler/lambdalib. WORK keeps
the IR and the simulators. A name is a group and a circuit, such as `memory/cache`.

Undefined values are 0 on both sides, so every output and up to 1000 registers are compared at every step.
The result says how many of those bits ever changed, because random inputs leave some designs mostly idle.
"""

import argparse
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from check import TIMED_OUT, run
from ir_to_verilog import convert

STEPS = 20000
# Verilator takes over ten minutes to build a testbench that watches tens of thousands of registers.
MOST_REGISTERS = 1000
# Verilator wraps a write past the end of an array of 2^n words. The standard says that it does nothing,
# which is what the IR does. Both circuits match once such accesses are guarded in the RTL.
WRITES_PAST_THE_END = ("koios/lstm", "koios/spmv")


def sources(circuit: Path, lambdalib: Path) -> tuple[list[str], list[str]]:
    """The Verilog files, and options to find includes and library cells."""
    rtl = circuit / "rtl"
    files = sorted(str(p) for p in rtl.rglob("*") if p.suffix in (".v", ".sv"))
    includes = sorted({str(p.parent) for p in rtl.rglob("*") if p.suffix in (".v", ".sv", ".vh", ".svh", ".h")})
    libraries = sorted({str(p.parent) for p in lambdalib.glob("lambdalib/*/la_*/rtl/*.v")})
    assert libraries, "no lambdalib cells found"
    return files, [f"-I{i}" for i in includes] + [a for lib in libraries for a in ("-y", lib)]


def top_module(circuit: Path) -> str:
    """The top module according to the circuit's Python file, which is only read and never run."""
    script = circuit / f"{circuit.name}.py"
    text = script.read_text() if script.exists() else ""
    for pattern in (r"set_topmodule\(\s*['\"](\w+)", r"name = ['\"](\w+)"):
        if found := re.search(pattern, text):
            return found[1]
    return circuit.name


def testbench(top: str, ir: str, gate: str) -> str:
    """Drives both designs with the same inputs. Each control bit keeps its own rate for a while, so bursts finish."""
    kinds = dict(re.findall(r'= input "(\w+)" (clock|reset \w+)', ir))
    clocks = [name for name, kind in kinds.items() if kind == "clock"]
    declare, drive, compare, count = ["reg bad = 0;", "integer total = 0, moved = 0;"], [], [], []

    def watch(label: str, width: int, rtl: str, ours: str) -> None:
        seen = f"seen_{len(compare)}"
        declare.append(f"reg [{width - 1}:0] {seen} = 0, {seen}_first;")
        compare.append(
            f'if ({rtl} !== {ours}) begin bad = 1; $display("DIFF {label}: RTL %h, IR %h at step %0d", '
            f"{rtl}, {ours}, step); end if (step == 0) {seen}_first = {rtl}; else {seen} = {seen} | ({rtl} ^ {seen}_first);"
        )
        count.append(f"total = total + {width}; moved = moved + $countones({seen});")

    connections = []
    for direction, high, name in re.findall(r"(input|output)(?: reg)? \[(\d+):0\] \\(\w+) ", gate.partition("\n")[0]):
        width, kind = int(high) + 1, kinds.get(name, "")
        connections.append((name, "_ir" if direction == "output" else ""))
        if direction == "output":
            declare.append(f"wire [{high}:0] {name}, {name}_ir;")
            watch(name, width, name, f"{name}_ir")
            continue
        declare.append(f"reg [{high}:0] {name} = 0;")
        if kind == "clock":
            continue
        if kind or re.search("rst|reset", name):
            low = kind.endswith("low") or (not kind and bool(re.search(r"(^n|n(_i)?$)", name)))
            drive.append(f"{name} = (step < 4 || $urandom % 5000 == 0) ^ {int(low)};")
        elif width == 1:
            declare.append(f"integer {name}_rate;")
            drive.append(
                f"if (step % 2000 == 0) case ($urandom % 4) 0: {name}_rate = 1; 1: {name}_rate = 999; "
                f"default: {name}_rate = 500; endcase {name} = $urandom % 1000 < {name}_rate;"
            )
        else:
            noise = ", ".join(["$urandom"] * (width // 32 + 1))
            drive.append(
                f"case ($urandom % 4) 0: {name} = {{{noise}}}; 1: {name} = $urandom % 8; "
                f"2: {name} = {name} + 1; default: ; endcase"
            )
    # Verilog can't refer to some registers by the name they have in the IR, such as those of an array.
    # Loop variables often live in blocks that Verilator removes.
    registers = re.findall(r'= reg "((?:\w+\.)*\w+)" [us](\d+)', ir)
    registers = [(name, width) for name, width in registers if not re.search(r"(^|\.)[ijk]$", name)]
    for name, width in registers[:: len(registers) // MOST_REGISTERS + 1]:
        watch(f"register {name}", int(width), f"rtl.{name}", f"ir.\\{name} ")
    tick = ""
    if clocks:
        flips = " ".join(f"{k}: {c} = ~{c};" for k, c in enumerate(clocks))
        tick = f"repeat ({2 * len(clocks)}) begin case ($urandom % {len(clocks)}) {flips} endcase #1; end"
    lines = "\n".join
    return f"""module bench;
integer step;
{lines(declare)}
{top} rtl({", ".join(f".{n}({n})" for n, _ in connections)});
gate ir({", ".join(f".{n}({n}{suffix})" for n, suffix in connections)});
initial begin
  #1;
  for (step = 0; step < {STEPS} && !bad; step = step + 1) begin
{lines(drive)}
    #1; {tick}
{lines(compare)}
  end
{lines(count)}
  if (!bad) $display("SAME %0d of %0d bits changed", moved, total);
  $finish;
end
endmodule
"""


def simulate(circuit: Path, lambdalib: Path, top: str, ir: str, work: Path) -> str:
    gate = convert(ir, "gate")
    (work / "gate.v").write_text(gate)
    (work / "bench.sv").write_text(testbench(top, ir, gate))
    files, options = sources(circuit, lambdalib)
    built = run(
        "verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-Wno-MULTIDRIVEN",
        "-Wno-BLKANDNBLK", "--bbox-unsup", "--x-assign", "0", "--x-initial", "0", "-O1", "-CFLAGS", "-O1", "-j", "2",
        "--timescale", "1ns/1ns", "--top-module", "bench", "--Mdir", str(work / "obj"), *options,
        str(work / "bench.sv"), str(work / "gate.v"), *files, seconds=600,
    )  # fmt: skip
    if built.returncode:
        return "FAIL  Verilator: " + " ".join(e for e in built.stderr.splitlines() if "rror" in e)[:400]
    done = run(str(work / "obj/Vbench"))
    if done.returncode == TIMED_OUT:
        return "FAIL  the simulation took too long"
    found = [line for line in done.stdout.splitlines() if line.startswith(("DIFF", "SAME"))]
    if not found:
        return "FAIL  no result: " + (done.stdout + done.stderr)[-300:]
    return found[0].replace("SAME", "ok   ") if found[0].startswith("SAME") else "FAIL  " + found[0][:300]


def check(options: argparse.Namespace, circuit: Path) -> str:
    name = f"{circuit.parent.name}/{circuit.name}"
    work = options.work / name.replace("/", "-")
    work.mkdir(parents=True, exist_ok=True)
    files, include = sources(circuit, options.lambdalib)
    if not files:
        return "none  no RTL"
    top = top_module(circuit)
    done = run(options.importer, "--top", top, "--libext", ".v", *include, *files)
    if done.returncode:
        errors = [re.sub(r"^\S*/", "", e) for e in done.stderr.splitlines() if "error" in e]
        return "none  " + (errors or [done.stderr[-200:]])[0][:200]
    (work / "out.ir").write_text(done.stdout)
    if options.import_only:
        return "ok"
    result = simulate(circuit, options.lambdalib, top, done.stdout, work)
    if result.startswith("FAIL  DIFF") and name in WRITES_PAST_THE_END:
        return "part  differs, as expected, because Verilator wraps writes past the end of an array"
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("importer")
    for name in ("logikbench", "lambdalib", "work"):
        parser.add_argument(name, type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--import-only", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_intermixed_args()
    root = options.logikbench / "logikbench/benchmarks"
    circuits = [root / n for n in options.names] or sorted(p.parent for p in root.glob("*/*/rtl"))
    assert circuits and all((c / "rtl").is_dir() for c in circuits), "no such circuit"

    def timed(circuit: Path) -> tuple[float, str]:
        start = time.monotonic()
        result = check(options, circuit)
        return time.monotonic() - start, result

    counts: dict[str, int] = {}
    with ThreadPoolExecutor(options.jobs) as pool:
        for circuit, (seconds, result) in zip(circuits, pool.map(timed, circuits), strict=True):
            status, _, detail = result.partition("  ")
            counts[status] = counts.get(status, 0) + 1
            print(f"{status:4}  {circuit.parent.name}/{circuit.name}  {seconds:.0f}s  {detail.strip()}", flush=True)
    print(", ".join(f"{count} {status}" for status, count in sorted(counts.items())))
    return int("FAIL" in counts)


if __name__ == "__main__":
    sys.exit(main())
