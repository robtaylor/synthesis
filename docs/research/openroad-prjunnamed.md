# OpenROAD `syn` and prjunnamed: prior art for a new synthesis tool

Date: 2026-12-28.

Goal assumed here: a process-aware synthesizer inside an open-source-based flow that gives RTL engineers feedback. The first priorities are turnaround time, SystemVerilog coverage, tracing gates back to RTL lines, and correlation with results after placement.

Sources, all read-only:

- OpenROAD at 56145ea479 (shallow, sparse clone). Paths starting `openroad/` are relative to that repo root.
- prjunnamed at 28af155474 (`prjunnamed-codeberg`, one commit visible). Paths starting `netlist/`, `generic/`, `siliconblue/`, `pattern/`, `cli/`, `rfcs/` are relative to it.
- sv-elab at 906dd8b. Paths are marked "sv-elab".
- OpenROAD-flow-scripts (ORFS) default branch, fetched through `gh`. Paths starting `flow/` are relative to it.
- Public GitHub issues and PRs.

Evidence tags:

- [R] I read the code or document that settles it.
- [G] Stated in a GitHub issue, PR or API result. I didn't reproduce it.
- [S] Based on text search over the named paths, with no full read.
- [I] My inference or judgement.
- [M] From memory.

I built nothing and ran nothing. Every QoR and runtime number here is someone else's.

## 1. Verdict

`openroad/syn` contains two things that need separate answers.

The working flow, built on the `ir` graph, is flat, area-only and blind to constraints. It throws away source locations at elaboration, and it has open silent-miscompile bugs. I wouldn't extend it. Its fast flow and clean ORFS hook make it a useful baseline.

L-IR (`openroad/syn/src/lir`) is a data model with goals close to ours. It's two months old, and has no importer, no passes and no memories.

I recommend a separate synthesizer that plugs into ORFS at the netlist boundary first and links OpenSTA and OpenROAD's estimators later. Reuse slang and sv-elab for the front end. Talk to L-IR's authors before we freeze our own IR. Sections 7 and 9 give the reasoning. [I]

## 2. `openroad/syn`: the working flow

### 2.1 Origin and status

- Developed by Martin Povišer of Precision Innovations. The README says the IR design "derives from the prjunnamed project". `openroad/syn/README.md`, `openroad/syn/doc/ir.md:3` [R]
- First commit 2026-03-26. Main PR #10473 merged 2026-05-22. [G]
- Not the default. ORFS `SYNTH_USE_SYN` is 0, which selects Yosys (`flow/scripts/variables.yaml:190`). A code search finds nine design configs that set it. [R, S]

### 2.2 Flow

`openroad/syn/src/synthesis.tcl`, proc `synthesize` [R]:

1. `bitblast false` (everything except arithmetic)
2. `liveness_opt`
3. ABC round trip `&ps; &st; &fraig`
4. `bitblast true` (arithmetic)
5. `opt` (constant folding)
6. `check_combinational_loops`
7. ABC round trip with `&dc2` passes and `&if -g -K 6`
8. `map_sequentials`
9. `map_combinationals`
10. `gate_fuse_opt`
11. `export_to_odb`

The only options are `-reduce_name_loss`, which skips both ABC steps, and `-naming_threshold`.

### 2.3 Elaboration: what is preserved

Built on slang plus sv-elab, through `openroad/syn/src/elab/driver.cc` and `backend_builder.cc`. Lost at this boundary [R]:

- All attributes and source locations. The `transfer_attrs` functions are empty, `backend_builder.cc:774-784`.
- `case`/`if` structure. The build defines `SLANG_MUX_LOWERING`, so they become mux trees (`openroad/syn/src/elab/BUILD`). Parallel-case information is unused in that mode (sv-elab `src/statements.h:324-325`).
- Hierarchy. Instances of non-blackbox modules are unsupported, `:501-508`.
- Memories. They raise an error, `:741-771`. ORFS passes `--no-implicit-memories`.
- Initial values. `set_initialization` is an empty stub, `:522-524`.
- Blackbox instance names and parameters, `:692-695`.

Async set plus reset (`:673`), dual-edge flops (`:687`) and non-constant async load (`:603`, `:645`) are errors.

### 2.4 `ir` data model

`openroad/syn/doc/ir.md` and `openroad/syn/src/ir` [R]:

