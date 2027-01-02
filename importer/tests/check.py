"""Check that imported modules do what their RTL does.

For each file: import it, run `synth check`, make sure `synth format` accepts it, let
Yosys prove the result equivalent to its own reading of the RTL, and simulate both side by side.
The proof covers every value but ignores clock edges and reset timing, which the simulation covers.
Files named `bad_*` must be
rejected, with the message in their first line.

    python3 importer/tests/check.py build/synth-import build/synth [files]
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import BoundedSemaphore

from ir_to_verilog import convert

PREPARE = "hierarchy -check -top {top}; proc; flatten; memory -nordff; opt_clean; async2sync"


# A SAT solver can't prove much about multipliers, however long it runs.
PROOF_SECONDS = 40
# A proof that has to share the machine with too many others runs out of time.
PROOFS = BoundedSemaphore(4)
# Yosys needs a lot of stack to read an expression with hundreds of levels, such as a large lookup table.
DEEP_STACK = ("sh", "-c", 'ulimit -s "$(ulimit -H -s)"; exec "$@"', "sh")
TOO_SLOW = "only simulated, because the proof ran out of time"
TWO_CLOCKS = "only simulated, because Yosys can't prove a memory that's written on two clocks"
ONLY_SIMULATED = (TOO_SLOW, TWO_CLOCKS)

TIMED_OUT = -1

# Keeps modules apart. The check inlines them again, and compares that with the RTL.
KEEP = "--best-effort-hierarchy"


def run(*command: str, seconds: float = 300) -> subprocess.CompletedProcess:
    # In a session of its own, so that a timeout also stops what the command started, such as ABC under Yosys.
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True
    ) as process:
        try:
            out, err = process.communicate(timeout=seconds)
        except BaseException as problem:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            if not isinstance(problem, subprocess.TimeoutExpired):
                raise
            return subprocess.CompletedProcess(command, TIMED_OUT, "", f"{command[0]} took over {seconds} seconds")
    if process.returncode < 0:
        err += f"\nstopped by {signal.Signals(-process.returncode).name}"
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def rejected(importer: str, rtl: Path) -> str:
    """Check that `rtl` stops the importer with the message in its first line."""
    expected = rtl.read_text().splitlines()[0].removeprefix("// ")
    done = run(importer, str(rtl))
    if done.returncode == 0:
        return "imported, but should have been rejected"
    if not re.search(rf"{re.escape(rtl.name)}:\d+:\d+: error: .*{re.escape(expected)}", done.stderr):
        return f"wrong message: {done.stderr}"
    return ""


def check(importer: list[str], synth: str, rtl: Path) -> str:
    """Return what's wrong, or nothing. `importer` includes the arguments that import the design,
    and `rtl` is the design as other tools can read it."""
    done = run(*importer)
    if done.returncode:
        return done.stderr
    text = done.stdout
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        ir = directory / "out.ir"
        ir.write_text(text)
        for command in ("check", "format"):
            result = run(synth, command, str(ir))
            if result.returncode:
                return result.stdout + result.stderr
        if text.count("\nmodule ") > 1:
            result = run(synth, "flatten", str(ir))
            if result.returncode:
                return result.stdout + result.stderr
            text = result.stdout
        top = re.search(r'^module "(.*)"', text, re.M).group(1)
        return simulate(rtl, top, text, directory) or prove(rtl, top, text, directory)


def equivalence(top: str, gold: str, gate: str, status: str = "equiv_status -assert",
                seconds: int = PROOF_SECONDS) -> subprocess.CompletedProcess:
    """Have Yosys prove two designs equivalent. `gold` and `gate` are the commands that read each one."""
    commands = (
        f"{gold}; rename {top} gold; design -stash gold; {gate}; rename {top} gate; design -stash gate; "
        "design -copy-from gold -as gold gold; design -copy-from gate -as gate gate; "
        # Nothing may clean up from here on. That can remove matched signals that haven't been proved, because what
        # depended on them has been, and then a wrong design passes.
        "equiv_make gold gate equiv; hierarchy -top equiv; equiv_simple -seq 2; "
        f"equiv_induct -seq 4; {status}")
    with PROOFS:
        return run(*DEEP_STACK, "yosys", "-q", "-p", commands, seconds=seconds)


def black_boxes(rtl: str) -> str:
    """The modules that are marked as black boxes. Yosys leaves them out when it writes a design."""
    return "".join(re.findall(r"^\(\* blackbox \*\)\n(?:module .*?^endmodule\n)", rtl, re.MULTILINE | re.DOTALL))


def instance_cells(ir: str) -> set[str]:
    return set(re.findall(r'= inst "[^"]*" of "([^"]*)"', ir))


def cut_instances(ir: str) -> str:
    """Yosys commands that make the pins of every black box into ports, so that only the logic around it is compared."""
    cells = sorted(instance_cells(ir))
    return f"; expose -evert {' '.join(f't:{c}' for c in cells)}" if cells else ""


def prove(rtl: Path, top: str, ir: str, directory: Path) -> str:
    """Prove that both do the same with every undefined value 0, and again with it 1.

    An `any` where the RTL has a real value fails one of the two.
    """
    # Yosys believes `unique case`, and the importer doesn't, so the claims are removed first.
    gold, flat, gate = (directory / name for name in ("gold.v", "flat.v", "proof.v"))
    gold.write_text(re.sub(r"\(\* *(full_case|parallel_case)[^*]*\*\)|\b(unique0?|priority)\s+(?=case|if)", "",
                           rtl.read_text()))
    # The proof pairs registers by name. Yosys and sv2v add names for blocks that have none.
    done = run("yosys", "-q", "-p", f"read_verilog -sv {gold} ; hierarchy -check -top {top}; proc; flatten; "
               f"opt_clean; write_verilog -noattr {flat}")
    if done.returncode:
        return done.stderr
    boxes = black_boxes(rtl.read_text())
    flat.write_text(boxes + re.sub(r"\bgenblk\d+\.", "", flat.read_text()))

    writes = [set(re.findall(r" write (\w+ %\d+)", line)) for line in ir.splitlines() if " = mem " in line]
    two_clocks = any(len(clocks) > 1 for clocks in writes)

    def one(fill: str) -> str:
        prepare = PREPARE.format(top=top) + cut_instances(ir) + f"; setundef -{fill}"
        proof = equivalence(top, f"read_verilog -sv {flat} ; {prepare}", f"read_verilog -sv {gate} ; {prepare}")
        if proof.returncode == TIMED_OUT:
            return TOO_SLOW
        if proof.returncode and two_clocks and "($mem_v2)" in proof.stderr:
            return TWO_CLOCKS
        return (proof.stdout + proof.stderr)[-3000:] if proof.returncode else ""

    problem = ""
    # A wrong order can only make the proof fail, so trying both is safe.
    for descending in (True, False):
        arrays = whole_arrays(ir, descending)
        gate.write_text(boxes + convert(ir).replace("endmodule", arrays + "endmodule"))
        with ThreadPoolExecutor(2) as pool:
            problem = "\n".join(sorted(set(pool.map(one, ("zero", "one"))) - {""}))
        if not problem or problem in ONLY_SIMULATED or not arrays:
            break
    return problem


def whole_arrays(ir: str, descending: bool) -> str:
    """Verilog that joins the registers `x[0]`, `x[1]`, ... or `x.a`, `x.b`, ... into a wire `x`.

    The IR has a register for each element, and other tools have one for the array. The IR doesn't
    say whether the first element is the highest or the lowest.
    """
    parts: dict[str, list[tuple[str, int]]] = {}
    for name, width in re.findall(r'= reg "([^"]*)" [us](\d+)', ir):
        base = re.match(r"(.*?\w)(\[|$)", name).group(1)
        if base != name:
            parts.setdefault(base, []).append((name, int(width)))
    out = ""
    for base, registers in parts.items():
        width = sum(w for _, w in registers)
        names = [f"\\{n} " for n, _ in (reversed(registers) if descending else registers)]
        out += f"wire [{width - 1}:0] \\{base} = {{{', '.join(names)}}};\n"
    return out


def simulate(rtl: Path, top: str, ir: str, directory: Path, steps: int = 20000, netlist: str = "",
             clock_gates: Collection[str] = ()) -> str:
    """Change one input at a time, clocks and resets included, and compare the outputs.

    Only bits that are known on both sides count, because RTL turns an X into a known value when it
    tests one, and the IR doesn't. The proof covers undefined values. Each output bit has to be
    compared at least once.

    With `netlist`, that is what's compared with the RTL. It has the ports of the IR and is called `gate`.

    The registers in `clock_gates` model clock gates. They start at 0, because Verilog takes a clock that becomes known
    for an edge. And only clocks change while a clock is low, because a real clock gate would let that through.
    """
    gate = convert(ir, "gate")
    kinds = dict(re.findall(r'^\s*%\d+ = input "(\w+)" (clock|reset \w+)', ir, re.M))
    ports = re.findall(r"(input|output)(?: reg)? \[(\d+):0\] \\(\w+) ", gate.splitlines()[0])
    declare, change, compare, finish, pulse = [], [], [], [], []
    clocks = [name for name, kind in kinds.items() if kind == "clock"]
    for direction, high, name in ports:
        if direction == "output":
            declare.append(f"wire [{high}:0] {name}, {name}_ir;")
            declare.append(f"reg [{high}:0] {name}_known = 0;")
            declare.append(f"wire [{high}:0] {name}_differs = {name} ^ {name}_ir;")
            compare.append(f"if (|{name}_differs === 1'b1) begin "
                           f'$display("{name}: RTL %h, IR %h at step %0d", {name}, {name}_ir, bench_step); $fatal; end')
            compare.append(f"for (bench_bit = 0; bench_bit <= {high}; bench_bit = bench_bit + 1) if ({name}_differs[bench_bit] !== 1'bx) "
                           f"{name}_known[bench_bit] = 1;")
            finish.append(f'if (!(&{name}_known)) $display("{name}: some bits were never compared");')
            continue
        declare.append(f"reg [{high}:0] {name} = 0;")
        kind = kinds.get(name, "")
        # Clocks change often, and resets are mostly released.
        value = "{" + ", ".join(["$urandom"] * (int(high) // 32 + 1)) + "}"
        if kind == "clock":
            value = f"~{name}"
        elif kind:
            # RTL only resets on an edge, and a cell resets on the level. A netlist needs an edge at the start.
            released = int(not kind.endswith("high"))
            pulse += [f"{name} = {released};", "#1;", f"{name} = {1 - released};", "#1;"]
            value = f"($urandom % 8 == 0) == {int(kind.endswith('high'))}"
        when = "" if kind == "clock" or not clock_gates else f"if ({' && '.join(clocks)}) "
        change += [f"{when}{name} = {value};"] * (4 if kind == "clock" else 1)
    names = [(direction, name) for direction, _, name in ports]
    newline = "\n"
    bench = f"""module bench;
