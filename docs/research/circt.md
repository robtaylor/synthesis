# CIRCT as a basis for a new synthesis tool

Goal it is judged against: a tool in an open-source flow that gives RTL engineers feedback. Priorities are SystemVerilog coverage, turnaround, source provenance, and QoR good enough to steer RTL decisions.

## How to read this

- **[R]** read in the source. **[X]** seen in an experiment. **[I]** inference. **[M]** memory, not checked.
- Paths are relative to the CIRCT root, `(scratch, not published) src/circt` (commit 3112d2c48d, 2026-12-23, unmodified).
- Experiments used release binary firtool-1.166.1 (2026-12-18), five days older than the clone. Where noted, they also used firtool-1.162.0 (2026-10-15). The machine is a 14-CPU Mac.
- Test inputs and outputs are in `(scratch, not published) circt-exp` and `(scratch, not published) rtl`.

## Verdict

Reuse parts of CIRCT, but do not make it the synthesis core.

1. Parsing is strong because it is slang. Lowering from Moore to the core dialects fails on ordinary synthesizable RTL, and returns exit code 0 when it does.
2. Enum, `unique`, X and signedness information is discarded before the core dialects, which is where synthesis would use it.
3. The word-level part (comb, datapath, arithmetic lowering) is good and worth learning from or calling.
4. The gate-level part is young. There is no complete path from Liberty to a mapped netlist, no sequential mapping and no load-dependent timing.
5. Locations on every op are the best provenance base of any option here, but the passes lose or blur them in specific, avoidable ways.

## 1. SystemVerilog coverage

### Pipeline [R]
`lib/Conversion/ImportVerilog/ImportVerilog.cpp:475-584`: slang, Moore, MooreToCore, LLHD, core. The per-module LLHD order is Mem2Reg, HoistSignals, HoistNets, Deseq (547), LowerProcesses (548), UnrollLoops (553), RemoveControlFlow, MapArithToComb, CombineDrives, Sig2Reg, then RegOfVecToMem (573).

### What fails [X]
In every row the tool exits 0 with no warning and leaves `llhd`/`cf` ops, which `circt-synth` then rejects ("Dialect `llhd' not found").

| RTL | 1.166.1 | 1.162.0 |
|---|---|---|
| `always @(a or b) y = a & b;` (explicit sensitivity list) | fails | fails |
| same with `always @*` | works | works |
| `for` loop in `always_ff` | fails | fails |
| `for` loop in `always_comb` that writes an outer variable | fails | works (3 cases tried) |
| same loop on an `automatic` local variable | works | not tried |
| `always_latch`, or a latch plus AND clock gate | stays as signal and conditional drive | not tried |
| flop with both async set and async reset | fails | not tried |

Causes:

- Explicit sensitivity list: Moore correctly says the process waits before its first run. The LLHD process therefore starts from "not driven", and `LowerProcesses.cpp:77-163` rejects it because entry and wait reach the merge block with different arguments. [R for the check, I for this being the exact exit taken.] Simulation-accurate semantics block a synthesis reading of the code.
- `always_comb` loops: this looks like a regression between the two releases. Running the LLHD passes again (`--llhd-lower-processes --llhd-unroll-loops --llhd-remove-control-flow`) clears all three cases [X], so it is a pass-ordering or pattern problem and probably a small fix [I].
- `always_ff` loops: a second run does not help [X]. Deseq runs before loop unrolling, so it sees a loop it cannot analyse [R for order, I for cause].
- Deseq returns success when it cannot match; the reason goes only to `LLVM_DEBUG` [R].

### Real designs [X]

