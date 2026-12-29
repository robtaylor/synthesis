# Plan — First prototype: one arithmetic path from RTL to mapped cells

**Status:** Implemented (2026-12-29).

## Goal

Take small arithmetic-heavy SystemVerilog modules to a mapped ASAP7 netlist in which every gate names its RTL lines, with structure chosen from Liberty timing. This tests the riskiest parts of [Decision 0001](../../architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) before we build breadth.

## Prerequisites

- Decision 0001 reviewed by the maintainer.
- Done: a way to run OpenROAD-flow-scripts. Its amd64 Docker image runs emulated on the development Mac.

## Where things stand (2026-12-29)

- Research is done. The notes are in `docs/research/`, except ABC and mockturtle, whose notes file wasn't saved.
- WS1 is done. Blood 0.0.25 matched Rust on the graph benchmark.
- WS2, WS3 and WS4 are done.
- WS5 works from RTL to a sized netlist. Some equivalence proofs don't finish.
- WS6 is done. After routing, our netlists are on average 11.5% faster than those from Yosys and ABC, at 6.6% more area. At equal speed, the eight that were larger are 8% smaller.
- Eight designs have no finished proof. For the prototype we accept simulation for them. The proofs continue in [Larger designs](../larger-designs.md).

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

The build time includes generating random operands. The source and commands are in [`blood-aig`](../../architecture/decisions/spikes/blood-aig/README.md). This doesn't test threads, the C interface, large programs or compiler bugs.

### WS2 — IR and text format

**Status:** Done on 2026-12-28. The [specification](../../spec/ir-text-format.md) is approved, and `src/ir/` implements it. Checking a 300,000-node graph takes 0.16 s and 250 MB on an M4 Pro.

Write the language-neutral spec, reader, writer and checker for the subset the prototype needs: values, arithmetic, sum of products, selects, clocks, resets, registers and provenance.

**Exit criteria:**

- Every test file survives a read and write unchanged.
- The checker rejects malformed graphs and objects without provenance.
- The checker lists clock-domain crossings and asynchronous resets with no known release clock.

### WS3 — Importer

**Status:** Done on 2026-12-28. The [importer](../../architecture/importer.md) is in `importer/`.

A C++ process that uses slang, preferably through `sv-elab`, and writes our text format.

**Exit criteria:**

- Met: the `mock-alu` benchmark, one multiply-accumulate element and one Ibex module import with enables, resets and signedness intact. In fact 20 Ibex modules import, including the whole core.
- Met: anything unsupported stops with an RTL line. The tests cover seven cases.

Yosys proved 18 of those 21 designs equivalent to their RTL. The proofs for `ibex_core`, `ibex_ex_block` and `ibex_multdiv_fast` ran out of time, so those three were only simulated. `mock-alu` ships its multiplier as mapped gates, so the test uses `a * b` instead.

### WS4 — Technology model

**Status:** Done (2026-12-28). See [technology model](../../architecture/technology-model.md).

Read Liberty, work out cell roles from function, and answer delay and area queries using slew and load.

**Exit criteria:**

- Met: arc delays match OpenSTA, on every ASAP7 RVT cell and on three other open libraries. Three-state cells and arcs that start at an output weren't compared.
- Met: scrambling the cell names, pin names and units of ASAP7 and those three libraries doesn't change any result.

### WS5 — Arithmetic, mapping and sizing

**Status:** Built on 2026-12-28, with one exit criterion partly met. See [mapping](../../architecture/mapping.md) for the design and the check results.

Merge sum-of-products clusters, generate adder and compressor candidates, lower them to XAIGER with origins, then map with the origin-tracking ABC branch. Buffer and size afterwards. Sizing is in scope because it cut delay by about 58% in our ABC runs, so unsized timing would mislead us.

**Exit criteria:**

