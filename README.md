# Synthesis

An experimental RTL synthesis tool for ASICs, meant for open-source flows that give RTL engineers feedback.

**There's no synthesizer here yet.** So far there's a design, the research behind it, a SystemVerilog importer, a technology model, and a reader, writer and checker for the intermediate representation.

The plan rests on three ideas:

- The intermediate representation keeps RTL meaning, such as types, arithmetic, enables and resets, instead of lowering it early.
- Every gate can name the RTL lines it came from.
- The target process informs decisions from the word level down, through a technology model built from Liberty files.

## Where to start

- [Decision 0001](docs/architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) explains the proposed approach and the alternatives.
- [IR specification](docs/spec/ir-text-format.md) defines the word level and its text format.
- [IR design](docs/architecture/ir.md) shows what's built and what's still proposed.
- [Importer](docs/architecture/importer.md) covers how SystemVerilog becomes IR.
- [Technology model](docs/architecture/technology-model.md) covers what's known about cells, and how it's checked.
- [First prototype](docs/plans/first-prototype.md) is the current plan.
- [Research notes](docs/research/README.md) cover Yosys, CIRCT, OpenROAD, prjunnamed, the literature and process data.

## Build

The prototype is written in [Blood](https://blood-lang.org), a pre-alpha language. The IR specification doesn't depend on it. With Blood 0.0.25:

```sh
mkdir -p build
blood test
blood build synth.main -o build/synth
build/synth check tests/ir/mac.ir
```

`synth check` reports invalid IR as errors. Clock-domain crossings, resets with no known release clock and reliance on a designer's claims are warnings. `synth format` prints a file in canonical form.

The importer is a C++ program. It needs CMake 3.28, Ninja and a C++20 compiler, and downloads slang and sv-elab:

```sh
cmake -S importer -B build/importer -G Ninja
cmake --build build/importer --target synth-import
build/importer/synth-import design.sv --top my_module --ir-output my_module.ir
build/synth check my_module.ir
```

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

## Licence

[Apache License 2.0](LICENSE)