| Design | Result |
|---|---|
| Ibex core (24 modules) | 0.74 s, 82 MB. 3 modules have residue: compressed_decoder, id_stage, controller |
| pulp common_cells (81 modules) | 65 clean, 16 with residue, 0 errors. Includes lzc, popcount, onehot, rr_arb_tree, addr_decode |
| NVDLA partition_c (nvdlav1) | Parses in 3.9 s, 541 MB. 177 modules; 63 contain LLHD ops, 3,196 `llhd.process` left |
| NVDLA partition_p | 11.6 s, 761 MB. 545 modules; 114 contain LLHD ops, 686 processes left |
| NVDLA partition_m, partition_a | Elaboration stops: DesignWare `DW02_tree` and `DW_lsd` are missing. Not a CIRCT fault |
| NVDLA full top | The checked-out source has raw `#ifdef` lines and needs its own preprocessing. Not a CIRCT fault |

No memories were inferred in either NVDLA partition. NVDLA uses explicit sensitivity lists heavily (617 multi-line `always @(` blocks in `sdp` alone), so the first row of the previous table matters here.

Note for benchmark choice: NVDLA needs DesignWare replacements for its MAC array. Gemmini was not tried.

Upstream knows of the residue problem: issue #8845 (open) reports it on an OpenTitan FSM.

### Information lost, and where

| Fact | Lost at | Evidence |
|---|---|---|
| Enum types | import; replaced by the base integer | `ImportVerilog/Types.cpp:124-127` [R], fsm.sv [X] |
| `unique`, `unique0`, `priority` | import; ignored | `Statements.cpp:496-498` [R]. `unique case (1'b1)` became a priority mux chain [X] |
| X as don't-care | MooreToCore; X and Z become 0 | `MooreToCore.cpp:1319-1332` [R]. `sel==3 ? 8'hxx : a` became a real mux with 0 [X] |
| Tristate | same; `en ? d : 1'bz` silently became `and(en, d)` | [X] |
| Signedness of values | comb is signless; sign lives in some ops | `docs/Dialects/Comb/RationaleComb.md` [R] |
| Flop enable | kept only as a feedback mux on `seq.firreg` | [X] |
| Sync reset | folded into data logic (`q <= rst ? 1 : d` became an `or`) | [X] |
| Internal net names | names such as `nx` had no `sv.namehint`; register names survive | [X] |

Moore itself still has four-state types, so the X loss is a choice made in MooreToCore. Enum and `unique` never reach Moore, so recovering them needs a changed importer or slang directly.

## 2. Turnaround

`circt-synth` measurements [X]:

| Input | Synth ops | Wall time | Peak memory |
|---|---|---|---|
| 8 x 32-bit multipliers, one module | 29k | 0.41 s | 52 MB |
| 8 x 64-bit, one module | 115k | 1.27 s | 132 MB |
| 8 x 128-bit, one module | 446k | 6.4 s | 463 MB |
| 8 x 128-bit, eight modules | about the same | 3.0 s | 315 MB |
| 80 x 128-bit, 80 modules | 4.46M | 11.5 s | 1.54 GB |
| same, one thread | 4.46M | 48.7 s | 1.20 GB |
| same, with SOP balancing | 7.55M | 18.9 s | 5.2 GB |
| 8 x 128-bit, one module, SOP balancing | not counted | 10.0 s | 2.7 GB |

- About 90k ops/s per thread and 270-350 bytes per op in the 4.5M-op run. The small runs suggested about 1 KB per op; the large run corrects that. These figures cover AIG generation and light clean-up, not mapping.
- Parallelism is per `hw.module`. One large flat module runs on one thread.
- SOP balancing makes memory the limit: roughly 3-6 times more.
- No caching between runs was found. `IncrementalLongestPathAnalysis` is incremental only inside one process. Per-module results would be a natural cache unit, but nothing upstream does this.
- Bytecode load and store of 446k ops: 0.69 s, 10 MB file (26 MB as text).

The gate-level algorithms already leave MLIR. `include/circt/Dialect/Synth/Transforms/CutRewriter.h:69-310` builds a flat `LogicNetwork` with 32-bit literals ("Similar to mockturtle's signal"), then writes results back as ops [R].

## 3. Provenance

Location coverage on Ibex modules, `--mlir-print-debuginfo` [X]. "None" means no file and line on the op.

