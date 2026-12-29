# Plan — Larger designs: from single modules to an accelerator

**Status:** Active.

## Goal

Take the prototype from single modules to a design such as Gemmini or the small NVDLA configuration. That needs memories, hierarchy and caching. It also needs the word-level clean-up that the evaluation showed we lack. This continues [Decision 0001](../architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Prerequisites

- Done: the [first prototype](archive/first-prototype.md) is finished.
- Done: Decision 0001 is accepted.
- A maintainer has reviewed NVDLA's licence. Gemmini doesn't have to wait for that.

## Where things stand (2026-12-29)

- WS1 has started.
- Of the 250 circuits in LogikBench, 147 import. Of the 103 that fail, 40 need memories: 26 have arrays that are too large to build from registers, and 14 instantiate RAM macros from a library.
- The importer flattens every design, and nothing is cached.

## Workstreams

### WS1 — Word-level clean-up

**Status:** Started on 2026-12-29. First, because it needs nothing else and improves everything after it.

Nested `case` and `if` logic reaches ABC much larger than it should be. For `ibex_compressed_decoder` we start with 4578 AND gates and Yosys with 1896, and ABC doesn't make up the difference. It's the one module that stays larger after routing when it aims for the speed of Yosys, by 14%.

- Remove select branches that can't be taken, and share equal ones.
- Turn mux chains into `priority` nodes in a pass over the IR, instead of during lowering.
- Recognise a rotate written as two shifts. Ours are over 30% larger than those of Yosys.

**Exit criteria:**

- `ibex_compressed_decoder` and the LogikBench rotators are no larger than those of Yosys at equal speed, beyond the noise.
- No other module in the evaluation gets clearly worse, and all of them still pass the equivalence and origin checks.

### WS2 — Memories

**Status:** Not started.

- Add memories to the IR, with ports, masks and the result of reading and writing one address at once.
- Recognise them in the importer, and treat known RAM macros as black boxes with timing from Liberty.
- Choose between macros, flops and latches from the technology model.

**Exit criteria:**

- All LogikBench circuits that fail only because of memories import, and pass simulation against their RTL.
- A design with a macro goes through routing.

### WS3 — Hierarchy

**Status:** Not started.

- Keep module instances in the IR, and time paths across them.
- Decide per instance whether to flatten it. Arithmetic has to merge across boundaries where that pays.

**Exit criteria:**

- `ibex_core` with its hierarchy kept is within the noise of the flattened one, or the cost of each boundary is reported.

### WS4 — Caching and run time

**Status:** Not started.

- Cache results by the content of a module, its constraints and the technology, so that an edit only redoes the modules that it changes.
- Reuse the work of ABC when only the clock period changes. Today a second period repeats all of it.
- Make timing incremental.

**Exit criteria:**

- After an edit to one module, a repeated run gives the same result as a clean one.
- The time for that is measured, and a target is agreed with the engineers who would use it.

### WS5 — Accelerators

**Status:** Not started. Needs WS2 and WS3.

- Pin the generated Verilog of one Gemmini configuration. Then do the small NVDLA configuration, if its licence allows.
- Compare with Yosys and ABC after routing, as the first prototype did.
- Check on RTL variants of real modules how often we pick the winner, and whether pairs within 2% are really too close to tell. On ten small functions we predicted 21 of 24 clear differences.

**Exit criteria:**

- Both designs are mapped, pass simulation against their RTL, and are routed.
- The report covers delay, area, run time and memory use, with at least five runs for each tool.

### WS6 — Proofs of multipliers

**Status:** Not started. Taken over from the first prototype.

Eight designs pass simulation, but Yosys can't finish proving them equivalent to their RTL: `mac`, `sums`, `widths`, `mock-alu`, `ibex_core`, `ibex_ex_block`, `ibex_multdiv_fast` and `ibex_cs_registers`. Most have multipliers.

- Find out for each one which part of the proof doesn't finish.
- Prove multipliers separately, with a checker that knows about them, and the logic around them as usual.

**Exit criteria:**

- All eight are proved, or the report says which part isn't and why.

## Phase exit criteria

- [ ] All workstreams are finished or explicitly deferred to another plan.
- [ ] An engineer can edit a module of an accelerator and see the effect on timing and area, with source lines.

## Risks

- Yosys can't prove large multipliers equivalent within our time limit. Larger designs need proofs for each module, or a checker that knows about multipliers.
- Routing is slow. The 12 small modules took over an hour for five runs of each tool.

## References

- [Evaluation results](archive/first-prototype.md)
- [IR design](../architecture/ir.md)
- [Mapping](../architecture/mapping.md)
- [Benchmark notes](../research/process-aware.md)
