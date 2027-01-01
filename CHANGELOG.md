# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project uses
[Semantic Versioning](https://semver.org/). See `docs/release-process.md`
for how a release is cut.

## [Unreleased]

### Added

- Design documents, research notes and a plan for the first prototype.
- A specification for the word-level IR and its text format.
- `synth check` and `synth format`, which validate and normalize IR files.
- `synth-import`, which turns SystemVerilog into IR.
- A technology model that reads Liberty files, with `synth cells` and `synth delays` to query it.
- `synth map`, which turns IR into a buffered and sized Verilog netlist whose cells name their RTL lines.
- Memories, built from flops or from RAM macros that the RTL instantiates or that are described with `--rams`.
- `synth map --keep`, `--keep-levels` and `--keep-from`, which map modules separately and time them together.
- CI, which proves netlists and compares delay, area and run time with earlier versions and Yosys.
- Clock gating cells for clock gates that the RTL models with a register, where that's safe, or everywhere with `--clock-gates trust`.
- `synth map --cache`, which keeps results of ABC for later runs, and `--effort quick`, for faster runs after an edit.
