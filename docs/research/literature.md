# Literature and design survey: RTL synthesis IR and techniques

Date: 2026-12-28. **Goal used for ranking:** a synthesis tool inside an open-source-based flow that
gives RTL engineers feedback. It needs strong QoR on datapath-heavy designs (systolic and MAC arrays,
floating-point and vector units) at fast turnaround, plus incremental synthesis, provenance through
optimization, and suggestions for RTL changes. Commercial results are reference points only.

## How to read this

Reading level, per item:

- **[R]** read the main sections, including results
- **[P]** read parts: abstract plus the results or passages used here
- **[A]** abstract only
- **[S]** search-result summary or vendor page only; not checked against the paper
- **[M]** from memory, not checked in this survey

Trust: **high** = industrial or commercial baseline and credible method; **medium** = commercial
baseline on small, author-chosen designs, or a strong result on academic baselines; **low** = weak
baseline, tiny designs, or vendor claim. We reproduced nothing. Gains over Yosys/ABC may already be
standard in commercial tools; for this goal they still count, if our starting point is that weak.

## 0. The size of the gap

| Evidence | Finding | Level, trust |
|---|---|---|
| ForgeEDA <https://arxiv.org/pdf/2505.02016> | Yosys vs Design Compiler `compile_ultra`, 16 designs: 1.20x delay, 1.77x area. 4 of 20 failed in the Verilog parser | P, medium (timed with ABC `stime`) |
| Basilisk <https://arxiv.org/pdf/2405.04257> | Tuned Yosys, 1.1 MGE Linux-capable SoC, 130 nm: area and critical path "within 50 %" of a commercial flow. Reasons given: timing-aware synthesis, elaboration tied to optimization, pre-optimized blocks, backend awareness | P, high for that node |
| Tardigrade launch post (July 2026) <https://www.zeroasic.com/blog/tardigrade_launch> | Claims 1 GHz commercial vs 200 MHz with open tools on a complex core. ASAP7 vs stock Yosys: PicoRV32 314 to 1280 MHz, BlackParrot 168 to 870 MHz, "TPU" 571 to 1575 MHz | S, low: vendor claim, stock Yosys flow. Not open source, but "open to discussing" source access |

Reading (our inference): the first gap is timing-driven synthesis plus datapath generators.

## 1. Word-level and datapath synthesis

### 1.1 What a commercial datapath flow does

**Zimmermann (Synopsys), "Datapath Synthesis for Standard-Cell Design", ARITH 2009**
<https://iis-people.ee.ethz.ch/~zimmi/publications/datapath_synthesis.pdf> [R], high as a description
(no benchmark numbers). The nearest thing to a public specification:

- Extract the **largest possible clusters** of connected add, multiply, compare, shift and select
  operations. The generic primitive is a **sum of products (SOP)**.
- Every extracted operation, including shifters and selectors, accepts **carry-save inputs and
  outputs**. Representation is chosen per value: binary (area), carry-save (delay), partial-product.
- CSE sharing **and unsharing**, sharing of mutually exclusive operations, A\*B+A\*C to A\*(B+C).
- Baugh-Wooley, radix-4/8 Booth, CSD constants, squarers, carry-save multiplicands. Compressor tree
  driven by arrival times and pin delays. Prefix adder fitted to **bit-level arrival and required times**.
- Pipeline registers at a block's boundary are retimed into it.
- **Carry-save registers** are supported, but "currently pose problems in formal verification".
- Glitching can reach 60% of datapath dynamic power (non-Booth multipliers 10-30%, radix-4 Booth
  15-60%, radix-8 40-70%).

### 1.2 Operator merging across logic

**Verma, Brisk, Ienne, IEEE TCAD 27(10), 2008**
<https://www.epfl.ch/labs/lap/wp-content/uploads/2018/05/VermaOct08_DataFlowTransformationsToMaximiseTheUseOfCarrySaveReresentationInArithmeticCircuits_TCAD.pdf> [P]:
moves muxes, shifts and bitwise logic from between adders so they fuse into one compressor tree. Up to 46%
shorter critical path and 10-20% less area vs Design Compiler with DesignWare, 0.18 um, about nine
kernels. It only **matched** existing optimizers on pure arithmetic; gains came where logic sits between
operators. No code found. Medium.

### 1.3 Prefix adders