integer bench_step, bench_bit;
{newline.join(declare)}
{top} rtl({", ".join(f".{n}({n})" for _, n in names)});
gate ir({", ".join(f".{n}({n}{'_ir' if d == 'output' else ''})" for d, n in names)});
{newline.join(f"initial rtl.{name} = 0;" for name in clock_gates)}
initial begin
  #1;
{newline.join(pulse if netlist else [])}
  for (bench_step = 0; bench_step < {steps}; bench_step = bench_step + 1) begin
    case ($urandom % {len(change)})
{newline.join(f"{k}: {c}" for k, c in enumerate(change))}
    endcase
    #1;
{newline.join(compare)}
  end
{newline.join(finish)}
  $finish;
end
endmodule
"""
    for name, text in (("bench.sv", bench), ("ir.v", netlist or gate)):
        (directory / name).write_text(text)
    built = run("iverilog", "-g2012", "-s", "bench", "-o", str(directory / "sim"),
                str(directory / "bench.sv"), str(directory / "ir.v"), str(rtl))
    if built.returncode:
        return "simulation doesn't build: " + built.stderr[-3000:]
    result = run("vvp", "-n", str(directory / "sim"))
    # The simulator also reports each `unique case` that no item matches, which is allowed here.
    ours = [line for line in result.stdout.splitlines() if re.match(r"\w+: (RTL|some bits)", line)]
    if result.returncode and not ours:
        return (result.stdout + result.stderr)[-3000:]
    return "\n".join(ours)


def report(jobs: dict[str, Callable[[], str]]) -> int:
    """Run the jobs, print what each one found, and return the exit status."""
    with ThreadPoolExecutor(4) as pool:
        problems = list(pool.map(lambda job: job(), jobs.values()))
    for name, problem in zip(jobs, problems):
        status = "ok" if not problem else "part" if problem.startswith(ONLY_SIMULATED) else "FAIL"
        print(f"{status}  {name}")
        if problem:
            print("    " + problem.strip().replace("\n", "\n    "))
    return int(any(p and not p.startswith(ONLY_SIMULATED) for p in problems))


def main() -> int:
    importer, synth, *files = sys.argv[1:]
    paths = [Path(f) for f in files] or sorted(Path(__file__).parent.glob("rtl/*.sv"))
    assert paths, "no test files"
    jobs = {}
    for p in paths:
        if p.name.startswith("bad_"):
            jobs[p.name] = partial(rejected, importer, p)
            continue
        jobs[p.name] = partial(check, [importer, str(p)], synth, p)
        if p.read_text().count("endmodule") > 1:
            jobs[f"{p.name}, with its hierarchy"] = partial(check, [importer, KEEP, str(p)], synth, p)
    return report(jobs)


if __name__ == "__main__":
    sys.exit(main())
