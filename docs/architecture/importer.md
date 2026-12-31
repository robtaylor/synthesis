# Importer

*Reference: the current design as it stands in the code. The why lives in the decision records linked from each section; the not-yet-built work is under [Implementation status](#implementation-status). Present tense means "true today". If a claim here is stale, the code moved and this doc didn't.*

`synth-import` reads SystemVerilog and writes [IR text](../spec/ir-text-format.md). It's a separate C++ program in `importer/`, because the best SystemVerilog front ends are C++ libraries. Rationale: [Decision 0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Implementation status

**Implemented:** one top-level module, with its instances flattened or [kept](#hierarchy), all synthesizable operators, with division only for unsigned numbers by a constant power of two, registers with enables and one reset, structs, enums, arrays, memories, black boxes, functions and loops.

**Rejected with an RTL location:** latches, combinational loops, arrays over 4,096 bits that can't be a memory, other division, tristates, `inout` ports, black boxes with parameters, registers on both clock edges, registers with an asynchronous set and reset, and signals with several drivers that something reads.

**Not done:**

- Flattening the instances that can't be kept because of a hierarchical reference, or a reset value that comes from a port. Both are errors.
- Large arrays of registers with an enable for each bit. A 512 × 8 RAM with a bit mask takes over a minute as registers, because the time grows much faster than the number of words.
- Arrays with several dimensions as one memory. `m[4][256]` becomes 4 very wide words, because only the first index is an address.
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
| Writes to one address that change different bits, such as a loop over byte enables | One write with an enable for each part |
| X, or a signal that nothing drives | `any` |

The name test exists because a clear and a synchronous reset look the same in RTL. A clear with another name stays as logic, which does the same thing.

An array becomes a `mem` if it has more than 4,096 bits, if an attribute such as `ram_style` asks for one, or if two processes can write the same element. Everything else becomes registers, and `--max-array-bits` moves the limit. An array that's reset or used as a whole can't be a memory. If it's also over the limit, it's an error. Our patch to `sv-elab` turns on its memory detection, and `wants_memory` makes this choice. Reading past the end of any array gives `any`, also for two-state types such as `bit`, where SystemVerilog says 0. Rationale: [Decision 0003](decisions/0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md).

A module becomes an `inst` if it's marked `(* blackbox *)` or named with `--blackboxed-module`. Its inputs keep their port names. An input is a clock if its port is marked `(* clock *)`, or if it's connected to a port that's a clock elsewhere in the design. That attribute only counts for the port right after it, as SystemVerilog defines. In the old style, it goes before the `input` line, and is missed if a separate `wire` line declares the same port. A clock input that's tied to a constant is passed on as data. Modules between `` `celldefine `` and `` `endcelldefine `` are black boxes too. One that nothing uses doesn't count as a top-level module. `synth stubs` writes such modules for the memories in a Liberty file. Rationale: [Decision 0004](decisions/0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md).

Older Verilog often shares one `integer i` between the loops of several processes. Each process then drives it, so a second driver is only an error if something reads the signal.

A port used as both a clock and a reset becomes a clock, with explicit conversions for the reset.

A synchronous reset that an enable can block also stays as logic, because a reset wins over the enable in the IR.

## Hierarchy

`--best-effort-hierarchy` keeps modules apart. Without it, everything is flattened into the top module. Rationale: [Decision 0006](decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md).

- **Names.** A module gets its RTL name and the values of the integer parameters that were set, such as `fifo_DEPTH4`. If that's over 60 characters, it only gets its RTL name. Modules with the same name and different content are numbered, and those with the same content become one.
- **Order.** `sv-elab` builds every instance separately. `lower.cc` then goes through them with children first, so the kinds of a module's ports are known when something uses it. A port that a module uses as a clock or reset has that type for its parent as well.
- **Outputs.** A `pin` is always data, so a clock or reset that leaves a module goes out as its level. `synth flatten` and `synth map` cancel the conversions when they inline the module.
- **What's flattened anyway.** Instances with interface ports, `ref` ports or ports made of several signals, and those marked `(* keep_hierarchy = 0 *)`. That attribute also gets around the two errors listed above.

## Source locations

Each node takes the source range of its expression. The logic of an `if` or `case` takes the range of its condition. When a `mux` becomes an enable or a reset, the register keeps the range of the `mux` as a contributor. Code from a macro counts as coming from where the macro is used. `sv-elab` doesn't pass a location for `if` and `case`, so `importer/patches/sv-elab.patch` adds it. The patch also makes `unique` and `priority` untrusted by default, and passes on the names of kept instances.

`sv-elab` doesn't accept contributions written with AI, so the patch stays here.

## Tests

`importer/tests/check.py` runs small modules through the importer and `synth check`. It then compares the result with the RTL in two ways, using a converter written from the specification:

- Yosys proves them equivalent from its own reading of the RTL. This covers all values, but not clock edges or reset timing.
- Icarus Verilog simulates them side by side with clocks and resets changing at random. This covers edges and reset timing.

The proof turns the pins of a black box into ports, so it covers the logic around the box. The simulation uses the box's model from the RTL.

Files with several modules are also imported with their hierarchy. `synth flatten` puts them together again before the comparison.

`importer/tests/check_designs.py` does the same for 20 Ibex modules and `mock-alu`. A proof that takes over 40 seconds is reported as `part`, meaning the design was only simulated. `--keep-hierarchy` does it with kept modules.

`importer/tests/check_logikbench.py` imports the LogikBench circuits and simulates them with Verilator, without a proof. It compares every output and up to 1,000 registers, and says how many of their bits ever changed.

On 2026-12-29, the 186 LogikBench circuits that import flat also imported with their hierarchy, except for three that ran out of time because of the slow case above. 51 of the others have several modules left. Inlined again, those have the same registers, memories and black boxes as the flat import. `gemm_layer` has 420 instances of 21 modules, and its file is 18 times smaller.

## Decisions behind this

- [Decision 0001 — Separate synthesizer with its own two-level IR](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md)
- [Decision 0003 — A memory owns its writes, and reads aren't clocked](decisions/0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md)
- [Decision 0004 — An instance has named pins and no meaning of its own](decisions/0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md)
- [Decision 0006 — Keep modules in the IR and inline them in the mapper](decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)