| Work | Result and baseline | Code | Level, trust |
|---|---|---|---|
| PrefixRL <https://arxiv.org/abs/2205.07000> | 16.0% (32b), 30.2% (64b) less area at equal delay vs academic baselines; also beats commercial-tool adders. Blog: 25% vs an EDA tool, nearly 13,000 AI-designed instances in one GPU, over 32,000 GPU hours for 64b <https://developer.nvidia.com/blog/designing-arithmetic-circuits-with-deep-reinforcement-learning/> | none found | P (blog S), medium-high |
| ArithmeticTree <https://arxiv.org/abs/2405.06758> | up to 26% delay, 30% size vs PrefixRL; up to 49%/45% vs RL-MUL | <https://github.com/laiyao1/ArithmeticTree> | A, medium-low |
| PrefixGPT <https://arxiv.org/abs/2511.19472> | 7.7% better best area-delay product vs prior work | not checked | A, medium |
| **Constructive generators (14 Dec 2026)** <https://arxiv.org/abs/2612.35947> | Closed-form families give the front **in seconds**. Post-route, ASAP7/Nangate45, N=16-64: 0.77-1.00 of union hypervolume; best area-delay product beats PrefixGPT at 48b (11,651 vs 12,251 um2.ps, ASAP7). Search still wins the fastest corner (238.7 vs 274.2 ps). A 39-network sweep reaches 0.94/0.91 | <https://github.com/sarmnv/prefix-adder-generators> | R, medium-high: one two-week-old preprint, but open tools and PDKs like ours |

**Consequence:** ship constructive generators with arrival-aware selection; use learned search only offline.
PrefixRL also shows that optimizing analytic size and depth transfers badly to mapped area and delay.

### 1.4 Compressor trees, multipliers, MACs

| Work | Result and baseline | Level, trust |
|---|---|---|
| UFO-MAC <https://arxiv.org/abs/2408.06935> | vs **commercial IP**: multipliers up to 14.9% area, 11.3% delay; MACs up to 18.1%, 13.9%. ILP plus arrival-aware final adder. Tested inside 16x16 systolic arrays, where one 16b timing-driven case is larger than commercial IP (533,072 vs 467,621 um2, at better WNS) | P, medium; no code found |
| DOMAC <https://arxiv.org/abs/2503.23943> | vs commercial IP: up to 6.5% delay, 25% area. Differentiable timing/area on the target library, under 30 min | P, medium; no code found |
| RL-MUL 2.0 <https://arxiv.org/abs/2404.00639>, AC-Refiner <https://arxiv.org/abs/2507.02598> | better than academic baselines | A, low-medium |
| OptiMult <https://arxiv.org/abs/2312.06004> | squarer latency up to -46%, multiplier up to -9% vs synthesis components; a 5-bit multiplier can be up to 45% larger | P, medium |
| AlphaEvolve <https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/> | removed unneeded bits in a TPU arithmetic circuit; no area or power figure given | S, real but unquantified |

One MAC repeats thousands of times in an array, so solve a processing element once and cache the result by
(function, widths, arrival profile, library, target). Slow solvers then become affordable. This is our inference.

### 1.5 Multi-term floating point

- Online alignment and addition in multi-term FP adders <https://arxiv.org/abs/2410.21959> [S]: 3-23% area, 4-26% power.
- Mixed-precision fused dot product for a GPGPU <https://arxiv.org/abs/2512.00053> [S]: moved from two-operand adder trees to carry-save.
- I found **no paper on automatic synthesis of fused FP dot products vs a commercial tool**. Open, and unproven.
  Online alignment changes the architecture, so it suits an RTL *suggestion* better than a silent rewrite.

### 1.6 Range, bitwidth and don't-care analysis

- **Constraint-aware optimization (Coward et al., DAC 2023)** <https://arxiv.org/abs/2303.01839> [R]. An
  `ASSUME(x, c)` node carries branch conditions; interval-union analysis runs per e-class. It derives the
  near/far-path architecture from a naive FP subtractor. **Fusion Compiler, TSMC 7 nm**: FP subtract -33%
  delay, -41% area; float-to-unorm +2%, -23%; interpolation +3%, -18%; unorm-to-float 0%, -48%. All proven.
  Cost: 22 min and 40,000 nodes for one 16-bit subtractor; under 0.25 s for small cases. Medium-high.
  Inputs were behavioural, so expert-written units will gain less.
- XLS range, ternary and BDD query engines and narrowing passes (local clone, `xls/passes/`): a working open
  example of layered analyses behind one query interface. [P: docs and file list]