- Partly met: every mapped netlist passes equivalence checking against the RTL. All of them pass simulation, and Yosys proves most. Eight designs, mostly with multipliers, have no finished proof.
- Met: every gate has at least one source line, and a check in our own test suite confirms that origins are correct at an agreed level. The level is 98% for gates with a known function and 95% for new ones. It reads the XAIGER our flow emits. Coverage alone isn't enough, as the [spike](../../architecture/decisions/spikes/abc-origin-precision.md) showed.
- Met: we know which tool does the sizing and whether origins survive it. Our own code does it, so they do. See [Decision 0002](../../architecture/decisions/0002-do-our-own-buffering-and-sizing-and-recover-origins-by-simulation.md).

**Left for later:**

- Move the lookup of flops, clock gates and gate families into the technology model.
- Turn mux chains into `priority` nodes in a pass over the IR, instead of finding them during lowering. This is now in the [follow-up plan](../larger-designs.md).
- Recover origins for each gate instead of each AND, which would remove several fix-ups.
- Map the logic behind clock-domain crossings and asynchronous resets without restructuring it.

### WS6 — Evaluation

**Status:** Done on 2026-12-29. The 90% target for picking RTL variants was narrowly missed, at 21 of 24.

Compare with Yosys and ABC on the same Liberty and constraints, timed by OpenSTA, then after place and route.

Results on ASAP7 RVT at the typical corner, on 2026-12-29. Both tools used the cells that OpenROAD-flow-scripts allows. Yosys ran ABC's speed script from OpenROAD-flow-scripts with each of three adders, and the one with the best median delay counts. Each number is a ratio of medians over five runs with shuffled input. Ratios below 1 mean ours is better.

| Module | Delay | Area | Area at Yosys's speed | Delay after routing | Area after routing |
|---|---|---|---|---|---|
| `mac` | 0.72 | 1.02 | 0.50 | 0.79 | 0.96 |
| `sums` | 0.70 | 0.97 | 0.53 | 0.76 | 0.95 |
| `ibex_load_store_unit` | 0.88 | 1.11 | 0.98 | 0.98 (noise) | 1.07 |
| `ibex_alu` | 0.79 | 1.21 | 0.82 | 0.89 | 1.20 |
| `ibex_multdiv_fast` | 0.73 | 1.22 | 0.73 | 0.81 | 1.12 |
| `ibex_ex_block` | 0.72 | 1.23 | 0.79 | 0.78 | 1.18 |
| `ibex_fetch_fifo` | 0.85 | 0.99 | 0.91 | 0.98 (noise) | 0.97 |
| `ibex_compressed_decoder` | 0.91 | 1.18 | 1.11 | 0.97 (noise) | 1.18 |
| `ibex_id_stage` | 0.91 | 1.21 | 1.01 | 0.98 (noise) | 1.14 |
| `ibex_multdiv_slow` | 0.91 | 1.01 | 0.89 | 0.95 | 1.04 |
| `ibex_pmp` | 0.81 | 0.92 | 0.69 | 0.85 | 0.93 |
| `ibex_cs_registers` | 0.80 | 1.16 | 0.98 | 0.91 | 1.09 |
| Geometric mean | 0.81 | 1.10 | 0.81 | 0.88 | 1.07 |

"Noise" means that the delay ranges of the two tools overlap. Our delay is clearly better on eight modules after routing and within the noise on the other four. Our area is worse on eight.

- **Before routing**, nets have no wire load. Reset pins aren't timed, because Yosys leaves resets without buffers and place and route would add them. Our area includes our own reset buffers.
- **After routing**, both netlists went through OpenROAD-flow-scripts at the same corner, with a clock 25% faster than the quicker netlist. The clock has to be out of reach, because the flow stops working on timing once it's met. An earlier attempt with an easy clock gave meaningless results.
- **The extra area comes from aiming for speed alone.** The eight modules with larger netlists were routed again, with ours only aiming for the speed of Yosys. The area is then 0.92 of Yosys's on average and every delay is within the noise. At full speed, the same eight are at 1.13 with 0.91 of the delay.
- **`ibex_compressed_decoder`** is the exception, at 1.14 of the area even then. We don't simplify nested `case` logic at the word level, so ABC starts from 4578 AND gates instead of the 1896 that Yosys gives it.