| Module | Word-level ops: none | Gates: one line | Gates: several | Gates: none |
|---|---|---|---|---|
| ibex_alu | 0 of 336 | 2,668 | 10 | 0 |
| ibex_multdiv_fast | 13 of 177 | 6,125 | 25 | 63 |
| ibex_load_store_unit | 16 of 312 | 1,943 | 15 | 78 |
| ibex_decoder | 182 of 1,268 | 2,733 | 153 | 855 (23%) |

- Default flow: most gates map to one RTL line. In ibex_alu one line accounts for 565 gates, which is the attribution an engineer wants.
- Decoder-style code is the weak case. The source of the missing locations is before synthesis: 14% of its word-level ops already have none (`loc(unknown)`).
- With SOP balancing most gates carry fused locations (2,437 of 3,328 in ibex_alu). The fused set includes input locations (`SOPBalancing.cpp:245-256` [R]), so port declaration lines rise to the top: line 14 became the largest entry with 1,040 gates. Fusing everything keeps the data but weakens attribution.
- ABC through AIGER destroys provenance. All 2,165 gates came back located in `output.aig`, none in the RTL.
- Technology mapping keeps the root op's location, but drops `sv.namehint` and names every cell `mapped` (`TechMapper.cpp:195` TODO [R], [X]).
- The longest-path report gives object names and delay, with per-step history available. In the default ibex_alu run the top path showed only its two end points.
- Which location survives a merge in CSE or StructuralHash was not checked. The `-g` debug-info option was not tested.

## 4. QoR

AIGER from each tool, then the same ABC script (`dch; if -g; strash`). Nodes / levels after ABC [X]. Yosys 0.72, `synth -flatten` up to the abc step, then `aigmap`.

| Design | CIRCT | Yosys | Yosys `-booth` |
|---|---|---|---|
| 32x32 multiply | 4,253 / 35 | 4,417 / 52 | 3,913 / 53 |
| `a*b + c*d + e` | 5,222 / 37 | 4,973 / 61 | 5,220 / 62 |
| 64-bit add | 1,299 / 13 | 548 / 68 | same |
| `(a+b) < c`, 32-bit | 704 / 20 | 431 / 42 | same |
| 64-bit shift right | 1,121 / 10 | 1,118 / 10 | same |

- CIRCT's arithmetic is far faster in levels at similar multiplier area. Its adders cost 1.6-2.4 times the area, because architecture is picked by width alone: under 8 bits ripple, up to 32 Sklansky, above that Kogge-Stone (`lib/Conversion/CombToSynth/CombToSynth.cpp:662-697` [R]).
- `--synthesis-strategy=area` gave the same node and level counts as `timing` on all five designs [X].
- This compares AIG levels, not mapped delay or area. No mapped comparison was made.

### circt-synth pipeline [R]
`lib/Dialect/Synth/Transforms/SynthesisPipeline.cpp`, `tools/circt-synth/circt-synth.cpp`.

- Input is MLIR or AIGER only. Verilog and Liberty need other tools.
- Word level: lower variadic multiply, CombToDatapath, DatapathReduceDelay (timing strategy), DatapathToComb, CombToSynth, mux balancing.
- Bit level: LowerWordToBits, LowerVariadic, StructuralHash, MaximumAndCover, then optional SOP balancing, optional functional reduction, optional external ABC.
- Line 88 is a bug: `balanceOptions{OptimizationStrategyTiming ? 16 : 64}` tests the enum constant instead of the chosen strategy, so the value never changes.
- Line 148: "TODO: Add more balancing and rewriting passes".