- Patents on datapath mergeability and width reduction: US 6,772,398, 6,772,399, 6,807,651, 6,832,357. [S]
  Status not checked.

### 1.7 Resource sharing and muxes

- ROVER's mux/multiply rewrites cut five multipliers to three in one block. XLS has a sharing pass driven by
  mutual exclusion, needing both area and delay estimators.
- Calyx's sharing **increased** LUTs by 3% (register sharing by 11%) on its FPGA benchmarks
  <https://arxiv.org/abs/2102.09713> [P]. Sharing needs a mux-aware cost model.
- smaRTLy <https://arxiv.org/abs/2510.17251> [P]: 8.95% less AIG area than Yosys on IWLS-2005/RISC-V; removes
  47.2% more area than Yosys on a million-gate industrial design. Yosys baseline only. Medium.

## 2. E-graphs and equality saturation

| Work | Result and baseline | Cost and limits | Level, trust |
|---|---|---|---|
| **ROVER** (TCAD 2024) <https://arxiv.org/abs/2406.12421> | Commercial synthesis, TSMC 5 nm, **all datapath options on**. Media kernel -14.7% minimum delay and -35.4% area; at minimum delay Shift-Mult -63%, FIR -22%, ADPCM -9% area. **Two constant-multiply cases grew 40%** | ILP (120 s limit) dominates; at most about 17,500 nodes, under 3 min; inputs of 12-107 nodes. Closed source | R; high for mechanism, medium for size |
| Power + arithmetic (ARITH 2024) <https://arxiv.org/abs/2404.12336> | total power up to -33.9%, -23.6% on average, for 5.0% more area | up to 160 s | P, medium |
| ASPEN (2025) <https://www.csl.cornell.edu/%7Ezhiruz/pdfs/aspen-mlcad2025.pdf> | vs a commercial tool, ASAP7: 24.2% area, 12.4% delay on average | 7 small kernels, 3 of them constant multiplies; LLM proposes rules, prover checks | P, medium-low |
| ROOT (Dec 2026) <https://arxiv.org/abs/2612.36620> | matches bounded e-graph search, over 90% less runtime | learned policy; code <https://github.com/RTL-optimization/ROOT> | P, low-medium |
| E-Syn <https://arxiv.org/abs/2403.14242> | 15.29% delay or 6.42% area vs ABC flow | 300 s limit, 2.5M nodes | P, medium |
| E-morphic <https://arxiv.org/abs/2504.11574> | 12.54% area, 7.29% delay vs ABC, large EPFL circuits | 5 rewrite iterations, annealed extraction | P, medium |
| Cristal <https://arxiv.org/abs/2508.14068> | 3.85% area, 8.35% delay vs ABC choices, delay mode | 63.77% less runtime on large cases | A, medium |
| e-boost <https://arxiv.org/abs/2508.13020> | 558x faster than ILP, 19.04% better than SmoothE | code <https://github.com/Yu-Maryland/e-boost> | P, medium |
| SmoothE <https://www.csl.cornell.edu/%7Ezhiruz/pdfs/smoothe-asplos2025.pdf> | near-ILP quality in seconds on GPU; any differentiable cost | | S, medium |
| Tamagoyaki <https://arxiv.org/abs/2602.16707> | e-graph kept inside MLIR/CIRCT; up to 11% less delay than single-level | pure straight-line code only | P, medium |
| **Nextmap** (PLDI 2026) <https://jbalkind.github.io/docs/nextmap_cr.pdf> | word and bit level together; competitive with a proprietary **FPGA** tool on DSPs, worse on LUTs | syntactic bit/word equalities grow exponentially, so it merges by bit identity; ILP is the bottleneck | P, medium |
| Lakeroad <https://arxiv.org/abs/2401.16526>, Churchroad <https://arxiv.org/abs/2411.11036> | FPGA DSP mapping, 2-3.5x more optimal mappings than proprietary tools | solver limits of 20-120 s | P/A; high, but FPGA-specific |

**Judgement.** Best commercial-baseline evidence of any academic datapath technique, always on small blocks.
Use e-graphs as a bounded engine per datapath cluster, with cached results. Do not make the whole IR an
e-graph. Extract several candidates and time them with real generators: ROVER's +40% cases came from sharing
that serialized constant multiplies at tight timing.

The local egglog clone has a `prove` command and an interactive proof viewer (see `CHANGELOG.md`). Those rewrite
explanations could feed both checking and engineer-facing suggestions. Proof mode rejects some features.

