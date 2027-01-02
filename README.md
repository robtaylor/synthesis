# Synthesis

An experimental RTL synthesis tool for ASICs, meant for open-source flows that give RTL engineers feedback.

**This is an early prototype.** It takes a SystemVerilog design to a sized netlist of standard cells, using ABC for part of the work:

- **Hierarchy** is flattened unless you ask to [keep it](docs/architecture/mapping.md#modules). Kept modules are mapped separately, but timed and sized together.
- **Memories** are built from flops, unless a RAM macro is instantiated or [described](docs/architecture/mapping.md#choosing-ram-macros).
- **Timing** ignores wires.

The largest design so far is the compute array of Gemmini, with about half a million cells. We routed it on ASAP7 next to the fastest netlist from Yosys, and [ours was 23% faster with 35% less area](docs/plans/larger-designs.md). That's one run of each. Small modules were [compared the same way](docs/plans/archive/first-prototype.md), with several runs of each.

The plan rests on three ideas:

- The intermediate representation keeps RTL meaning, such as types, arithmetic, enables and resets, instead of lowering it early.
- Every gate can name the RTL lines it came from.
- The target process informs decisions from the word level down, through a technology model built from Liberty files.

## Where to start

- [Decision 0001](docs/architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) explains the approach and the alternatives.
- [IR specification](docs/spec/ir-text-format.md) defines the word level and its text format.
- [IR design](docs/architecture/ir.md) shows what's built and what's still proposed.
- [Importer](docs/architecture/importer.md) covers how SystemVerilog becomes IR.
- [Technology model](docs/architecture/technology-model.md) covers what's known about cells, and how it's checked.
- [Mapping](docs/architecture/mapping.md) covers how IR becomes a netlist, and how it's checked.
- [Larger designs](docs/plans/larger-designs.md) is the current plan. [First prototype](docs/plans/archive/first-prototype.md) is finished, and has the evaluation results.
- [Research notes](docs/research/README.md) cover Yosys, CIRCT, OpenROAD, prjunnamed, the literature and process data.

## Build

The prototype is written in [Blood](https://blood-lang.org), a pre-alpha language. The IR specification doesn't depend on it. With Blood 0.0.25:

```sh
mkdir -p build
blood test
blood lint
blood build synth.main -o build/synth
build/synth check tests/ir/mac.ir
```

`synth check` reports invalid IR as errors. Clock-domain crossings, resets with no known release clock and reliance on a designer's claims are warnings. `synth format` prints a file in canonical form, and `synth flatten` also inlines its modules into one.

The importer is a C++ program. It needs CMake 3.28, Ninja and a C++20 compiler, and downloads slang and sv-elab:

```sh
cmake -S importer -B build/importer -G Ninja
cmake --build build/importer --target synth-import
build/importer/synth-import design.sv --top my_module --ir-output my_module.ir
build/synth check my_module.ir
```

It takes slang's options, so the files and options of a design can also come from a `.f` file. With `-F design.f`, paths in the file are relative to the file itself, and with `-f design.f` to the current directory.

Its tests need Yosys and Icarus Verilog:

```sh
python3 importer/tests/check.py build/importer/synth-import build/synth
```

The technology model reads Liberty files, compressed or not:

```sh
build/synth cells my_library.lib
```

Its comparison with [OpenSTA](https://github.com/parallaxsw/OpenSTA) needs the `sta` program:

```sh
uv run tests/tech/compare_opensta.py build/synth "$(which sta)" my_library.lib
uv run tests/tech/compare_scrambled.py build/synth my_library.lib
```

Mapping needs [ABC](https://github.com/berkeley-abc/abc). It writes a Verilog netlist in which each cell has a `src` attribute, and prints the delay, area and leakage:

```sh
build/synth map --abc abc my_module.ir my_module.v my_library.lib
```

By default, the result is as fast as possible. `--period` sets a clock period in ps to aim for, and saves area. To keep modules, import the design with its hierarchy, and say what to keep:

```sh
build/importer/synth-import design.sv --top my_module --best-effort-hierarchy --ir-output my_module.ir
build/synth map --abc abc --period 800 --keep-levels 1 my_module.ir my_module.v my_library.lib
```

`build/synth` without arguments lists all commands and options.

Its checks need the importer, ABC, Yosys and Icarus Verilog:

```sh
python3 tests/gate/check_netlists.py build/importer/synth-import build/synth abc my_library.lib
python3 tests/gate/check_rams.py build/importer/synth-import build/synth abc my_library.lib
python3 tests/gate/check_origins.py build/synth abc my_library.lib --ir my_module.ir
```

On each pull request, CI proves netlists, and compares delay and area with [stored results](tests/gate/results.json) of ours and [of Yosys](tests/gate/yosys.json). It also times the mapper next to the version before. `check_results.py` in `tests/gate` makes the same comparison of delay and area locally. `compare_yosys.py` and `route.py` compare with Yosys in more depth, before and after place and route.

## Licence

[Apache License 2.0](LICENSE)