| Feature | State |
|---|---|
| Booth, squarer, Dadda-style compressors driven by arrival time | implemented; unit delays |
| SOP balancing | implemented; off by default; FIXME says cut limits are far below ABC's (124) |
| Functional reduction (simulation plus SAT), emits `synth.choice` | implemented; off by default |
| SAT exact synthesis | implemented as a separate pass; not in the pipeline |
| Priority cuts, NPN matching, choice nodes, area flow | implemented (`CutRewriter.cpp:876-954, 1020-1047, 1438-1456`) |
| Required times, area recovery, reselection | absent: one forward pass, then rewrite (1531-1592) |
| Multi-output cells | rejected (1368-1377) |
| AIG rewriting, refactoring, resubstitution | not found |
| Buffering, sizing, retiming, register mapping | not found |
| ABC | external program through AIGER files |
| Yosys | no integration; only an option that leaves compressors as adds |

`comb.icmp` with wildcard predicates cannot be lowered: both `d ==? 4'b1?0?` and `d ==? m` import as `comb.icmp weq`, which `circt-synth` then rejects. This stopped ibex_cs_registers [X]; the switch in `CombToSynth.cpp:1760` has no case for `weq`/`wne` [R].

### Process awareness [R unless marked]
- Mapping cost is area plus `intrinsic + sensitivity` per arc (`TechMapper.cpp:313`): a fixed pin-to-pin delay. `input_caps` is stored but unused (235). No slew, load, wire or corner model.
- Only single-output, 1-bit combinational cells map (51-70, 279-286).
- Longest-path analysis uses unit delays.
- Liberty import (`lib/Conversion/ImportLiberty/ImportLiberty.cpp`) keeps pins and NLDM tables. It drops cell area, `ff`/`latch` groups and leakage (`lowerCell`, 1089-1149).
- Nothing converts imported NLDM into the `synth.mapping_cost` that the mapper needs. An imported library left the logic unmapped with exit code 0 [X].
- A DFF cell with `function : "IQ"` stops the import [X]. Setup and hold arcs should also fail, because all four delay and transition tables are required (922-948); this was not run.
- Upstream issue #11143 (open) lists the same gaps for OpenROAD-flow-scripts: Liberty coverage, state cells, sequential mapping, SRAM mapping, area-flow reselection, supergates, multi-output cells, buffering and an STA loop.

## 5. What each dialect carries [R]

| Dialect | Carries | Missing for synthesis |
|---|---|---|
| hw | modules, instances, structs, arrays, an enum type | the SV path does not use the enum type |
| comb | word-level arithmetic, variadic and/or/xor/add/mul, `bin` two-state flag | value signedness, don't-care, one-hot or parallel select |
| seq | clock type, `compreg`, `compreg.ce`, `firreg` (sync or async reset, preset), `clock_gate` with test enable, `clock_mux`, `firmem` with latency, mask and read/write collision behaviour | latch op; enable on `firreg` |
| datapath | `compress`, `partial_product`, `pos_partial_product` as generators | carry-save is a convention, not a type |
| synth | AIG, XOR, majority, mux, dot, one-hot and gamble gates with input inversion; `choice`; may stay word-level and variadic | flops, latches, clock gates, cells |
| moore | SV types including four-state | enums, `unique` |
| llhd | processes, signals, drives, time | n/a (simulation semantics) |
| sv | emission-level SV, including case qualifiers and `constantX` | not produced by the SV import path |
| fsm | machine, state, transition | extraction (`CoreToFSM`) exists but is not in circt-synth; needs one clock, constant resets, no instances |
| pipeline, arc, ltl, verif | scheduled pipelines; simulation; temporal properties; contracts, LEC and BMC ops | not used by synthesis |

Two details worth noting:

- Signed multiply is recognised by matching the sign-extension pattern (`DatapathToComb.cpp:42-66`). Mixed-sign Booth is unsupported.
- "No unsigned wrap" is a discardable attribute, `comb.nuw`. One datapath rewrite depends on it, and circt-synth never runs the pass that sets it.

Upstream issue #11623 (RFC, 2026-11-18) proposes inferring memories and MACs from plain RTL, handing them to generators and checking with LEC. That is close to our recovery-pass idea.

## 6. Verification