## 3. IRs: what each keeps that lowered Verilog loses

| IR | Keeps | Lacks for us | Source, level |
|---|---|---|---|
| FIRRTL | aggregates, explicit registers/resets/memories, inferred widths, annotations | arithmetic clusters, redundant forms. Width inference is subtle: a verified 2026 procedure solves cases firtool fails <https://arxiv.org/abs/2601.12813> | ICCAD 2017 <https://aspire.eecs.berkeley.edu/publication/reusability-is-firrtl-ground-hardware-construction-languages-compiler-frameworks-and-transformations> S; features M |
| LLHD | HDL event/time semantics, 9-valued logic; defined lowering (temporal code motion, control-flow elimination, desequentialization) | arithmetic intent; useful as the front half | <https://arxiv.org/abs/2004.03494> P |
| XLS IR | pure dataflow SSA; arbitrary-width multiply; **partial-product multiply returning two values that sum to the product**; distinct `sel`, `one_hot_sel`, `priority_sel`; defined corner cases | X/don't-care; mixed-width add; general carry-save | local clone `docs_src/ir_semantics.md` P |
| Calyx | control schedule, so mutual exclusion is known by construction | ordinary RTL has no schedule | <https://arxiv.org/abs/2102.09713> P |
| Anvil | event graph and timing contracts: when signals must stay stable | absent from Verilog | <https://arxiv.org/abs/2503.19447> P |
| Qihe | Verilog analysis IR: bit-vectors, registers, concurrency | aimed at bug finding | <https://arxiv.org/abs/2601.11408> A |
| PipeRTL (CIRCT) | explicit legality of moving registers; operator-level retiming by min-cost flow, better delay, power and area on average under a commercial backend | learned timing predictor | <https://arxiv.org/abs/2605.01836> A |
| svlang-sdk (Dec 2026) | incremental query host, provenance query, word-level SSA netlist | very new; claims unchecked | <https://arxiv.org/abs/2612.03431> A |

XLS is the closest model for the dataflow core. Copy its three select kinds and its under-constrained
partial-product operation.

**Lost in ordinary lowering:**
1. Arithmetic clusters with true signedness and width growth.
2. Whether truncation is intended. In ROVER, the commercial tool refused to merge because of a *supposed* overflow in
   `9'd256 - {1'b0,b[7:0]}` that cannot happen.
3. Priority vs parallel select; one-hot selects.
4. Enum and state-register identity, legal encodings.
5. Don't-cares and their scope.
6. Memories as arrays with port and collision behaviour.
7. Enables, resets and holds as register fields rather than mux trees.
8. Which registers may move.
9. Source location, names and hierarchy.

## 4. Recovering semantics from RTL or netlists

**Recover early, from elaborated RTL.** After optimization, recovery is a research problem.

| Technique | Result | Level, trust |
|---|---|---|
| **Sequential SAT sweeping** (Mishchenko et al., ICCAD 2008) <https://people.eecs.berkeley.edu/~alanmi/publications/2008/iccad08_seq.pdf> | 20 industrial designs up to 26K registers: -12.9% registers, -13.1% area, -1.4% delay. In ABC. (A search summary quoted different averages, so versions may differ) | P, high |
| **Industrial sequential flow** (2024) <https://si2.epfl.ch/demichel/publications/archive/2024/Testa.pdf> | 10 commercial designs, **post-P&R vs a commercial flow**: average -2.0% area, -1.9% power; +1.2% runtime; all proven using hints from synthesis | R, high |
| **Sequential observability don't-cares** (TCAD 2025) <https://si2.epfl.ch/demichel/publications/archive/2025/SSL.pdf> | -6.9% mapped area beyond sweeping, about +20% runtime. With sweeping, post-P&R on 7 industrial designs: -3.16% combinational area, -2.50% power | P, high |
| PROMISE (ICCAD 2025) <https://www.cs.upc.edu/~jordicf/Research/gavina/BIB/files/iccad2025_promise.pdf> | mines mutual-exclusion invariants from simulation, then proves them. 31% fewer LUTs, 29% fewer FFs than sweeping alone, **on small HLS circuits**. Code <https://github.com/ETHZ-DYNAMO/promise> | P, medium |
| One-hot groups from implications: Case thesis <https://www2.eecs.berkeley.edu/Pubs/TechRpts/2009/EECS-2009-46.pdf>, US 8,156,462 | method exists; gain not verified | S |
| FSM extraction: RTL-FSMx <https://eprint.iacr.org/2022/1462> | says existing tools miss some FSMs; aimed at security | S |
| State assignment from high-level data (Soviani) <https://www.cs.columbia.edu/~sedwards/papers/soviani2004sequential.pdf> | **negative**: high-level information alone was not enough | P |
| BoolE <https://arxiv.org/abs/2504.05577> | 3.53x (CSA) and 3.01x (Booth) more exact full adders than ABC; about 50 min for a mapped 128-bit multiplier | P, medium-high |
| Gamora <https://arxiv.org/abs/2303.08256>, ReVEAL <https://arxiv.org/abs/2512.22260> | learned arithmetic recovery | A |
| Register/memory aggregation <https://arxiv.org/abs/2409.03119> | all source memory elements accounted for in 10 of 13 netlists | A, medium |
| RTLREX <https://arxiv.org/abs/2611.10798> | LLM plus tools: equivalent RTL for 30 of 30 ICCAD 2022 Problem A cases | A, medium |
| SoK (2026) <https://arxiv.org/abs/2603.17883> | of 187 reverse-engineering papers only 30 published artifacts, and key results reproduced for 7 of those 30 | A, high |