**Picking RTL variants.** `tests/gate/variants` has ten small functions, each written in three ways. All were mapped and routed five times. Of the 30 pairs of versions, 24 differ clearly after routing. Our timing before placement predicts 21 of those, or 88%. It picks the best version, or one that isn't clearly worse, for 8 of 10 functions.

| Missed pair | Expected difference | Difference after routing |
|---|---|---|
| `saturate`, `signs` against `top_bits` | 1.4% slower | 0.7% faster |
| `saturate`, `signs` against `wide` | 1.4% slower | 0.8% faster |
| `first_one`, `down` against `isolate` | 1.0% slower | 5.2% faster |

All three misses are between versions that we expected to be within 2% of each other, so a report for engineers should call such pairs too close to tell. That limit comes from these same results and needs a test on other designs. The set is also small, and we wrote it ourselves. `first_one` and `select16` were routed at 20% utilization instead of 50%, because designs that small don't fit well on a dense die.

**LogikBench arithmetic**, also on 2026-12-29 and before routing. Of the 67 designs that import, 66 have a result from Yosys within its two minutes; `dotprod` doesn't. On average our delay is 0.75 of Yosys's and our area 1.16, or 0.77 at the speed of Yosys. The delay is clearly better on 62 and clearly worse on two carry-save adders, by 2% and 4%.

- **`addmod`** was 42% slower than Yosys at first, because it waited for one wide sum before starting the next. Repeating the shared sum made it 2.6 times faster than Yosys.
- **Rotators** written as two shifts are over 30% larger than those of Yosys at equal speed. We don't recognise them yet.

**Exit criteria:**

- Met: each result is the median of at least five perturbed runs, with its spread.
- Met: the report says how often we pick the RTL variant that wins after routing. The proposed target of 90%, counting only gaps above the noise, was narrowly missed.

## Phase exit criteria

- [x] All workstream exit criteria are met or explicitly deferred. The eight unfinished proofs from WS5 and the narrowly missed 90% target from WS6 continue in [Larger designs](../larger-designs.md).
- [x] Source locations survive placement in OpenROAD, or the gap is documented. They survive routing too, except on cells that the flow adds. See [mapping](../../architecture/mapping.md#tests).
- [x] Delay and area are no worse than Yosys and ABC beyond the noise, or we know why.
- [x] A follow-up plan covers memories, hierarchy, caching, and Gemmini and NVDLA. See [Larger designs](../larger-designs.md).

## Open questions

- Someone should contact the authors of OpenROAD's L-IR before we freeze the IR. The maintainer decides who and when.
- `&dch` needs better origin recovery. The maintainer deferred this until after the prototype (2026-12-28), and Decision 0002 removed the dependency by recovering origins after ABC. The fix would still make new gates more precise. The ABC branch also writes no origins at all after recipes with `&if -g` or `&synch2`.
- NVDLA has a custom licence that needs review.
- ABC's default build includes a port of a GPLv3 solver, used with its author's permission. Get that checked before we ship ABC with anything.
- OpenSTA is GPLv3 or commercially licensed. Run it as a separate process until someone decides on linking.

## References

- [IR design](../../architecture/ir.md)
- [Process-awareness and benchmark notes](../../research/process-aware.md)
- [Literature notes](../../research/literature.md)
- HighTide, a benchmark suite that already runs Gemmini and NVDLA on ASAP7: <https://github.com/VLSIDA/HighTide>
- LogikBench, 250 Verilog circuits under MIT, with published ASAP7 results for Yosys: <https://github.com/zeroasiccorp/logikbench>. It includes NVDLA. On 2026-12-29 our importer read 147 of them unchanged, 67 of the 71 arithmetic ones among them. The commonest causes of failure were memories (40) and Verilog gate primitives (39).
