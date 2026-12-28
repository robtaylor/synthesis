# Synthesis

An experimental RTL synthesis tool for ASICs, meant for open-source flows that give RTL engineers feedback.

**There's no synthesizer here yet.** The repository holds the design, the research behind it and two small experiments.

The plan rests on three ideas:

- The intermediate representation keeps RTL meaning, such as types, arithmetic, enables and resets, instead of lowering it early.
- Every gate can name the RTL lines it came from.
- The target process informs decisions from the word level down, through a technology model built from Liberty files.

## Where to start

- [Decision 0001](docs/architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) explains the proposed approach and the alternatives.
- [IR design](docs/architecture/ir.md) describes the proposed representation.
- [First prototype](docs/plans/first-prototype.md) is the current plan.
- [Research notes](docs/research/README.md) cover Yosys, CIRCT, OpenROAD, prjunnamed, the literature and process data.

The prototype will be written in [Blood](https://blood-lang.org), a pre-alpha language. The IR specification won't depend on it.

## Licence

[Apache License 2.0](LICENSE)