Clock gating:
- AUTOGATE (LLM) <https://arxiv.org/abs/2606.17461> [A]: dynamic power -49.31% on small designs, but -19.34% on NVDLA,
  -7.96% on BlackParrot, at most -6.86% on tuned production designs. Gains shrink as designs mature.
- openMSP430 study <https://arxiv.org/abs/2608.30954> [A]: tool-inserted cells cut total power 25-30% vs **ungated**, 32 nm;
  hand-written RTL gating failed gate-level simulation.

Not found: a measured study of **enum inference from plain Verilog**, or of memory-inference quality for ASIC macros.

## 5. Logic optimization, parallelism and machine learning

**In commercial flows:** LUT-engine <https://people.eecs.berkeley.edu/~alanmi/publications/2022/dac22_lut.pdf> [P]: 87 designs, 65
industrial, -4.60% area, -3.41% switching power, +5% runtime; high. Boolean resynthesis
<https://si2.epfl.ch/demichel/publications/archive/2018/Improvements%20to%20Boolean%20resynthesis.pdf> [S]: 3.12% combinational area.
Mature engines are worth roughly 2-5% each.

**Glitch-aware resynthesis** <https://si2.epfl.ch/demichel/publications/archive/2025/DDECS2025_power.pdf> [A]: -9.44% dynamic power on
ISCAS/EPFL. Medium.

**GPU:** refactoring and balancing <https://tefantasy.github.io/docs/dac23_gpu_logic_resyn.pdf> [A], up to 45.9x over ABC;
resubstitution <https://tefantasy.github.io/docs/dac24_gpu_resub.pdf> [A], 41.9x, with resyn2rs at 46.4x and equal or better quality. Real, but
only for large technology-independent AIGs. For datapath designs, caching repeated blocks and working per partition should
buy turnaround more cheaply (our inference).

**Recipe tuning is mostly hype for us:**
- <https://arxiv.org/abs/2205.07614> [P]: learned policies ignored circuit features; shuffling the sequence barely mattered.
- <https://arxiv.org/abs/2612.11467> [A]: on held-out circuits, adaptive feedback was inconclusive against a fixed portfolio.
- TACO <https://arxiv.org/abs/2607.23672> [A]: 40 recipe actions collapse to 31.
- BOiLS <https://arxiv.org/abs/2111.06178>, INVICTUS <https://arxiv.org/abs/2305.13164>, ABC-RL <https://arxiv.org/abs/2401.12205> [A]: gains up to 25-30%, academic circuits.

LLM rewriting is covered in section 8, since suggestions are its best use here.

## 6. Incremental synthesis

