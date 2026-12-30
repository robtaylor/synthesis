# Decision 0006 — Keep modules in the IR and inline them in the mapper

**Status:** Accepted (2026-12-29).

**Current architecture:** [IR](../ir.md), [importer](../importer.md) and [mapping](../mapping.md). Implemented as described under [Modules](../mapping.md#modules).

**TL;DR.** In the context of designs with many instances of the same module, facing engineers who want feedback soon after an edit, we chose to keep modules in the IR and let `synth map` decide which to inline, accepting that instances of a module share one implementation and that logic isn't optimized across the boundaries that stay.

## Context

The importer flattens a design into one module. Every edit then means mapping everything again, and a module that's used 256 times is mapped 256 times. Caching needs units that don't change when something else does.

Flattening gives the optimizer more to work with. How much that's worth depends on size, timing and the library, which the importer doesn't know.

## Decision

1. An `inst` whose module is in the same file means that module. Any other `inst` is a black box, as in [Decision 0004](0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md).
2. For a module in the file, each output depends on the inputs that it has combinational paths from. The tool works those out from the module, children first, and doesn't store them in the file. This amends point 2 of Decision 0004, which now holds only for black boxes.
3. The importer keeps every instance it can. `synth map` inlines the ones that its policy picks. That includes instances on a loop that only exists at the level of whole ports.
4. A module that's kept is mapped once, for the latest arrival, earliest requirement and largest load over all its instances.
5. The netlist keeps the modules that weren't inlined.

## Alternatives considered

- **Flatten in the importer, with options for what to keep** — rejected because the choice needs sizes and timing. Inlining everything in the mapper also gives a test: the result has to do the same as a flat import.
- **Always flatten, and cache smaller pieces of logic** — rejected because pieces cut by the tool move when the RTL changes, and engineers think in modules.
- **Map each instance for its own surroundings** — deferred. It repeats the work that keeping modules avoids. The tool should first report when the combined needs are more than any one instance has.
- **Store the combinational paths in the file** — rejected because an edit to a module would then change the text of the modules that use it, which spoils caching.

## Consequences

- Checks for loops and clock crossings have to look through instances, or keeping the hierarchy would hide problems that a flat design shows.
- Equivalence can be proved one module at a time.
- Instances that the importer can't keep at first, such as those with interface ports, are flattened as today.
- At first, modules that output a clock or reset are always inlined.

## Walk-back options

- **If boundaries cost too much delay** — inline more, up to everything, which gives today's flow.
- **If the instances of a module need very different things** — map more than one variant of it.

## Links

- [Plan: larger designs](../../plans/larger-designs.md#ws3--hierarchy)