- One flat `Graph`. A `Net` is a 32-bit index, and an instance's outputs are the net indices it occupies.
- Nets 0, 1 and 2 are constant zero, one and undef.
- A `Bundle` is any list of nets, so slices and concatenations cost nothing.
- 16-byte table slots. One-bit cells are inline, wider cells on the heap.
- Cells: bitwise ops, `Mux`, `Adc`, comparisons, shifts with a stride, `Mul`, division and modulo forms, `Dff`, `LoopBreaker`, `Name`, `Target`, `Other`.
- `Dff` holds clock, async clear, sync reset, enable and init value. No latch cell, no memory cell.
- `Name` cells carry net names. A "tentative" name doesn't keep logic alive.
- Undef has refinement semantics. `Graph::replace` takes `Full`, `Refinement` or `TwoValued` equivalence and can check a rewrite with a SAT solver. The check runs only when debug level `eqsan` is on. `openroad/syn/src/ir/Graph.h:163-181`, `Graph.cc:204-260`

### 2.5 Passes

| Pass | Algorithm | What it doesn't do |
|---|---|---|
| `flow/bitblast.cc` | Two-level AND rewriting with hashing (:75-242). Ripple adder up to 4 bits, otherwise Han-Carlson (:282-351). Multiplier with greedy Wallace 3:2 reduction (:563-675). | No Booth, no arrival-aware compression, no architecture choice, no divider (:731-739) |
| `flow/constant_fold.cc` | Fixpoint combinational folding, plus stuck registers (:560-641) | |
| `flow/liveness.cc` | 4-valued reachability from undefined register state (:332-400) | |
| `flow/abc.cc` | Whole graph to GIA. Everything else is a boundary. | Undef becomes 0 (:102), so don't-cares are lost. No arrival times or boxes. |
| `flow/sequential_mapper.cc` | Smallest cell per clock polarity, clear and set class (:28-34, :116-126) | Rejects cells with extra pins (:292-308), so no enable, scan or multibit flops |
| `flow/combinational_mapper.cc` | 6-input priority cuts, NPN matching, 4 area-flow rounds then 3 exact-area rounds (:987-997) | No delay, load, slew or slack. Skips multi-output cells, so no full adders (`target_index.cc:217`). |
| `flow/opt_gatefusion.cc` | Peephole merge of single-fanout gates, accepted only if area falls | No XOR (:251) |

All rows [R], paths under `openroad/syn/src/`.

One suspected bug: the sequential mapper never reads `Dff::enable()`, `reset()` or the init value. sv-elab emits a real enable for `@(posedge clk iff en)`, so that enable looks as if it's silently dropped. I haven't run it. [I]

### 2.6 `acd_resynth`

The one timing-driven piece. [R]

- Runs on the mapped ODB netlist, over every gate output with negative slack. `openroad/syn/src/flow/acd_resynth.cc:262-273`
- Enumerates cuts of up to 6 leaves by default and decomposes the function (Ashenhurst-Curtis) under STA budgets.
- Uses Liberty delay tables with one fixed input slew (`:138-144`) and pin capacitance loads (`acd_timing.cc:103-200`). I found no wire load. [S]
- Reports only, unless `-apply` is given. `synthesize` doesn't call it. PR #10906 calls it an undocumented developer command until SDC propagation exists. [G]
- New gates are named `remap` and get no source property (`acd_resynth.cc:418-436`).

### 2.7 Use of Liberty, STA, placement and wires

`synthesize` uses Liberty for function, area and dont_use only. ORFS reads the SDC after `synthesize` returns, then runs `repair_design -pre_placement` (`flow/scripts/synth_syn.tcl`). Netlist structure is therefore fixed before any constraint is known. [R]

### 2.8 Correctness and maturity

There are unit tests for each pass, but few Tcl tests. Open issues that produce a wrong netlist without stopping [G; the first two causes also R]:

- #12277: division and modulo by a variable are dropped with a warning, exit status 0.
- #12316, #12730: writes to a variable part-select are wrong.
- #12405: a node that is constant 0 over its cut can map to a tie-high cell.
- #12731: buses on Liberty macros are bit-reversed.