| Work | Result | Level, trust |
|---|---|---|
| **LiveSynth** (DAC 2017) <https://masc.soe.ucsc.edu/docs/dac17.pdf> | About **10x** faster with minimal QoR impact, usually a few seconds per small change. Finds boundaries whose function survived optimization ("invariant cones"), diffs the elaborated netlist in linear time, resynthesizes changed cones and stitches them in. A **background full-effort run** repairs quality. Measured on Xilinx FPGAs only | P, medium-high |
| **SMatch** (DAC 2019) <https://masc.soe.ucsc.edu/docs/dac19.pdf> | FPGA synthesis, place and route in under 30 s for most changes, over 20x faster than commercial incremental flows, negligible QoR loss | A, medium |
| Functional ECO (DAC 2019) <https://people.eecs.berkeley.edu/~alanmi/publications/other/dac19_eco.pdf> | patches found functionally, tolerating structural change | S |
| Graph ECO for HLS (2026) <https://arxiv.org/abs/2604.14248> | high reuse on XLS designs, but over an hour on the largest | S; warning against general graph diff |
| Vendor incremental synthesis <https://docs.amd.com/r/en-US/ug949-vivado-design-methodology/Incremental-Synthesis> | claims about 50% less compile time | S, vendor claim |
| HighTide <https://arxiv.org/abs/2606.04126> | Bazel-based incremental RTL-to-GDS with remote caching | P; file-level, not logic-level |
| DiffScope <https://arxiv.org/abs/2611.27035> | races RTL variants, stops losers early: 44.9% less synthesis work over 43 families, up to millions of cells | A, medium |

