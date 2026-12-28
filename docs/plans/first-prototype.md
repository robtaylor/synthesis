# Plan — First prototype: one arithmetic path from RTL to mapped cells

**Status:** Active.

## Goal

Take small arithmetic-heavy SystemVerilog modules to a mapped ASAP7 netlist in which every gate names its RTL lines, with structure chosen from Liberty timing. This tests the riskiest parts of [Decision 0001](../architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) before we build breadth.

## Prerequisites

- Decision 0001 reviewed by the maintainer.
- A Linux machine or container with OpenROAD-flow-scripts, for post-route runs. Neither OpenROAD nor OpenSTA is installed on the development Mac.

## Where things stand (2026-12-28)

- Research is done. The notes are in `docs/research/`, except ABC and mockturtle, whose notes file wasn't saved.
- WS1 is done. Blood 0.0.25 matched Rust on the graph benchmark.
- WS2, WS3 and WS4 are done.
- WS5 and WS6 haven't started. No synthesizer code exists.

## Workstreams

### WS1 — Blood check

**Status:** Done (2026-12-28).

Build a structurally hashed network of 10 million AND requests in Blood and in Rust, with identical inputs.

**Exit criteria:**

- Met: both produced 9,998,216 nodes and the same checksum.
- Met: no language review needed. More than 3x slower than Rust would have triggered one.

Medians of seven runs on an M4 Pro, one thread, overflow checks on in both:

| | Blood 0.0.25 | Rust 1.100.1 |
|---|---|---|
| Build 10M-node graph | 128 ms | 170 ms |
| Compute levels | 11 ms | 10 ms |
| Peak memory | 256 MB | 256 MB |

The build time includes generating random operands. The source and commands are in [`blood-aig`](../architecture/decisions/spikes/blood-aig/README.md). This doesn't test threads, the C interface, large programs or compiler bugs.

### WS2 — IR and text format

**Status:** Done on 2026-12-28. The [specification](../spec/ir-text-format.md) is approved, and `src/ir/` implements it. Checking a 300,000-node graph takes 0.16 s and 250 MB on an M4 Pro.

Write the language-neutral spec, reader, writer and checker for the subset the prototype needs: values, arithmetic, sum of products, selects, clocks, resets, registers and provenance.

**Exit criteria:**

- Every test file survives a read and write unchanged.
- The checker rejects malformed graphs and objects without provenance.
- The checker lists clock-domain crossings and asynchronous resets with no known release clock.

### WS3 — Importer

**Status:** Done on 2026-12-28. The [importer](../architecture/importer.md) is in `importer/`.

A C++ process that uses slang, preferably through `sv-elab`, and writes our text format.

**Exit criteria:**

- Met: the `mock-alu` benchmark, one multiply-accumulate element and one Ibex module import with enables, resets and signedness intact. In fact 20 Ibex modules import, including the whole core.
- Met: anything unsupported stops with an RTL line. The tests cover seven cases.

Yosys proved 18 of those 21 designs equivalent to their RTL. The proofs for `ibex_core`, `ibex_ex_block` and `ibex_multdiv_fast` ran out of time, so those three were only simulated. `mock-alu` ships its multiplier as mapped gates, so the test uses `a * b` instead.

### WS4 — Technology model

**Status:** Done (2026-12-28). See [technology model](../architecture/technology-model.md).

Read Liberty, work out cell roles from function, and answer delay and area queries using slew and load.

**Exit criteria:**

- Met: arc delays match OpenSTA, on every ASAP7 RVT cell and on three other open libraries. Three-state cells and arcs that start at an output weren't compared.
- Met: scrambling the cell names, pin names and units of ASAP7 and those three libraries doesn't change any result.

### WS5 — Arithmetic, mapping and sizing

**Status:** Not started.

Merge sum-of-products clusters, generate adder and compressor candidates, lower them to XAIGER with origins, then map with the origin-tracking ABC branch. Buffer and size afterwards. Sizing is in scope because it cut delay by about 58% in our ABC runs, so unsized timing would mislead us.

**Exit criteria:**

- Every mapped netlist passes equivalence checking against the RTL.
- Every gate has at least one source line, and a check in our own test suite confirms that origins are correct at an agreed level. It reads the XAIGER our flow emits. Coverage alone isn't enough, as the [spike](../architecture/decisions/spikes/abc-origin-precision.md) showed.
- We know which tool does the sizing and whether origins survive it. The branch doesn't carry them from GIA into ABC's older network, where `buffer` and `upsize` run.

### WS6 — Evaluation

**Status:** Not started.

Compare with Yosys and ABC on the same Liberty and constraints, timed by OpenSTA, then after place and route.

**Exit criteria:**

- Each result is the median of at least five perturbed runs, with its spread.
- The report says how often we pick the RTL variant that wins after routing. The proposed target is 90%, counting only gaps above the noise.

## Phase exit criteria

- [ ] All workstream exit criteria are met.
- [ ] Source locations survive placement in OpenROAD, or the gap is documented.
- [ ] Delay and area are no worse than Yosys and ABC beyond the noise, or we know why.
- [ ] A follow-up plan covers memories, hierarchy, caching, and Gemmini and NVDLA.

## Open questions

- Someone should contact the authors of OpenROAD's L-IR before we freeze the IR. The maintainer decides who and when.
- `&dch` needs better origin recovery. The maintainer deferred this until after the prototype (2026-12-28), so the prototype maps with plain `&nf`, which kept exact origins in the [spike](../architecture/decisions/spikes/abc-origin-precision.md). Measure line-level accuracy on real RTL before deciding how much the fix matters.
- NVDLA has a custom licence that needs review.
- ABC's default build includes a port of a GPLv3 solver, used with its author's permission. Get that checked before we ship ABC with anything.
- OpenSTA is GPLv3 or commercially licensed. Run it as a separate process until someone decides on linking.

## References

- [IR design](../architecture/ir.md)
- [Process-awareness and benchmark notes](../research/process-aware.md)
- [Literature notes](../research/literature.md)
- HighTide, a benchmark suite that already runs Gemmini and NVDLA on ASAP7: <https://github.com/VLSIDA/HighTide>
