# Decision 0004 — An instance has named pins and no meaning of its own

**Status:** Accepted (2026-12-29).

**Current architecture:** [IR specification](../../spec/ir-text-format.md#instances), [importer](../importer.md), [technology model](../technology-model.md) and [mapping](../mapping.md).

**TL;DR.** In the context of designs that instantiate RAM macros, facing an IR that has to know what every node means, we chose a generic instance whose ports are only names, and let the library say what they are, accepting that the word level can't check or optimize anything through one.

## Context

RTL for a real process instantiates its RAMs by cell name. The IR had no way to hold something that it can't describe. Keeping the hierarchy of a design will need instances as well.

The library knows the ports, directions, clocks and timing of a macro. RTL often has only an empty module for it.

## Decision

1. One operation, `inst`, stands for any use of a module. It lists its inputs by port name. A second operation, `pin`, reads one output.
2. An instance holds state as far as the graph is concerned, so its outputs don't depend on its inputs within a cycle.
3. The mapper matches ports with the library, and stops if a name, width, direction or clock doesn't fit. It also stops for a macro with a combinational path, or an output that the library gives no delay for, because those paths would go unseen.
4. A port is a clock if its declaration is marked `(* clock *)`, or if it's connected to a clock port of the design. `synth stubs` writes such declarations from Liberty.

## Alternatives considered

- **A RAM macro operation with an address, data and enable** — rejected because macros differ in their ports, and the same mechanism wouldn't hold other blocks or modules.
- **Turn macro pins into ports of the module before mapping** — rejected because timing would lose the macro's delays, setup times and loads. The equivalence checks do cut designs this way.
- **Read Liberty in the importer** — rejected because the importer is the only part that doesn't depend on the process.

## Consequences

- Any library cell without a combinational path can be instantiated, not just RAMs.
- Hierarchy can use the same operation, with modules that are in the file.
- An asynchronous-read RAM isn't supported yet.

## Walk-back options

- **If clocks have to be known at the word level for each port** — add the clock of each port to `inst`, from an attribute or from Liberty.

## Links

- [Decision 0003](0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md)
- [Plan: larger designs](../../plans/larger-designs.md)