Evidence is mostly FPGA; I found **no ASIC datapath study**. Design consequences: deterministic passes, content-hashed
regions, stable IDs, region results keyed by function plus boundary timing and don't-cares, and two effort levels.
Conflict to manage: cross-boundary optimization (retiming, sequential don't-cares, large carry-save clusters) destroys
reusable boundaries. Restrict fast mode to boundaries proven unchanged, and tell the user which mode produced a number.

## 7. Provenance

- **SynAlign** (Jan 2025) <https://arxiv.org/abs/2501.00921> [P]: aligns an optimized netlist to source *after the fact*, using I/O
  and surviving net names as anchors. Claims to tolerate up to 61% net changes without losing accuracy; a search summary
  gives 77% accuracy on Rocket. It notes that source locators took the Chisel team years of upkeep. Medium.
- XLS restores readable names on asserts and covers in a late recovery pass (local clone), evidence that names decay unless
  handled deliberately.
- I found **no published design or measurement of provenance carried through carry-save merging, retiming and mapping.** This is
  the least-supported area, and a chance to do something new.

Design inference: track provenance in the optimizer; do not recover it later. A merged compressor tree belongs to *several*
source operators, so provenance must be a **set with roles**, not one line number. Report shared cost as shared.

## 8. Tools that suggest RTL changes

| Work | Result | Level, trust |
|---|---|---|
| **RTL-Timer** (DAC 2024) <https://arxiv.org/abs/2403.18453> | Predicts per-register slack and writes it on the Verilog. Average correlation above 0.89 on unseen designs; using it to steer synthesis gained 3.1% WNS and 9.9% TNS on average. Code reported at `hkust-zhiyao/RTL-Timer` | P, medium |
| RTL-Sequencer (2026) <https://arxiv.org/abs/2607.15830> | claims to beat earlier predictors | A |
| **Dr. RTL** (2026) <https://arxiv.org/abs/2604.14989> | vs Design Compiler on 20 human-written designs: WNS -21%, TNS -17%, area -6%, checked by commercial sequential equivalence. 47 reusable pattern/strategy entries. Caveats: 45 nm, an unreachable 0.1 ns clock, 812 lines on average. Code <https://github.com/hkust-zhiyao/Dr_RTL> | P, medium |
| RTLScout (2026) <https://arxiv.org/abs/2606.06530> | open tools: FP16 multiplier -34% area, -38% delay vs its own start; beats a Genus reference, but that is **different RTL from another paper**, after 700 runs of 20 min | P, low-medium |
| RTLRewriter <https://arxiv.org/abs/2409.11414>, SymRTLO <https://arxiv.org/abs/2504.10369> | large "up to" gains; Dr. RTL's authors note the shared benchmark is small, manually degraded RTL | A, low |
| Task-level verification (Dec 2026) <https://arxiv.org/abs/2612.01783> | relaxing cycle equivalence: up to 82% vs 62% lower area-runtime product | A, medium-low; needs engineer approval by nature |

The strongest suggestions may need no ML: when the optimizer finds a rewrite, or is *blocked* from one, it knows the source
operators, the missing fact and the estimated gain. Examples: "this truncation stops three adders merging", "these selects look
one-hot but it cannot be proven", "moving this register saves 40 ps". ROVER's supposed-overflow case is exactly this. The idea is
ours; I found no published tool that does it. Rank each suggestion by measured gain and label it *equivalent*, *equivalent if you
confirm X*, or *changes behaviour*.

## 9. Correctness

### 9.1 Datapath equivalence

| Work | Finding | Level, trust |
|---|---|---|
| E-graph verification assistant (2023) <https://arxiv.org/abs/2308.00431> | splits a proof into single-rewrite steps. A proof with no result in 24 h finished; total time up to 6x less. One Intel design found no full path | P, high |
| ROVER proof chain | two of nine designs inconclusive after hours end to end, **proved in seconds** with the rewrite trace | R, high |
| **VeSCMul** (TACAS 2024) <https://temelmertcan.github.io/pdfs/tacas24-vescmul-preprint-paper.pdf> | verified in ACL2, MIT licence, flat designs. 64x64 multipliers in about 2-8 s, 512x512 in 130 s; MAC, dot product, truncation. Used at Centaur and Intel. For FMA it covers the multiplier only | P, high |
| FastLEC (Dec 2025) <https://arxiv.org/abs/2512.06627> | proves 5.07x more of 368 datapath circuits than ABC `&cec` on 32 cores | P, medium-high; no code found |
| Hybrid sweeping <https://arxiv.org/abs/2501.14740> | much faster than ABC on industrial datapaths | A, medium |
| SP FMA with a commercial checker (2025) <https://dvcon-proceedings.org/wp-content/uploads/2A2-DVConIndia2025_Final_Paper_4137.pdf> | standard methods often time out; needed manual decomposition | P, medium-high |
| TRACE <https://arxiv.org/abs/2608.16458>, EquivFusion <https://arxiv.org/abs/2604.16571> | open algebraic engine; MLIR-based checker | A, unproven |

End-to-end checking of an optimized FMA is not dependable. **Emit a proof trace**: ordered local rewrites and preserved cut points
(partial products, carry-save outputs, alignment, normalization, rounding). The same trace is the provenance record and the
explanation behind a suggestion, so one mechanism serves three needs. Fast mode can defer proofs to the background run.

### 9.2 Sequential equivalence
Testa et al. needed synthesis hints to verify. "Certified Sequential Sweep Without Unrolling" <https://arxiv.org/abs/2607.27498> [P]
handles retiming plus resynthesis with certificates, competitive with ABC. Medium.

### 9.3 Verified synthesis
- Lutsig <https://www.doc.ic.ac.uk/~aloow/papers/cpp2021.pdf>, code <https://github.com/CakeML/hardware> [P]: HOL4-verified Verilog subset to FPGA netlists;
  technology mapping by translation validation.
- Vericert <https://www.cl.cam.ac.uk/~jpw48/papers/vericert_oopsla21.pdf> [P]: verified HLS; hardware 27x slower than LegUp (2x without division).
- Vera <https://capra.cs.cornell.edu/latte25/paper/9.pdf> [A]: Coq-verified Verilog equivalence checker, early stage.

Take the pattern: **untrusted optimizer, checked output**. ROVER learns rule side conditions from widths 1-8 and extrapolates, so it
still relies on back-end checks.

### 9.4 X semantics
- Turpin (ARM, 2003) <https://documentation-service.arm.com/static/5ed106a8ca06a95ce53f8966> [P]: synthesis reads X as don't-care, simulation is
  optimistic, and equivalence checkers use 2-state consistency or equality.
- Lööw (OOPSLA 2025) <https://arxiv.org/abs/2502.19348> [S]: finds problems in the standard's simulation semantics.
- Rule: no X in the core. Turn each X source into an explicit don't-care with an ID, scope and source location.

## 10. Benchmarks

- **HighTide** <https://arxiv.org/abs/2606.04126>, <https://vlsida.github.io/HighTide> [P/S]: OpenROAD-based suite; includes Gemmini
  (709k cells, no macros), NVDLA-small, Vortex and BlackParrot. In its Gemmini run about 38% of cells were buffers/inverters from long systolic fan-out,
  so QoR feedback on arrays needs wire and fan-out awareness. Best starting point.
- **LogikBench** <https://pypi.org/project/logikbench/> [P: README]: 250 Verilog circuits, MIT, arithmetic to very large designs, synthesis-plus-STA flow,
  Yosys and Tardigrade drivers.
- Add: the ROVER and ASPEN kernels (FIR, ADPCM, shifted FMA, constant multiplies) for comparison with published numbers; open FPUs and vector units such as
  CVFPU, Berkeley HardFloat, Ara and Vortex [M: not checked].
- Incremental tests need **edit sequences**, not designs: replay real commits from these repositories. I found no standard suite.

## 11. Ranking for this goal

Payoff and effort are our judgement from the evidence above.

| # | Technique | Payoff | Effort | Why |
|---|---|---|---|---|
| 1 | Datapath cluster extraction, SOP/carry-save forms, timing-driven Booth, compressor and prefix generators | very high | high | Standard commercially since at least 2009; decides MAC and FP quality |
| 2 | Provenance plus rewrite trace, from the first pass | enabling | medium now, very high later | Feeds feedback, suggestions and proofs |
| 3 | Content-hashed regions, cached results, two effort levels | very high for turnaround | medium-high | About 10x in LiveSynth; arrays repeat the same element |
| 4 | Width, range, required-bits and branch-condition analysis | high | medium | 18-48% area on small blocks vs Fusion Compiler; also yields suggestions |
| 5 | Suggestions from blocked or found rewrites; slack shown on source | high for users | low-medium after 2 and 4 | Novel; adjacent evidence only |
| 6 | Bounded e-graph search per cluster, cached | high on datapath | medium | Beats commercial tools on kernels; background mode |
| 7 | Mux/select, enable and reset recovery; clock gating | medium-high | medium | Large gains over Yosys |
| 8 | Sequential sweeping, then observability don't-cares | medium | low for ABC's version, then high | about 2-3% post-P&R; hurts incrementality, so background only |
| 9 | Offline search for library-specific adders and trees | medium | medium | 5-25% per block; constructive generators cover most of it |
| 10 | LLM-proposed rewrites, prover-checked | medium, uncertain | medium | Dr. RTL is the best evidence |
| 11 | GPU AIG engines, recipe tuning | low | varies | Not the bottleneck; weak evidence |

Timing-driven, physically aware mapping is a prerequisite covered by other tracks.

## 12. IR requirements

1. **Pure word-level SSA dataflow** between explicit state elements; no processes or event semantics in the core.
2. **Independent operand/result widths and per-operand signedness**; exact operations plus an explicit truncate.
3. **N-ary sum-of-products node** and a **carry-save value type** that may cross muxes, shifts and registers. Meaning is the resolved sum.
4. **Distinct selects**: indexed, priority, one-hot with a stated obligation.
5. **Facts as data**: range, known bits, required bits, mutual exclusion; each marked *proven*, *user-asserted* or *from language construct*. Path-local
   facts through an `ASSUME`-like form.
6. **Don't-cares as explicit nodes** with ID and scope.
7. **Registers** with clock, enable, reset and movability; **memories** with ports and collision rules; **enums** with legal value sets.
8. **Bit-level arrival, required time and activity** on word-level values.
9. **Several implementations per node**, kept through mapping.
10. **Provenance as a set of source operators with roles** on every node; merges union it, splits copy it.
11. **Every rewrite logs** rule, location, before/after and side-condition evidence. Failed high-value matches log the missing fact.
12. **Stable identities and canonical content hashes** per region, unaffected by unrelated edits; deterministic pass order.
13. **Region interfaces** that record boundary timing, facts and don't-cares used, so a cached result is invalidated when they change.
14. **Bit and word levels linked structurally**, not by syntactic rewrite rules (Nextmap's scaling finding).

Items 10-13 rest on LiveSynth, SynAlign and our reasoning, not on a proven ASIC design.

Recovery order on SystemVerilog import: process lowering with checked latch/reset inference; enable/reset split; memory extraction; signedness and
false-truncation recovery; select-kind recovery; enum/FSM identity; range and required bits; mutual-exclusion mining (simulate, then prove);
datapath clustering.

## 13. Not verified

- No gain was reproduced. Several sources are 2026 preprints, some days old.
- No like-for-like open vs commercial comparison at an advanced node.
- No evidence that word-level e-graphs help whole FPUs, vector units or systolic arrays.
- No ASIC evidence for incremental synthesis on datapaths; no measured provenance through aggressive datapath optimization.
- No published result for suggestions derived from blocked rewrites.
- Commercial baselines are mostly Synopsys tools or unnamed; Genus evidence is almost absent.
- Enum-inference gains, ASIC memory-inference quality, modern FSM re-encoding gains.
- Patent status for mergeability, clock gating, one-hot extraction and incremental resynthesis (e.g. US 8,484,596).
- Items marked [S] or [M] need reading before anyone relies on them.
