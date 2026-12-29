# Decision 0003 — A memory owns its writes, and reads aren't clocked

**Status:** Accepted (2026-12-29).

**Current architecture:** [IR specification](../../spec/ir-text-format.md#memories), [importer](../importer.md) and [mapping](../mapping.md).

**TL;DR.** In the context of adding memories to the word-level IR, facing RAM styles that differ in what a read returns during a write, we chose one state node that lists its writes in order, and reads that aren't clocked, accepting that matching a RAM macro has to look at the logic around a read.

## Context

RAM macros differ in their ports, masks and what a read gives while the same address is written. RTL describes all of that with ordinary assignments. LogikBench has 40 designs that need memories, and between them they use reads with and without a clock, bit and byte masks, two writers, and two clocks.

Other tools put these properties on the port. Yosys has a memory cell with a transparency mask, a collision mask, an enable, two resets and an initial value for every read port. Each pass that touches a memory has to know what all of them mean together.

## Decision

1. A memory is one node that holds state, like a register. It lists its writes, and a later write wins over an earlier one.
2. A read is an ordinary operation that gives the content before the clock edge. A register after it makes the read clocked, and a mux makes it return the new data.
3. A read outside the array gives `any`, and a write outside it does nothing.
4. Words keep the numbers they have in the RTL, so that a report names the word that the engineer wrote.
5. Arrays up to 4,096 bits stay registers, unless the RTL asks for a RAM or two processes can write the same element.

## Alternatives considered

- **Clocked reads with a collision mode** — rejected because every pass and checker would need the rules for each mode. The same behaviour is already expressible with a register and a mux.
- **Separate nodes for writes** — rejected because the order between two writes would then need its own edges, and a pass could drop one without noticing.
- **Expand memories in the importer** — rejected because a macro could never be used, and a 256 Kbit array would become 262,144 registers.

## Consequences

- Building a memory from flops is a small pass, and the existing checks cover it.
- The pass that picks macros has to recognise the register and mux after a read. It has all the information, but it must search for it.
- A macro that returns something undefined on a collision can only be used where the logic never reads and writes one address together, or where bypass logic is added.

## Walk-back options

- **If recognising clocked reads proves fragile** — add a clocked read as a second operation that the importer creates, defined as shorthand for the read and its register.

## Links

- [Decision 0001](0001-separate-synthesizer-with-its-own-two-level-ir.md)
- [Plan: larger designs](../../plans/larger-designs.md)
