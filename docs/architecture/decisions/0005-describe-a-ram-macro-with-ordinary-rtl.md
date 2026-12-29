# Decision 0005 — Describe a RAM macro with ordinary RTL

**Status:** Accepted (2026-12-29).

**Current architecture:** [Mapping](../mapping.md#choosing-ram-macros).

**TL;DR.** In the context of replacing memories in RTL with RAM macros, facing Liberty files that don't say what a macro's enables do, we chose to describe each macro with a module of ordinary RTL, and to read it with the same code that reads the design, accepting that someone has to write that module.

## Context

The mapper built every memory from flops, unless the RTL instantiated a macro by name. Liberty gives a macro's pins, area and timing. It doesn't say which pin enables a write, whether an enable is active low, or what a read returns while the same word is written. A wrong guess gives a netlist that fails only when those cases happen.

[Decision 0003](0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md) left the logic around a read as ordinary operations, so something had to recognise it in the design anyway.

## Decision

1. A macro is described by a module with its name and ports that does what the macro does. The importer turns it into IR, and `synth map --rams` reads that.
2. One recogniser finds the ports, enables and collisions of a memory, for the description and for the design.
3. Where the macro gives something undefined, the description says so with `'x`.
4. A memory uses a macro only if the recogniser can show that it does the same. Everything else is built from flops, and the report says why.
5. Of the macros that fit, the one with the least area is used, if that's less than the area of flops.

## Alternatives considered

- **A file format of our own, like the one Yosys has for its memory mapping** — rejected because it's another language to learn, define and check, and it can't be simulated against the macro's own model.
- **Guess from the pin names in Liberty** — rejected because names differ between vendors, and nothing would show a wrong guess.
- **Read the vendor's simulation model** — rejected because those contain timing checks and test logic that the importer can't read.
- **A RAM operation in the IR with fields for each property** — rejected for the reasons in Decision 0003.

## Consequences

- The description is also a simulation model, so a check can run the netlist with it.
- There's no new language, and a description can be compared with the vendor's model in any simulator.
- The recogniser only accepts simple enables: ports or their opposites that all have to be true.
- Real macros have pins for tests and margins. A description can't yet say what to put on them, so such a macro is refused.

## Walk-back options

- **If descriptions are tedious for a whole memory compiler** — generate them from a table, since each is only a few lines.
- **If macros need facts that RTL can't express, such as the level of a test pin** — add attributes to the ports.

## Links

- [Decision 0003](0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md)
- [Decision 0004](0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md)
- [Plan: larger designs](../../plans/larger-designs.md)
