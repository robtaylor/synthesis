"""Run the checks in check.py on real designs: Ibex modules and mock-alu.

sv2v translates Ibex for the tools that can't read it, and it doesn't share code with the importer.

    python3 importer/tests/check_designs.py build/synth-import build/synth IBEX MOCK_ALU [modules] [--keep-hierarchy]

IBEX is a checkout of https://github.com/lowRISC/ibex, and MOCK_ALU is flow/designs/src/mock-alu in
a checkout of https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts. With --keep-hierarchy, the importer keeps modules
apart, and `synth flatten` puts them together again before the check.
"""

import re
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

from check import KEEP, check, report, run

IBEX = """alu branch_predict compressed_decoder controller counter cs_registers csr decoder ex_block fetch_fifo
id_stage if_stage load_store_unit multdiv_fast multdiv_slow pmp prefetch_buffer register_file_ff wb_stage core""".split()
# Used by the modules above.
IBEX_PARTS = ["dummy_instr", "icache", "cheriot_ex", "trvk"]
MULTIPLIER = Path(__file__).parent / "multiplier.sv"


def fix_sv2v(verilog: str) -> str:
    """Undo a bug in sv2v 0.0.13, which assigns an argument's default over the value that was passed."""
    body = re.compile(r"function automatic \[31:0\] cm_sp_addi;.*?endfunction", re.S)
    return body.sub(lambda m: re.sub(r"\bdecr = 1'b0;", "", m[0]), verilog)


def ibex_sources(ibex: str) -> tuple[list[str], list[str], list[str]]:
    """The files of Ibex, the options they need, and the folders with the modules they use."""
    rtl, prim = Path(ibex, "rtl"), Path(ibex, "vendor/lowrisc_ip/ip")
    libraries = [prim / "prim/rtl", prim / "prim_generic/rtl"]
    options = [f"-I{prim / 'prim/rtl'}", f"-I{Path(ibex, 'vendor/lowrisc_ip/dv/sv/dv_utils')}", "-DSYNTHESIS"]
    files = [*sorted(libraries[0].glob("*_pkg.sv")), rtl / "ibex_pkg.sv", rtl / "ibex_cheriot_pkg.sv",
             *(rtl / f"ibex_{m}.sv" for m in IBEX + IBEX_PARTS)]
    return [*map(str, files)], options, [*map(str, libraries)]


def ibex_import(ibex: str, top: str) -> list[str]:
    """The importer's arguments for a module of Ibex."""
    files, options, libraries = ibex_sources(ibex)
    return [*files, *options, *(x for d in libraries for x in ("-y", d)), "--top", top]


def ibex_verilog(ibex: str, top: str) -> str:
    """A module of Ibex and all it uses as plain Verilog."""
    files, options, libraries = ibex_sources(ibex)
    plain = run("sv2v", *options, *(f"--libdir={d}" for d in libraries), f"--top={top}", *files)
    assert plain.returncode == 0, plain.stderr
    return fix_sv2v(plain.stdout)


def designs(ibex: str, mock_alu: str, only: list[str], examine: Callable[[list[str], Path], str]) -> int:
    """Run `examine` on each design, with the arguments that import it and the design as plain Verilog."""
    alu_files = [Path(mock_alu, "MockAlu.v"), Path(mock_alu, "BarrelShifter.v"), MULTIPLIER]

    def check_plain(top: str, arguments: list[str], plain: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, top + ".v")
            path.write_text(plain)
            return examine(arguments, path)

    def check_ibex(top: str) -> str:
        return check_plain(top, ibex_import(ibex, top), ibex_verilog(ibex, top))

    jobs = {"MockAlu": lambda: check_plain("MockAlu", [*map(str, alu_files), "--top", "MockAlu"],
                                           "\n".join(f.read_text() for f in alu_files))}
    jobs |= {f"ibex_{m}": partial(check_ibex, f"ibex_{m}") for m in IBEX}
    unknown = set(only) - set(jobs)
    assert not unknown, f"no such module: {unknown}"
    return report({name: job for name, job in jobs.items() if not only or name in only})


def main() -> int:
    keep = [KEEP] if "--keep-hierarchy" in sys.argv else []
    importer, synth, ibex, mock_alu, *only = [a for a in sys.argv[1:] if a != "--keep-hierarchy"]
    return designs(ibex, mock_alu, only, lambda arguments, rtl: check([importer, *keep, *arguments], synth, rtl))


if __name__ == "__main__":
    sys.exit(main())
