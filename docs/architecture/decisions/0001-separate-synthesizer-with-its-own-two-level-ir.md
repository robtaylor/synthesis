# Decision 0001 — Separate synthesizer with its own two-level IR

**Status:** Accepted (partial) (2026-12-29).

**Current architecture:** [IR](../ir.md).

**TL;DR.** In the context of an open-source flow that gives RTL engineers feedback, facing tools that lose RTL meaning and source locations before mapping, we chose a separate synthesizer with its own word-level and gate-level IR to keep that information to the final netlist, accepting that we must write our own word-level optimizer, and later our own mapper.

## Context

No code exists yet. This record rests on the December 2026 survey in `docs/research/`.

The goal was synthesis for an open-source flow that gives RTL engineers feedback. Three needs followed. Results had to rank design choices correctly after place and route. Reports had to point at RTL lines. Structure had to be chosen for the target process, because the best adder differed between ASAP7 and gf180 in our measurements.

Existing tools fell short in specific ways:

- Yosys kept a source location on 65% of picorv32's logic cells before ABC and on none after it. Its `synth` command takes no Liberty file, clock or constraints.
- OpenROAD's `syn` discards source locations in its slang adapter, rejects memories and always flattens. We read this in its code and README. Four silent wrong-logic bugs were open on 2026-12-28.
- CIRCT left `always @(a or b)` as simulation-level code while its importer exited with success. It turned a flop's enable into a feedback mux. We reproduced both with release 1.166.1.
- Upstream ABC has no per-line provenance, one timing corner and no wire model. The maintainer's open pull request, [berkeley-abc/abc#487](https://github.com/berkeley-abc/abc/pull/487), adds origin sets carried through the XAIGER "y" extension. It works through `&nf`, but `&dch` and `&dc2` keep only the origins of output drivers. See the [spike](spikes/abc-origin-precision.md).

## Decision

1. Build a separate synthesizer. It hands a mapped Verilog netlist to OpenROAD-flow-scripts through `SYNTH_NETLIST_FILES`.
2. Use slang for SystemVerilog, preferably through `sv-elab`, in a separate C++ importer process.
3. Define our own IR with two linked levels: a word level that keeps RTL meaning, and a compact gate network that can hold alternative structures.
4. Specify the IR and its text format independently of the implementation language. The prototype is in Blood, and the maintainer accepts a rewrite if the project gets serious.
5. Map with the origin-tracking ABC first, as an external process that reads and writes XAIGER directly. Write our own mapper later, when we need wires, corners or Vt choice in the mapping cost.
6. Treat unsupported RTL as an error with a source line.

## Alternatives considered

- **Extend OpenROAD `syn`** — rejected because its IR drops the information we need, and a replacement called L-IR is being built beside it. L-IR has hierarchy and source locations, but we found no memories or RTL facts in it, and nothing used it yet.
- **Build on CIRCT** — rejected as the core because its importer loses register and enum meaning, its mapper uses fixed pin delays, and it ties us to a moving LLVM version. It's still a good reference for arithmetic generators and per-module threading.
- **Improve Yosys and ABC** — rejected because the losses are in their data models, not in one pass.
- **Fork prjunnamed** — rejected because it targets FPGAs and has no timing or area model. We take its `case` representation and its automatic merging of source ranges.

## Consequences

- Source locations, types and facts can be core fields from the start.
- Our own mapper is deferred, which removes the largest cost from the first prototype. We depend on an unmerged ABC branch until then.
- Writing XAIGER ourselves means we don't need the Yosys half of that work, which YosysHQ declined to merge.
- A separate importer process keeps C++ out of the core and makes a rewrite cheaper. It adds a serialization step.
- Blood was 16 days old and pre-alpha when chosen. Its own security policy says its ownership checker accepts some unsafe programs.
- `sv-elab` refuses pull requests with LLM-generated code. Fixes made with AI help need a fork.

## Walk-back options

- **If L-IR gains memories, facts and passes** — compare again, and consider contributing our word level to it.
- **If the first prototype can't keep provenance through arithmetic merging** — fall back to cluster-level attribution, where every gate in a merged cluster names all of its lines.
- **If Blood blocks us** — reimplement from the IR spec and test cases.

## Links

- [Spike: ABC origin precision](spikes/abc-origin-precision.md)
- [Plan: first prototype](../../plans/archive/first-prototype.md)
- [OpenROAD and prjunnamed notes](../../research/openroad-prjunnamed.md)
- [CIRCT notes](../../research/circt.md)
- [Yosys notes](../../research/yosys.md)
