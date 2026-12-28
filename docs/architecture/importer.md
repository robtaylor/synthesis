# Importer

*Reference: the current design as it stands in the code. The why lives in the decision records linked from each section; the not-yet-built work is under [Implementation status](#implementation-status). Present tense means "true today". If a claim here is stale, the code moved and this doc didn't.*

`synth-import` reads SystemVerilog and writes [IR text](../spec/ir-text-format.md). It's a separate C++ program in `importer/`, because the best SystemVerilog front ends are C++ libraries. Rationale: [Decision 0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Implementation status

**Implemented:** one top-level module with its instances flattened, all synthesizable operators except division, registers with enables and one reset, structs, enums, arrays, functions and loops.

**Rejected with an RTL location:** latches, combinational loops, memories over 4,096 bits, division, tristates, `inout` ports, black boxes, registers on both clock edges, registers with an asynchronous set and reset, and signals with several drivers.

**Not done:**

- Kept hierarchy and memories, which need IR support first.
- `case` as `index` or `priority`. A `case` becomes a chain of `mux` nodes, unless `sv-elab` turns it into a table.
- Facts from `unique` and `priority`. They're ignored, or trusted with `--trust-unique`, but never recorded as facts.
- Gated clocks as `gate`. A clock made by logic goes through `as_clock`.
- An enable for each part of a register. With byte enables, each byte keeps its `mux`, and the register gets one enable for when any byte loads.
- Source ranges for a file with one very long line. They work, but finding columns gets slow.

## How it works

1. [slang](https://github.com/MikePopoloski/slang) parses and checks the source.
2. [sv-elab](https://github.com/povik/sv-elab) turns it into operations on bits. `backend_builder.h` and `builder.cc` are its backend, and only record those operations.
3. `lower.cc` turns the recording into IR, and recovers what the bit-level form hides.

| What the recording has | What the IR gets |
|---|---|
| Operands padded to the width of the expression | The original operand, with its own width and sign |
| A chain of additions and products | One `sum`, unless a cut in between loses a carry |
| The low bits of a sum | `wrap` |
| A mux that feeds a register back to itself | The register's `enable` |
| A constant chosen by an input or register whose name says reset, such as `rst_ni` | A synchronous `reset` |
| X, or a signal that nothing drives | `any` |

The name test exists because a clear and a synchronous reset look the same in RTL. A clear with another name stays as logic, which does the same thing.

A port used as both a clock and a reset becomes a clock, with explicit conversions for the reset.

A synchronous reset that an enable can block also stays as logic, because a reset wins over the enable in the IR.

## Source locations

Each node takes the source range of its expression. The logic of an `if` or `case` takes the range of its condition. When a `mux` becomes an enable or a reset, the register keeps the range of the `mux` as a contributor. Code from a macro counts as coming from where the macro is used. `sv-elab` doesn't pass a location for `if` and `case`, so `importer/patches/sv-elab.patch` adds it. The patch also makes `unique` and `priority` untrusted by default.

`sv-elab` doesn't accept contributions written with AI, so the patch stays here.

## Tests

`importer/tests/check.py` runs small modules through the importer and `synth check`. It then compares the result with the RTL in two ways, using a converter written from the specification:

- Yosys proves them equivalent from its own reading of the RTL. This covers all values, but not clock edges or reset timing.
- Icarus Verilog simulates them side by side with clocks and resets changing at random. This covers edges and reset timing.

`importer/tests/check_designs.py` does the same for 20 Ibex modules and `mock-alu`. A proof that takes over 40 seconds is reported as `part`, meaning the design was only simulated.

## Decisions behind this

- [Decision 0001 — Separate synthesizer with its own two-level IR](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md)