Two fixes are in open PRs (#12965, #13074).

## 3. L-IR

Design document: `openroad/syn/doc/LirDataModel.md`. Code: `openroad/syn/src/lir`. Main author by commits: Alessandro Tempia Calvino. First PR #12066, merged 2026-11-07, with work through 2026-12-28. [R, G]

### 3.1 What it is

- Hierarchical and word-level, meant to run from RTL to mapped cells in one container.
- Object = value = net. Each object is a 16-byte record. `Module.h:74-88`
- 53 ops with explicit wiring objects (`kSlice`, `kConcat`, `kZext`) and signedness in the opcode. `Op.h:37-137`
- Memory ops are reserved, not implemented. `Op.h:65-69`, `ModuleBuilder.h:296`
- Registers are an output/input pair that survives mapping. Pins cover enable, sync and async set/reset, async load and scan.
- `OpSpec` describes a merged datapath as a signed, shifted sum of products ending in add, less-than or equality. `OperatorSpec.h:62-102` Implementations are cached modules keyed by spec and architecture, so changing architecture is one instance swap.
- `SourceLoc` is one file and one line per object, stored sparsely. `SourceLoc.h:4-56` A merged object can't keep several origins there.
- An edit observer reports renames, replacements and removals.
- Module-level parallelism is designed in, with rules that keep results independent of thread order.
- Constraints stay in OpenSTA. Placement and parasitics are out of scope.

All [R].

### 3.2 What it lacks

- Importer, passes and exporter. Only its own directory and tests reference it. [S] PR #12066 says nothing links it. [G]
- Recorded semantic facts. I searched code and doc for one-hot, FSM, enum, range, exclusivity, known bits, full_case and parallel_case. The only relevant hits are the one-hot select on `kPmux` and paired `en`/`!en` terms in `DatapathTerm`. [S]
- A separate designer's don't-care. `x` covers both unknown and don't-care, and passes refine it only when opted in. `Op.h:17-21` [R]
- Independence from OpenSTA types. `LibCellTable.h` holds `sta::LibertyCell*`. [R]

## 4. prjunnamed

An end-to-end FPGA flow, described by its README as early research. Dual licensed 0BSD / Apache-2.0. [R]

### 4.1 Netlist IR

- A flat "sea of cells". Hierarchy survives only as scope metadata. `netlist/src/design.rs:19-39`
- Fine cells are 16 bytes inline, coarse cells are boxed. `netlist/src/cell.rs:28-55`
- Cell set, `netlist/src/cell.rs:67-189`: logic, `Adc`, `Aig` with invertible inputs, comparisons, strided shifts, multiply, division, `Match`, `Assign`, `Dff`, `Memory`, `IoBuf`, `Target`, `Other`, `Debug`.
- `Match` and `Assign` keep the RTL's `case` and partial-assignment structure. A later pass lowers them with decision-tree heuristics. `netlist/src/cell/decision.rs`, `generic/src/decision.rs:1-11`
- One `Memory` cell holds depth, width, init and all ports. Each synchronous read port states its relation to each write port: undefined, read-before-write or transparent. `netlist/src/cell/memory.rs:21-130`
- One flip-flop cell covers clear, async load, sync reset, enable and init. RFC 0109 rejects separate latch cells. `netlist/src/cell/flip_flop.rs`, `rfcs/0109-latch.md`

All [R].

### 4.2 Provenance

This is its best idea for our goal. Metadata holds source ranges with line and column, scopes, identifiers and attributes (`netlist/src/metadata.rs`). A set can hold several origins. The pattern macro attaches the metadata of every matched cell to the result automatically (`pattern/src/lib.rs`), and hash-consing merges it (`netlist/src/rewrite.rs:109-113`). Rule authors don't have to remember it. `EnumEncoding` and `MemoryKind` are listed as "to be added" (`metadata.rs:78-80`). [R]

### 4.3 Undef and checking

Undef may be refined to any value, never the reverse. `Design::verify` encodes each value as two bit vectors and asks an SMT solver whether each change refines the old design. `netlist/src/smt.rs:196-207`, `netlist/src/design.rs:377` It runs when the `verify` feature is on, which `generic/Cargo.toml:18` marks "for tests only". Division, memories and target cells aren't encoded (`smt.rs:502-507`, `:573`, `:575`). [R]

### 4.4 Rewriting

`netlist_match!` and `netlist_replace!` give typed structural patterns with guards (`generic/src/simplify.rs:4-144`). `Rewriter` runs several rule sets in one topological pass with hash-consing. [R]

### 4.5 Targets, and what is FPGA-specific

- The `Target` trait has prototypes, validate, import, export and synthesize. `netlist/src/target.rs:14-41` The only target is iCE40, with its flow in `siliconblue/src/lib.rs:708-729`. [R]
- LUT mapping is greedy merging by depth, limited to 4 inputs. `siliconblue/src/lib.rs:818` onward [R]
- `IoBuf`, the `lut` crate, target cells and prjcombine are FPGA-specific. The core cells, undef rules, pattern DSL and memory model aren't. [I]
- No timing or area model turned up in a search for Liberty, slack, arrival, delay and area. [S]
- No HDL front end. Input is its own text format or Yosys JSON. `cli/src/main.rs:42-54` [R]

## 5. How the designs relate

| Topic | prjunnamed | syn `ir` | L-IR |
|---|---|---|---|
| Descent | original | C++ derivative of prjunnamed | new design, same project as syn |
| Hierarchy | scope metadata only | none | real modules and instances |
| Slices, concatenation | free in the value | free in the bundle | explicit objects |
| `case` structure | `Match`/`Assign` | mux trees | parallel, binary and demux muxes |
| Memories | full cell | none | reserved ops |
| Registers | one cell | one cell, no async load | pair, latch/scan/async load |
| Undef | refinable | refinable, lost in ABC | opaque unless opted in |
| Datapath | `Adc`, `Mul` | `Adc`, `Mul` | sum-of-products spec with cached architectures |
| Source location | many ranges, merged automatically | none | one file and line |
| Rewrite check | SMT | SAT, debug only | structural checks only |

## 6. rsz, rmp, cut and est

### 6.1 Buffering and sizing

- `Rebuffer.cc` propagates candidate solutions from sinks to driver on a routing tree, trading slack against capacitance. That's van Ginneken-style dynamic programming ([I] for the name). It uses per-layer wire RC and then recovers area. `openroad/rsz/src/Rebuffer.cc:1785-1915`, `:2232`, `:2546` [R in part]
- `repair_timing` applies moves on violating paths: unbuffer, VT swap, size up, pin swap, buffer, clone, split load. The `PARALLEL_EVAL` policy estimates moves on worker threads, commits a batch and undoes a bad one. `openroad/rsz/README.md` [R]
- `GlobalSizingPolicy` does Lagrangian-relaxation sizing and VT assignment. `openroad/rsz/src/policy/GlobalSizingPolicy.hh:14-24` [R, header only]
- `repair_design -pre_placement` buffers by gain and sizes drivers before placement exists. `openroad/rsz/src/RepairDesign.cc:297-307`, `:820` onward [R]

### 6.2 Arithmetic swapping

`replace_arith_modules` finds arithmetic modules on the worst paths and swaps in a prebuilt variant: Han-Carlson, Kogge-Stone, Brent-Kung or Sklansky adders, Booth or base multipliers. `openroad/rsz/src/ConcreteSwapArithModules.cc:96-300`, `openroad/rsz/README.md:825` onward [R]

It needs a hierarchical netlist with wrapped operators. It recognises them by an `implements_operator` property or by the name prefixes `ALU_` and `MACC_` (`:228-254`). `dbReadVerilog.cc:446-456` reads that property from a Verilog attribute, so our netlist can feed this pass. `syn` can't, because it flattens. [R; the last two points are I]

### 6.3 Restructuring

- `restructure` writes a cone to BLIF, runs several ABC scripts and reads one back. Delay mode takes one endpoint and uses only the fourth script. `openroad/rmp/src/Restructure.cpp:297-302`, `:364-368`
- `resynth` extracts the negative-slack cone and runs ABC mapping in memory. The delay target is a constant 1.0, so slack selects the cone but doesn't steer the mapping. `openroad/rmp/src/delay_optimization_strategy.cpp:122-140`
- `resynth_annealing` and `resynth_genetic` search over ABC scripts and score each with real STA, using ODB undo between trials. `openroad/rmp/src/slack_tuning_strategy.cpp:110-141`
- `cut` converts OpenSTA Liberty tables into ABC's library for one corner, one timing arc per input pin. `openroad/cut/src/abc_library_factory.cpp:361-380`, `:412-419`

All [R].

### 6.4 Connection to synthesis

These tools all start from gates, after the word-level choices are gone. The useful link runs the other way: placement-based slack and wire RC should reach the word-level design, so the synthesizer can pick another adder or mux structure. That needs a stable map from each gate to its operator and RTL line. [I]

## 7. Integration: external tool versus extending `syn`

### 7.1 Hooks that exist today

| Need | Hook | Evidence |
|---|---|---|
| Insert a netlist | `SYNTH_NETLIST_FILES` skips Yosys and copies the given Verilog to `1_2_yosys.v`. The flow continues unchanged. | `flow/scripts/synth_preamble.tcl:17-34`, `variables.yaml:426` [R] |
| Replace the synthesis stage | `SYNTH_USE_SYN` swaps the make rule that produces `1_synth.odb`. Everything later reads only that file and its SDC. A third engine could copy this pattern. | `flow/Makefile:509-513`, `:535` [R] |
| Replace the Yosys script | `SYNTH_SCRIPT` names the script the synth step runs. | `flow/Makefile:359` [R] |
| Tcl before and after | `PRE_SYNTH_TCL`, `POST_SYNTH_TCL` | `flow/scripts/synth_odb.tcl` [R] |
| SDC | Read by OpenSTA after the netlist loads. Register names must match it. mock-alu failed under `syn` for this reason. | `synth_odb.tcl`, `synth_syn.tcl` [R], ORFS PR #4363 [G] |
| Liberty | Platform `.lib` files, listed in `LIB_FILES`, plus `DONT_USE_CELLS`. | `flow/Makefile:510-512`, `synth_syn.tcl` [R] |
| Partitioned synthesis | `SYNTH_CHECKPOINT` lets separate runs handle separate kept modules. | `flow/scripts/synth.tcl:131-143` [R] |
| Swap one module | `link_hier_module` and `replace_hier_module` put a new module into a loaded hierarchical design. | `openroad/README.md:102-119` [R] |

One caution: ORFS global placement removes existing buffers first (`flow/scripts/global_place_skip_io.tcl:10`), and floorplan runs its own tie, arithmetic and timing repair. So a synthesizer's own buffering mostly disappears, and QoR should be compared after placement. [R; the conclusion is I]

### 7.2 Source provenance through OpenROAD

- OpenROAD's Verilog reader accepts a `src` attribute on each instance. It stores the full string, plus a file ID and line, as ODB properties. `openroad/dbSta/src/dbReadVerilog.cc:357-400`, `:619-624` [R]
- STA can query it as an instance property, `openroad/dbSta/src/dbSta.cc:391-418`. The web GUI shows it as "Source" (`openroad/web/src/dbDescriptors.cpp:85-104`, default branch). [R]
- A comment there says Yosys writes it on sequential instances. So combinational gates usually have none. [R; the second sentence is I]
- The reader's pattern expects one location (`:206`). The raw string is kept, so several joined origins survive as text but the file and line fields may be wrong. [I]
- ORFS strips `src` when `SYNTH_REPEATABLE_BUILD` is set. `flow/scripts/synth.tcl:369-375` [R]
- `link_hier_module` doesn't record sources for the new module. `dbReadVerilog.cc:235-247` [R] That affects incremental swaps.
- I found no code in `rsz`, `rmp` or `cut` that copies `src` to new or restructured gates. [S]

An external tool that writes `src` on every gate gets gate-to-RTL reporting in OpenROAD at once. The native `syn` flow gives nothing here today. [I]

### 7.3 Comparison against the priorities

| Priority | Extend `syn` | External tool |
|---|---|---|
| Runtime | Fast already: cva6 `synthesize` took 73 s, but `repair_design -pre_placement` was still running after 10 minutes. ethmac ran about 90% slower than Yosys, aes up to 68% faster. No threading in the flow code [S]. PR #4363 (closed) [G] | We choose. File transfer costs little next to placement. [I] |
| Incremental turnaround | None. Every run flattens and restarts. L-IR is designed for it. | Cache per module from the start, then swap modules through the hooks above. [I] |
| SystemVerilog coverage | slang plus sv-elab. sv-elab lists Black Parrot, CV32E40P, Ibex, OpenTitan and more as parsed. syn's adapter is the weak part. riscv32i and mock-cpu failed on strict slang checks. [R, G] | Same front end with a better adapter: sv-elab's builder interface lets another backend receive locations, attributes and memories. [I] |
| Provenance | Empty stubs. L-IR allows one line per object. | Full control, and OpenROAD already reads the result. [I] |
| Correlation after placement | 10 of 14 designs passed the synthesis gates, 5 of 14 passed the full flow, with timing misses from CTS onward. ORFS PR #4365, July 2026. [G] | Has to be earned. Can use `est` and placement slack through Tcl or by linking OpenROAD. [I] |

### 7.4 Suggested path

1. Verilog out through `SYNTH_NETLIST_FILES`, with `src` on every gate, `implements_operator` on operator modules, and register names that match Yosys conventions so existing SDC files work.
2. Our own make rule beside `SYNTH_USE_SYN`, writing `1_synth.odb`.
3. A feedback command: run a coarse placement, read per-instance slack and wire estimates, map them back to operators and RTL lines, and resynthesize only the affected modules.
4. Link OpenSTA in process when file exchange becomes the bottleneck.

All [I].

## 8. Licence, governance and side notes

This is engineering input, not legal advice.

- OpenROAD is BSD-3-Clause, sv-elab ISC, slang MIT. ABC has a permissive university licence. [R, G]
- OpenSTA is GPL-3.0, with a commercial licence from Parallax Software. [G] Using it inside an open-source flow is unproblematic. Distributing a binary that links it brings GPL terms. A process boundary or a narrow timer interface keeps the choice open. [I]
- sv-elab forbids LLM-generated code in pull requests. If we write code with AI help, front-end fixes need hand-written patches or a fork. sv-elab `README.md`, "AI policy" [R]
- `syn` has its own code-owner team. Since the November rename, Tempia Calvino made 33 of 65 commits there and Povišer 5. Work has moved toward L-IR. [G; the reading is I]
- UPF, scan and clock gating: `syn` has none. Separate `upf`, `dft` and `cgt` modules work on the mapped netlist, by their READMEs. [S, R]
- Retiming: none in `syn`. ORFS has an experimental Yosys option that ignores SDC. `variables.yaml:442-463` [R]
- Equivalence: ORFS can run kepler-formal on netlists. In July its SystemVerilog front end couldn't read even gcd. PR #4363 [G]

## 9. Build or extend

### 9.1 Judgement

Extending the working `syn` flow means replacing its IR, adapter, mappers and arithmetic generator to get hierarchy, provenance and constraints. Little would remain. [I]

Building on L-IR is credible. It has compact storage, deterministic parallel edits, registers that survive mapping and swappable datapaths. Against it: a design we don't control that changes weekly, no memories, one source line per object, no place for semantic facts, and OpenSTA types in the core. [I]

An external tool fits the goal best. The ORFS boundary is simple, OpenROAD already consumes source attributes, and the two things we need most (provenance and fast incremental runs) have to be designed into the IR. [I]

What would change my mind: L-IR's authors agreeing to multi-origin provenance, a facts table, a separate don't-care and memory semantics. Asking costs little.

### 9.2 Ideas to adopt

From prjunnamed: `Match`/`Assign`, the memory cell, one register cell, refinement semantics with solver-checked rewrites in CI, the pattern DSL with automatic metadata merging, and a text IR.

From L-IR: register pairs, datapath specs with cached implementations, real hierarchy with one owner thread per module, the edit observer, register name templates, and a well-formedness checker with fuzz tests.

From `syn`: tentative names, register liveness, and ACD resynthesis with STA budgets.

From rsz and rmp: estimate, commit in batches and undo; pre-placement gain buffering; real STA as the judge.

### 9.3 Lessons for our IR

1. Provenance is a set of source ranges on every object, merged by the rewrite engine itself. `syn` lost it through an optional callback left empty.
2. Keep RTL facts as data: exclusivity, one-hot, enum and FSM encoding, value ranges. Record whether each is declared, proven or assumed.
3. Separate "unknown" from "don't-care".
4. Keep hierarchy, and make the module the unit of caching and parallel work.
5. Leave adder, multiplier and mux structure open past elaboration. Choose it with arrival times and wire estimates, and keep the gate-to-operator link so placement can change the choice.
6. Model memories from the start. NVDLA and Gemmini both depend on them. [M]
7. An unsupported construct must stop the run.
8. Keep process data (corners, wire RC, VT classes) behind a query interface outside the IR.

### 9.4 Benchmarks

ORFS already has configs for cva6, ibex, black_parrot, swerv_wrapper, coralnpu, tinyRocket and mempool_group, with Yosys baselines. [G] They're the quickest way to compare after placement. I saw no NVDLA or Gemmini directory in `flow/designs/src`, `asap7`, `nangate45` or `sky130hd`, so those need new configs and memory macros. [R for the listing]

## 10. Not verified

- All runtime and QoR numbers. The ORFS figures are from July 2026, before the autumn changes.
- The suspected loss of `iff` clock enables.
- `rsz` internals beyond the parts cited, and `dft`, `cgt` and `upf` beyond their READMEs.
- L-IR's thread-safety and determinism claims. I didn't run its tests.
- That a netlist with `src` on every gate keeps it through placement. I read the reader, and only searched the optimizers.
- `SYNTH_NETLIST_FILES` with an external tool's output.
- Whether sv-elab handles NVDLA, or the SystemVerilog that Gemmini's generator emits.
- Whether L-IR will replace `ir`, and when.