- `circt-lec` is combinational; the seq dialect is not registered, so registers must be cut first (`tools/circt-lec/circt-lec.cpp:233-256, 384-397` [R], [X]). Port types must match exactly.
- It builds one SMT problem for Z3, with no name matching or SAT sweeping.
- 64-bit adder proved in 0.8 s and 64-bit shifter in 0.3 s against their synthesized versions. `a*b + c*d + e` at 16 bits did not finish in 60 s [X].
- `circt-bmc` takes one clock, no async reset and no non-trivial initial values (`ExternalizeRegisters.cpp:87, 100, 216, 242` [R]).
- Useful for checking small rewrites. Not enough for whole-design or multiplier equivalence.

## 7. Build on CIRCT or not

**For**
- slang import, word-level ops, datapath generators, `seq.firmem` and the clock type.
- A location on every op, per-module threading, bytecode, pass tooling and test infrastructure.
- Active: at least 100 commits in the last month. Python bindings include Synth.

**Against**
- C++ against a pinned in-tree LLVM, which moved about 12 times in six months. The unpacked release is 729 MB. LLVM build time was not measured.
- The 1.162 to 1.166 change on `always_comb` loops shows what tracking upstream costs.
- No Rust bindings in the tree. Rust would go through the C API [M: the melior crate does this for MLIR]. Datapath has no C API header.
- Synth depends heavily on one author: 45 commits in 2026 against 17 for the next.
- Gate-level work needs a flat network outside MLIR in any case.

**Options**

| Option | Assessment |
|---|---|
| A. Build on CIRCT fully | Quickest demo. We inherit the LLHD path and must change the importer to keep enum, `unique` and X |
| B. Own IR, slang front end, CIRCT as an exchange format and reference | Recommended. Most control over the facts that matter; the cost is writing our own elaboration-to-IR lowering |
| C. Own IR, importing from Moore (`--ir-moore`) | Saves slang integration work, but enum and `unique` are already gone, and it keeps the LLVM dependency |

What would change this recommendation: a team already fluent in MLIR, or upstream accepting enum, `unique` and X preservation plus loud failure in the import path.

## 8. Lessons for our IR

1. Lower processes with synthesis semantics directly. Do not go through a simulation-accurate process model.
2. Fail loudly. Any construct not lowered is an error with a source line.
3. Make registers first-class with clock, enable, sync and async reset, set and init, plus latch and clock-gate ops. Keep sync reset and enable separate from data logic until mapping.
4. Keep enum types, and represent `unique` as a parallel-select op. Represent X as an explicit don't-care value. Record each as an assumption, so equivalence checking can use it.
5. Put sign and range facts in types or required fields, not in attributes that a pass may drop.
6. Keep arithmetic as word-level operators with generator choices, and give carry-save its own type. Choose adder architecture by timing and area, not width.
7. Provenance: store one primary origin plus a set of contributors. A single fused set blurs attribution. Every pass, including any ABC exchange, must return a map from new nodes to old ones.
8. Keep net and cell names through mapping.
9. Use two levels: a word-level semantic IR and a flat, index-based gate network. CIRCT ended up with both.
10. Hash each module's input and cache its result. Allow threading inside a module as well as across modules.
11. Keep choice nodes (`synth.choice`) in the gate network from the start.
12. Make cells, NLDM tables and load part of the mapper's cost from the start.

## 9. Side notes

- UPF: none found, apart from a FIRRTL example. SDC: no import found.
- Scan/DFT: only the test-enable input on `seq.clock_gate`. ECO: nothing found.

## 10. Not verified

- QoR after technology mapping, on a real library, or on whole designs.
- Gemmini. NVDLA past import. The full NVDLA top.
- Behaviour above 7.5M synth ops, or on one flat module above 446k.
- LLVM/CIRCT build time.
- Whether the clone's head still has the `always_comb` loop failure. The pass order there is the same, but only the 1.166.1 binary was run.
- Setup and hold arc rejection in Liberty import (read, not run).
- Why locations are missing on Ibex decoder ops.
