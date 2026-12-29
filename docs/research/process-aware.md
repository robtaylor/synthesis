# Process awareness and evaluation: full notes

Date 2026-12-28. Scope: the tool sits in an open-source flow (OpenROAD-flow-scripts, "ORFS"; OpenSTA) and gives RTL engineers feedback. ASAP7 is the first target; other PDKs, including proprietary ones, come later. No commercial-tool comparison plan, replacement checklist or licence analysis is included.

Evidence labels: **[measured]** = I computed it here from open files; **[read]** = I read the relevant passage in the source; **[search]** = only a search-engine summary; **[memory]** = background knowledge, not checked; **[proposal]** = my recommendation.

ORFS facts are at commit `c5889f0f87da`. Scripts: `(scratch, not published) pa-scripts/` (`libinv.py`, `prim.py`, `vt.py`, `roles.py`, `arith.py`, `fit.py`); data: `(scratch, not published) pa-dl/`.

## 1. What process data exists

### 1.1 Inventory of open libraries [measured, typical corner unless stated]

| | ASAP7 7.5T RVT | sky130_fd_sc_hd | gf180mcu 7T / 9T | IHP sg13g2 | Nangate45 |
|---|---|---|---|---|---|
| Cells | 202 + 3 "FAKE" | 428 | 229 each | 78 | 135 |
| Delay model | NLDM 7x7; a CCS set exists in ORFS for FF/RVT only | NLDM 7x7 | NLDM 10x10 | NLDM 7x7 | NLDM 7x7 |
| LVF (`ocv_sigma_*`) | none in files parsed | none | none | none | none |
| Internal power, state-dependent leakage | yes | yes | yes | yes | yes |
| Full/half adder | FAx1, HAxp5; **inverted outputs** (CON, SN); one drive each | fa x3, fah, fahcin, fahcon; ha x3 | addf x3, addh x3 | **none** | FA_X1, HA_X1 |
| mux2 / mux4 | **none / none** | yes / yes | yes / yes | yes / yes | yes / none |
| maj3 | yes | yes | none | none | none |
| Flops (single-bit) | 17, incl. 8 scan; data flops mostly **inverted output**; the only async set/reset flop is DFFASRHQN | 45, incl. enable flops | 36, incl. 12 scan | **3**: dfrbp x2 (async reset), sdfbbp (scan, set and reset). **No plain D flop** | 16, incl. 8 scan |
| Clock gates | 10 | 6 | 6 | 2, both marked `dont_use` | 8 |
| Multi-bit flops | only 2/4-bit **"FAKE"** libs added by ORFS | none | none | none | none |
| `test_cell` on scan flops | **absent** | present | present | present | **absent** |
| Tie | hi, lo | conb_1, one cell with both outputs | hi, lo | hi, lo (named tiehi/tielo) | hi, lo |
| `dont_use` in Liberty | none | none | none | 10 cells | 10 cells |
| `cell_footprint` | none | 428 | none | 78 | none |
| Wire-load models | none | 4 | none | 12 | 9 |
| Vt flavours | RVT, LVT, SLVT, SRAM | one in hd | one | one | one |
| Corners | FF, SS, TT | only TT is shipped in ORFS sky130hd (the upstream PDK has more [memory]) | 15 | 6 | 1 |
| Units | ps, fF, pW | ns, pF, nW | ns, pF, uW, **1 ohm** | ns, pF, pW, 1 kohm | ns, fF, nW |

Memory macros: gf180 has four single-port 8-bit SRAMs (64, 128, 256 and 512 words); IHP has ten 1P sizes with bit-mask and BIST in three corners. Both carry Liberty `memory()` groups with `address_width` and `word_width`. ASAP7 and Nangate45 in ORFS only have "fakeram" black boxes with constant power tables, so memory-bound paths and power there are placeholders.

Tech LEF: IHP gives sheet resistance, area and edge capacitance and via resistance. gf180 gives sheet resistance, one area-capacitance value repeated on every layer, and via resistance, with no edge capacitance. **The ASAP7 tech LEF used by ORFS has no RC at all.** In ORFS the usable per-micron numbers come from `setRC.tcl` in each platform.

Quirks that break naive readers:
- ASAP7 files omit semicolons after attributes (`area : 0.29160` then a newline). My first parser lost areas and clock-gate attributes because of this.
- gf180 ships one Liberty file per cell plus a header; ORFS ships a merged version.
- `setRC.tcl` resistances use the units of the loaded Liberty: gf180 is in ohms, the others in kilohms. The same number is wrong by 1000x if units are assumed.
- ASAP7 libraries are split by cell group (SIMPLE, AO, OA, INVBUF, SEQ), so one "library" is several files.
- The FAKE 4-bit flop has exactly 4x the single-bit area and the *same* CLK pin capacitance as one bit (0.4747 fF). It rewards banking on clock load only and shows no area gain. Don't draw banking conclusions from it.

Added on 2026-12-29: [GT2N](https://github.com/azadnaeemi/GT2N), a predictive 2 nm PDK with nanosheets and power on the back, under BSD-3.

- 72 cells, in two sheet widths and five threshold voltages that share one site, so a block can mix them. OpenROAD-flow-scripts has it as the platform `gt2n`, which our Docker image includes.
- Our model needed no changes. For `w13_svt`, all 195 pin pairs agree with OpenSTA, and ten of the small test designs pass the netlist checks.
- The fan-out-of-4 delay of `w13_svt` is 13.6 ps, against 19.6 ps for ASAP7 RVT.
- `and2_x1` has the same area in all of them, but leaks 161 times more as `w31_ulvt` than as `w13_svt`. Our mapper only looks at delay and area, so it would use the leakiest cells everywhere.
- It has only the typical corner, one kind of flop (with asynchronous set and clear), and no clock gate, latch, full adder or RAM.

[ASAP5](https://github.com/The-OpenROAD-Project/asap5) has transistor models and layouts, but no Liberty or LEF. We can't use it without characterising the cells first.

### 1.2 Normalised primitives [measured]

NLDM lookup; slew is the self-consistent FO4 slew; rise/fall averaged; worst arc; load 4x the INV input capacitance.

| | ASAP7 | sky130hd | gf180 7T 5V | IHP | Nangate45 |
|---|---|---|---|---|---|
| FO4 (ps) | 19.6 | 80.5 | 251 | 61.6 | 22.1 |
| NAND2 area (um2) | 0.0583 | 3.75 | 10.98 | 7.26 | 0.798 |
| Full adder area / NAND2 | 3.5 | 5.3 | 6.6 | n/a | 5.3 |
| XOR2 area / NAND2 | 2.25 | 2.33 | 2.4 | 2.0 | 2.0 |
| Smallest flop area / NAND2 | 5.0 | 5.3 | 5.8 | 6.5 (with reset) | 5.7 |
| Wire R (ohm/um), C (fF/um), ORFS signal default | 26.6, 0.166 | 1.21, 0.172 | 0.226, 0.135 | 2.07, 0.173 | 3.57, 0.104 |
| Wire length where 0.5RC = 1 FO4 | **94 um** | 880 um | 4056 um | 586 um | 345 um |
| Wire length whose C equals one INV pin | 3.7 um | 13.4 um | 35 um | 16.7 um | 16.4 um |

Reading: wire resistance can be ignored inside a block in gf180 and sky130, but not in ASAP7. This is the main reason one cost model does not fit all.

ASAP7 Vt [measured, TT, 20 ps slew, 4 fF]: NAND2xp5 delay 33.5 / 27.6 / 23.8 ps for RVT / LVT / SLVT; average leakage 25 / 233 / 2346 pW. Same area; input capacitance rises about 4% per step. So each step buys 14-18% delay for roughly 10x leakage. Treat Vt as a late, slack-driven choice, but word-level passes should know which flavour mix is allowed.

### 1.3 What each kind of data is good for [memory unless marked]
- NLDM: delay and slew against slew and load; enough for all synthesis decisions. CCS adds receiver and current-waveform detail that matters with resistive wires; OpenSTA is the right place for it.
- LVF: one-sigma tables per arc against slew and load, later extended with mean shift, standard deviation and skewness [search: Semiconductor Engineering, Cadence blog]. Synthesis use: replace flat derates with depth-dependent margins. No open library here has it, so LVF support can only be tested with synthetic data.
- Internal power and leakage: gating, banking and Vt choices.
- Multi-output cells: need explicit matching. ABC warned here "Detected 1 multi-output cells (for example FAx1)" and did not use it.

## 2. Commercial tools: public documentation

Search found third-party copies of vendor user guides. I did not open them, because they look like licensed manuals. Claims below come from vendor-published papers, pages or patents.

Documented behaviour:
- Synopsys Fusion Compiler white paper [read, about the first two thirds]: one data model from synthesis to route; common placer, legaliser and timer; useful-skew optimisation during synthesis with a virtual clock tree; layer assignment and non-default rules predicted in synthesis; statistical pre-route RC model; congestion prediction; multibit inference; multi-Vt selection; power recovery that stops at the knee of the delay/power curve. https://www.synopsys.com/content/dam/synopsys/implementation&signoff/white-papers/ups-fusion-compiler-wp.pdf
- Synopsys datapath guidelines [search]: extraction of the largest datapath blocks, sum-of-products kept in carry-save with one final carry-propagate adder; only one multiplier operand can be redundant.
- `set_implementation` with rpl/cla/clf adders [search: Southampton course notes].
- Placement-aware multibit banking alongside RTL bus inference [search: a Synopsys application note hosted on Scribd].
- Cadence Genus [search; the page returned 403]: several microarchitectures per datapath region chosen by one global analytical model; same placement engine as the P&R tool; multibit cell insertion.

Marketing, unverified: "up to 20%" QoR (Synopsys), "up to 20% datapath area" and "within 5% of place and route" (Cadence).

Lessons worth copying: keep arithmetic abstract until timing context is known; choose architectures jointly rather than one operator at a time; use the same timer and RC model as the backend.

Retiming and clock-gating thresholds in the commercial tools: nothing primary found.

## 3. Research

### 3.1 Mapping with physical information
- PigMAP (ICCAD 2024) [read in part]: places the AIG first and adds wirelength to the mapping cost. Post-route on ASAP7 with ORFS, EPFL circuits: performance mode -14% delay, +8% area, +6% power. The power mode is about -3% delay and -9% power [search]. Combinational only, single runs, and see 5.1 on noise. https://arxiv.org/abs/2408.07886
- LevelSyn (2026) [skimmed the abstract]: wirelength term predicted by a GNN inside ABC. https://arxiv.org/abs/2609.03594
- DAG-aware orchestration [read the conclusion]: only a "modest correlation" between AIG gains and post-route gains; the link from post-mapping to post-route is stronger. **Never tune on AIG node count or depth alone.** https://arxiv.org/abs/2310.07846
- MBFF clustering on ASAP7 [read the abstract]: average 1.9%, maximum 6.2% total power gain against an earlier clustering method. https://vlsicad.ucsd.edu/Publications/Conferences/409/c409.pdf

### 3.2 RTL-stage prediction
- MasterRTL (ICCAD 2023) [read in part]: bit-level operator graph plus tree models, 90 designs. R against synthesis: WNS 0.93, TNS 0.96, power 0.89, area 0.98; MAPE 14 / 27 / 38 / 16%. Runtime about 5% of synthesis. Its comparison with post-placement values is the more useful warning: even a commercial synthesis run had WNS R 0.97 but MAPE 62%, and TNS R 0.65 with MAPE 86%. **Good ranking and bad absolute numbers coexist.** https://arxiv.org/abs/2311.08441
- RTL-Timer (DAC 2024) [read in part]: per-register arrival times; signal-level R 0.89, criticality-group coverage 80%; WNS R 0.91, TNS R 0.98; 21 designs, cross-validated. A direct ranking model reached 80% coverage against 71% for ranking by the regression output. It writes slack back onto the Verilog, which is the form of feedback wanted here. https://arxiv.org/abs/2403.18453

Both train against commercial synthesis results, so their accuracy does not carry over to ORFS post-route labels.

### 3.3 Operator characterisation
XLS is the closest existing open implementation [read: `docs_src/delay_estimation.md` and model files]. For each operator it sweeps widths, finds the fastest clock that closes, and fits `a*width + b*log2(width) + c`, with extra terms for operand count. It ships sky130 and ASAP7 models. Its authors list the weaknesses: no cross-operator merging, single-load outputs, one corner. Its fitted 32-bit add is about 819 ps on sky130 and 358 ps on ASAP7 [computed from the coefficients], a ratio of 2.3, while the FO4 ratio in 1.2 is 4.1. https://google.github.io/xls/delay_estimation/

Logical effort is a good fallback and explanation tool, but real cells deviate: fitted effort of NOR2 is 1.48-1.72, and of the ASAP7 FAx1 worst pin 14.5 (weak inverted outputs that need a buffer) [measured].

### 3.4 Architecture choice does depend on the library [measured]

Yosys 0.72 `alumacc` + `techmap` + ABC `&nf`, zero wire RC, NLDM typical corner. Delay in FO4 / area in NAND2 equivalents.

| | ASAP7 | sky130 | gf180 | IHP | Nangate45 |
|---|---|---|---|---|---|
| add32 ripple | 50.0 / 244 | 123.7 / 240 | 31.3 / 396 | 66.9 / 212 | 43.8 / 299 |
| add32 Brent-Kung | 17.4 / 320 | 28.5 / 299 | 16.4 / 399 | 28.7 / 275 | 22.3 / 295 |
| add32 Sklansky | 12.9 / 370 | 24.2 / 348 | 13.4 / 431 | 17.3 / 325 | 17.3 / 374 |
| add32 Han-Carlson | 11.9 / 391 | 21.5 / 368 | 12.8 / 488 | 18.7 / 308 | 16.2 / 331 |
| add32 Kogge-Stone | 11.2 / 528 | 21.4 / 450 | 12.8 / 561 | 16.8 / 416 | 14.9 / 472 |
| mul8 plain | 22.0 / 615 | 34.6 / 568 | 26.3 / 624 | 32.7 / 520 | 31.4 / 584 |
| mul8 Booth | 23.2 / 645 | 41.9 / 605 | 29.6 / 695 | 36.3 / 496 | 36.0 / 563 |
| mul16 plain | 34.4 / 2625 | 54.9 / 2522 | 38.2 / 2586 | 46.8 / 2318 | 45.3 / 2595 |
| mul16 Booth | 33.9 / 2298 | 58.6 / 2217 | 38.7 / 2555 | 50.6 / 1859 | 49.2 / 2345 |
| mul32 plain | 44.9 / 10862 | 75.6 / 10298 | 51.8 / 10366 | 68.8 / 9144 | 64.5 / 9072 |
| mul32 Booth | 43.4 / 8455 | 70.5 / 8119 | 48.8 / 8872 | 67.0 / 7281 | 60.4 / 7953 |

- The best 32-bit adder by area-delay product is Han-Carlson on ASAP7, sky130 and Nangate45, but Sklansky on gf180 and IHP. At 64 bits it is Brent-Kung on gf180.
- 8-bit Booth is larger than plain on ASAP7, sky130 and gf180, and smaller on IHP and Nangate45. At 16 bits it is faster than plain only on ASAP7.
- In gf180, a 64-bit Brent-Kung adder is smaller than ripple (759 vs 808).
- Calibration: fitting the XLS formula to 8, 16 and 64 bits and predicting 32 bits gives a median delay error of 4.1% (max 34%) and area error of 1.3% (max 11%). Using another library's result scaled by FO4 and NAND2 area gives 32% and 16% median. **A few runs per PDK beat any FO4-scaled generic table.**

Limits: one mapper and one recipe, so the ranking may reflect ABC as well as the library; no wires, so Kogge-Stone is flattered, most of all on ASAP7; no FA cells used; one ABC recipe. Asking for a tight or relaxed target gave identical results, so these are single points, not Pareto curves. My ASAP7 run excluded `*x1p*` and `*xp*` cells as ORFS does.

## 4. Technology-model interface [proposal]

### 4.1 Principles
1. Passes ask questions in physical units through one interface. No pass sees a cell name, a file path or a PDK name.
2. Every answer carries a value, an uncertainty and a provenance tag (measured, fitted, analytic, default). Passes compare candidates only when the gap exceeds the uncertainty; otherwise keep both alternatives.
3. Missing capability is a normal answer, not an error: `None` plus the cost of the emulation.
4. The final judge is always OpenSTA on the same Liberty and RC as the flow.

### 4.2 Inputs
| Input | Use | If missing |
|---|---|---|
| Liberty NLDM, 1..n files per corner and Vt (required) | everything | stop |
| Liberty CCS | passed through to OpenSTA; synthesis uses NLDM | NLDM |
| LVF or OCV tables | margin(depth, slew, load) | AOCV-like depth formula, then flat derate |
| Tech LEF | layers, pitch, R, C, via R, site and row height | RC from an override file, else defaults by pitch, marked low confidence |
| Cell LEF | width, pin access, macro size | Liberty area |
| RC override (OpenROAD `set_layer_rc` style) or extracted SPEF from earlier runs | wire delay per layer class | tech LEF |
| Macro Liberty + LEF, optional memory-compiler table | memory mapping | black box with user-given numbers, flagged in reports |
| PDK overlay (small user file) | `dont_use`, preferred Vt, default driver and load | heuristics below |

CCS, LVF and proprietary-library behaviour can't be validated on the open PDKs, apart from the ASAP7 CCS files. Plan synthetic LVF fixtures.

### 4.3 Queries
| Level | Query | Accuracy target | Cost target |
|---|---|---|---|
| Word | `op_cost(op, widths, signedness, arch, in_arrivals, load, corner)` -> Pareto list of (delay, area, energy, leakage) | rank correct when candidates differ by >10%; median delay error <=15% | < 1 us, table |
| Word | `op_archs(op, widths)`; `compressor_cost(n:m)`; `mux_cost(ways, width, onehot)`; `shift_cost` | same | < 1 us |
| Word | `reg_cost(bits, reset, enable, init)`; `gating_breakeven(bits, activity)`; `bank_gain(n)` | 10% | < 1 us |
| Word | `memory_options(words, width, ports, mask)` -> macros, flop or latch arrays | exact for macros | < 1 ms |
| Word | `wire_delay(length or area estimate, layer class, buffered)` | 30% before placement | < 100 ns |
| Gate | `node_cost(function, fan-in, fanout)` before mapping, in tau units | rank only | < 50 ns |
| Mapping | `matches(truth table)`; `arc(cell, pin, slew, load)`; `drives(class)`; `multi_output_matches` | NLDM interpolation, exact against OpenSTA with lumped load | < 100 ns |
| Mapping | `buffer_tree(load, length, slack)`; `vt_variants(cell)` | 10% | < 1 us |
| Any | `has(role)`, `margin(depth)`, `units()`, `confidence()` | exact | constant |
| Slow path | `evaluate(netlist, placement?)` via OpenSTA, incremental | reference | ms to s |

Accuracy and cost figures are design targets, not measurements.

Internal units: fix SI-based integers or floats at import, and keep tau, FO4 and NAND2-area only as derived scales for reports.

### 4.4 Cell roles derived from Liberty
Method, prototyped in `roles.py`:
1. Combinational: parse `function` with Liberty precedence (`!` and postfix `'`, then `^`, then `&`/`*`/juxtaposition, then `|`/`+`); build the truth table; canonicalise under input permutation and input/output negation (NPN); look up the class. Multi-output cells: match the *set* of outputs, so an FA with inverted outputs is still an FA.
2. Sequential: `ff`, `latch`, `ff_bank`, `latch_bank`, `statetable`; clear and preset; edge from `clocked_on`; a `next_state` that depends on the state variable means an enable flop, one that muxes two data inputs means a scan flop.
3. Clock gates: `clock_gating_integrated_cell`. Ties: constant functions. Memories: `memory()`. Tristate: `three_state`. No function: physical-only.
4. Group sizes by (function class, sequential signature); order by drive resistance taken from the tables, not by name. Group Vt by `threshold_voltage_group`, else by library file, equal area and similar capacitance with different leakage.
5. Generate map files (latch, clock gate, adder, tie) from the roles instead of the hand-written ones ORFS keeps per platform.

Result [measured]: every cell in the five libraries was classified with no name rules, and adders, muxes, clock gates and ties were found wherever the inventory shows them. Shape checked by reading the class listing, not against a golden list.

Cases that need care, all found in these files:
- sky130 `macro_sparecell` looks like a tie cell. Require few pins and minimal area, or honour an overlay.
- ASAP7 and Nangate45 scan flops have no `test_cell`, so they look like muxed-D flops. The prototype does not yet separate them from enable flops; rule 2 above is the fix.
- IHP marks its only clock gates `dont_use`. Clock gating therefore needs a policy: "allowed for this role" separate from general `dont_use`.
- ORFS excludes ASAP7 `*x1p*`, `*xp*` and `SDF*` and gf180 `*_1`. This knowledge is not in Liberty, so it must come from the overlay.
- Delay cells and clock buffers share the buffer function. Separate them by delay per drive, or by the overlay.

### 4.5 Degradation by library, checked against the design
| Need | ASAP7 | sky130 | gf180 | IHP |
|---|---|---|---|---|
| Compressor tree | FA with inverted outputs; polarity-aware | FA or maj3+xor3 | FA | build from XOR/NAND; 4:2 or prefix structures may win |
| Mux | from AO22, NAND | mux2, mux4 | mux2, mux4 | mux2, mux4 |
| Flop without reset | yes, inverted output: push the inverter through logic | yes | yes | tie reset inactive, pay 6.5 NAND2 |
| Enable flop | mux in logic or clock gate | native | mux or gate | mux or gate (policy) |
| Banking | placeholder cells only: report off by default | none | none | none |
| Wires | RC from override; matter at word level | mostly C | C only | mostly C |

### 4.6 Calibration
Step 0, seconds: parse Liberty; compute FO4, tau, efforts, flop and gate costs, wire constants. Usable analytic model.
Step 1, minutes: characterise about 10 operators at 4-5 widths and 3-5 architectures by running *this tool's own* mapper, not another one, at 2-3 target delays and 2 loads, with wire load from a simple floorplan model. An earlier set of roughly 200 runs here (Yosys, 8 threads) took 11 s on a laptop; the final data set has 290 runs, so this is cheap.
Step 2, hours, optional: run 5-10 small designs through ORFS to route; fit wire length against block area and Rent-like terms, and a stage-to-stage correction with uncertainty per path class.
Step 3: hold out widths and designs; publish the error in the model file; refuse to use a fit whose hold-out ranking is poor.
Re-calibrate when the hash of (inputs, tool version, recipe) changes.

### 4.7 Keeping PDK data separate [proposal]
- The repository holds code, schemas, open-PDK overlays and synthetic fixtures only. A PDK is named by a path given at run time.
- Everything derived from a PDK (parsed cache, fitted coefficients, truth-table match library, mapped netlists, SPEF, learned models) is treated as PDK data. Default location: next to the PDK or in a per-PDK cache directory outside the repository, user-only permissions, keyed by content hash, never the shared system temp directory. Note that Yosys here wrote a merged Liberty cache to the system temp directory: check inherited tools for the same.
- Tag each PDK `open` or `restricted` in its overlay, default restricted. For restricted PDKs, logs, crash dumps and bug reports replace cell names with roles and numbers with ratios (FO4, NAND2), and file paths with the hash. Even ratios can reveal library facts, so exporting should be an explicit command.
- Models trained on several PDKs must not mix restricted and open data; keep one calibration file per PDK.
- CI uses open PDKs only and rejects commits that contain `.lib`, `.lef`, `.db`, or calibration files that lack the `open` tag. Test independence with a renamed ASAP7: scramble cell and pin names and change units; results must be identical. This one test covers most hidden assumptions.

## 5. Evaluation

### 5.1 What makes feedback trustworthy
- Open flows are reproducible but noisy. "Reproducible but Not Robust" [read results and recommendations; https://arxiv.org/abs/2612.09567]: about 1,900 runs. Module order never changed a metric; new signal names moved the effective clock period by up to 8.7%; seeds by about 1-7.5% in ORFS (32% with a rare seed). On ASAP7 the 95th-percentile seed threshold was 1.0-4.7% for clock period, 0.6-2.1% area, 1.0-6.0% wirelength. The best of 10 equivalent runs looks up to 5.1% better by luck. 7 of 28 published gains could not be separated from noise.
- So a feedback report must say "worse", "better" or "no detectable change", never a bare number.

Metrics [proposal]:
1. Pairwise sign accuracy: for pairs of RTL variants whose post-route difference exceeds the noise threshold, how often does the tool predict the right winner? Target >= 90%. This is the headline number.
2. Kendall tau or Spearman across variants *of the same design*. Correlation across different designs is flattered by size.
3. Endpoint criticality: overlap of the predicted and post-route worst 5% of register endpoints, as in RTL-Timer's coverage metric. Target >= 70% to start.
4. Source attribution: does the reported critical operator or line match the post-route path? Sampled by hand.
5. Calibration: do 80% intervals contain the post-route value about 80% of the time?
6. Absolute error for area, clock, power; watched, not headline.

Reference: post-route OpenSTA with extracted parasitics, median of at least 5 (preferably 10) perturbed runs mixing seeds and renamed signals. Build an RTL-variant set: about 10 edits for each of 8-10 designs (pipeline depth, mux coding, resource sharing, adder widths, reset style, memory banking, enable structure).

### 5.2 Turnaround
Measured on this laptop, Yosys + ABC to ASAP7, no timing-driven work: gcd 0.6 s (278 cells); aes 3.6 s (9.9k); tpu N=8 6.4 s (37.8k cells, 3,783 flops); tpu N=16 33 s (157k, 16,271 flops). Runs shared the machine. Runtime grew 5.1x for 4.2x the cells. tpu N=32 took 205 s (641k cells, 67,359 flops), 6.2x the time for 4.1x the cells, so runtime grows faster than size and per-module caching matters.

Targets [proposal]:
| Mode | Budget | Accuracy |
|---|---|---|
| Edit loop: word-level estimate, changed modules only | < 10 s for a 100k-cell block | rank operators and endpoints |
| Synthesis with timing report | < 2 min per 100k cells, < 15 min at 1M, with per-module caching | sign accuracy goal |
| Quick placement check | < 30 min | wire-aware |
| Full route, several seeds | nightly | reference |

### 5.3 Integration with ORFS and OpenSTA [read: synth.tcl, synth_syn.tcl, variables.yaml, Metrics.md]
- Easiest first hook: `SYNTH_NETLIST_FILES` skips synthesis and takes a netlist. Later, add a stage alternative as ORFS already does with `SYNTH_USE_SYN` (OpenROAD's built-in `syn`), which writes `1_synth.odb` and a canonical SDC.
- ORFS already carries four adder architectures plus Booth into later stages (`SYNTH_WRAPPED_OPERATORS`, `SWAP_ARITH_OPERATORS`). Handing over alternatives this way fits our "keep both when unsure" rule.
- ORFS retiming is marked experimental, ignores the SDC and has no equivalence check. `LEC_CHECK` exists; use it on every benchmark.
- Metrics go to `metadata.json`; the QoR gate now compares with a hosted dashboard, not committed rule files. Keep our own baselines locally.
- OpenSTA reads Liberty, SDC, SPEF, VCD and SAIF; has incremental updates, a network adapter for a host netlist, multiple scenes, OCV derates, and queries such as `isBuffer`, `isInverter`, `isClockGate`, `isMemory`, `sequentials`, `testCell`, `footprint` [read: Liberty.hh, README]. **It is GPLv3 or commercially licensed.** Linking it affects our licence; running it as a separate process is the cautious choice until someone decides.
- Use the same SDC everywhere, and generated clock names must survive so that feedback maps to source lines.

### 5.4 Benchmark candidates
Sizes are as published by the cited source; "measured" means my Yosys run.

| Design | Language | Licence | Size | Memories | Stresses |
|---|---|---|---|---|---|
| gcd, aes, jpeg, ibex, riscv32i (ORFS) | Verilog; Ibex SystemVerilog | per design; Ibex Apache-2.0 | gcd 278, aes 9.9k cells measured; jpeg not sized (my file list missed its include directory) | none | sanity, XOR logic, DCT arithmetic, control |
| tpu (ORFS, from LogikBench) | SystemVerilog | MIT | N=8 37.8k, N=16 157k, N=32 641k cells measured | none | MAC arrays, carry-save, regular structure, **scaling** |
| mock-alu, mock-array (ORFS) | Chisel output | in ORFS | small | none | adder architecture choice; mock-array has only a script in `designs/src` at this commit |
| CVFPU (FPnew) | SystemVerilog | Apache-2.0 | 247 kGE in one full configuration (22 nm) | none | wide multiply-add, shifters, leading-zero count, pipeline registers and retiming |
| Snitch cluster | SystemVerilog + generated | Apache-2.0 | 3.3 MGE, 34% data memory | yes: tightly coupled memory, instruction cache | FPUs, interconnect |
| Ara | SystemVerilog | Solderpad 0.51 | 2.46 MGE, 4 lanes, without the scalar core; 575 kGE per lane | vector register file | lanes, muxing, multi-precision arithmetic |
| CVA6 | SystemVerilog | Solderpad 0.51 (plus BSD parts) | 210 kGE core at 1.5 ns (2019 paper); 19.8k flops and 133-136 macros in the Ariane testcases | caches | control, bypass, SystemVerilog frontend |
| Gemmini | Chisel; use generated Verilog, pinned | BSD-style (UC Regents) | 1.03 mm2 in Intel 22FFL with CPU: array 11.3%, SRAM 67.1% | 256 KB + 64 KB | MAC array, memory boundary |
| NVDLA nv_small | Verilog (generated by scripts) | NVIDIA Open NVDLA licence, custom: review it | 64 MACs, 128 KB: 0.55 mm2 at 16 nm including memories (vendor estimate); no gate count found. The MacroPlacement testcase is nv_small partition c only (45,295 flops, 128 single-port 256x64 macros standing in for 64 dual-port ones) | 52 RAM files in `vmod/rams/synth` on the nv_small branch, some dual-port | multiplier arrays, wide muxes, memory mapping, clock gating |
| Vortex | SystemVerilog | Apache-2.0 | no gate count found; has its own Yosys and ASAP7 scripts | caches, register files | wide SIMD muxing, scheduling, FPU |
| mempool_group (ORFS, Nangate45) | SystemVerilog | Apache-2.0 | 12 MGE; 360,724 flops; 324 macros | yes | interconnect, wire domination, capacity |
| swerv_wrapper, BlackParrot, coralnpu, tage_update (ORFS) | Verilog/SystemVerilog | VeeR Apache-2.0; BlackParrot BSD-3 | BlackParrot quad 214,441 flops, 220 macros | fakeram | CPU control, large branch tables |

Sources: FPnew https://arxiv.org/abs/2007.01530 ; Ara https://arxiv.org/abs/1906.00478 ; Snitch https://arxiv.org/abs/2002.10143 ; CVA6 https://arxiv.org/abs/1904.05442 ; MemPool https://arxiv.org/abs/2303.17742 ; Gemmini https://arxiv.org/abs/1911.09925 ; NVDLA https://nvdla.org/primer.html ; flop and macro counts https://github.com/TILOS-AI-Institute/MacroPlacement . Papers were searched for size figures, not read in full.

Tiers [proposal]:
- **Small** (every commit, minutes): operator microbenchmarks, gcd, aes, jpeg, ibex, tpu N=8, CVFPU FMA slice. ASAP7 every commit; sky130, gf180 and IHP daily as the check on PDK independence.
- **Medium** (nightly): CVFPU full, CVA6 (already in ORFS for ASAP7), tpu N=16, swerv_wrapper, one Ara lane, Vortex single core, NVDLA partition m (MAC array) and partition c (buffer and control), Snitch core complex.
- **Large** (weekly or release): Gemmini 16x16, full NVDLA nv_small, Snitch cluster, Ara 4-lane, BlackParrot quad, mempool_group. Synthesis always; routing only when it fits.

Gemmini and NVDLA are good choices with one caution: much of both is SRAM, so report standard-cell logic separately and use identical macro models. Start with tpu, CVFPU and NVDLA partition m, which show arithmetic quality without that problem.

EPFL and IWLS suites: use them only for the gate-level engine and for best-known results. They have no words, registers, clocks or memories, so they cannot test the main idea.

### 5.5 Reference points without commercial tools [proposal]
1. Best known results: EPFL best-result tables (LUT-6 size and depth) for the logic engine. https://epfl.ch/labs/lsi/page-102566-en-html/benchmarks
2. Constructed optimum: LEKO/LEKU circuits with a known small solution. Mapping alone was 3-22% above optimal, while full flows were about 70x worse on LEKU [search; LUT mapping, FPGA]. The ASP-DAC 2017 exactness study constructs provably depth-optimal circuits [read the abstract]. https://github.com/minkovich/LEKO_LEKU , https://si2.epfl.ch/~demichel/publications/archive/2017/2017_aspdac_2.pdf
3. Exact synthesis for small blocks: SAT-based optimum for functions of up to 5-6 inputs, small compressors and prefix networks [memory].
4. Long runs: keep a "best seen" archive per design, PDK and clock from hours-long high-effort searches over recipes, architectures and seeds. Report the gap of the normal run to that archive. Compare against a null tuner with the same number of runs.
5. Bounds: a prefix adder of n bits satisfies size + depth >= 2n - 2 [memory]; clock period >= the maximum cycle ratio using minimum operator delays (retiming bound); area >= flop bits after redundancy removal x the smallest usable flop + macros; continuous-sizing relaxation as a lower bound for a fixed netlist. State which are proofs and which are estimates.
6. Expert implementations: hand-instantiated structures for multipliers, MACs and FPU slices, mapped by the same mapper.
7. Open baselines at pinned commits: ORFS default Yosys, Yosys with wrapped operators, OpenROAD `syn`.

### 5.6 Published open versus commercial numbers (context only)
| Source | Result | Caveat |
|---|---|---|
| ForgeEDA [read the table] https://arxiv.org/abs/2505.02016 | Yosys 1.20x delay, 1.77x area against DC `compile_ultra` | geometric mean, 16 designs, post-synthesis |
| DVCon paper [read in part] https://dvcon-proceedings.org/wp-content/uploads/74522.pdf | Yosys area 1.24x at 130 nm, 1.49x at 40 nm; 1.54x and 1.77x cells | small RISC-V blocks, old version |
| Basilisk [web-fetch summary] https://arxiv.org/abs/2405.04257 | tuned Yosys: 1.8 to 1.1 MGE, 182 to 51 levels; within 50% of a commercial tool | one 130 nm design |
| HEP comparison [web-fetch summary] https://arxiv.org/abs/2512.06122 | open flow +113% and +53% area, +233% and +118% power | two small digital blocks, whole flow, 50 MHz |

They differ in versions, constraints and libraries and must not be averaged.

### 5.7 Method and pitfalls
- Fix tool commits, PDK hashes, SDC, floorplan and macro models. Same SDC for both sides; sweep the clock and compare area-delay curves, not one point. A slack number at a loose clock says nothing.
- Report effective period (target minus worst slack), TNS, standard-cell area without macros and fill, total power with stated activity, wirelength, DRC count, runtime and memory.
- Paired comparisons on equivalent inputs; medians and per-design results before any mean; show regressions; count failures.
- Geometric mean over design *families*, or tpu-like designs will dominate.
- Common traps: comparing post-synthesis timing without wires; different `dont_use`; ORFS repairing a bad netlist and hiding the difference (record before and after repair); memories turned into flops on one side only; unchecked equivalence; ASAP7 FF corner by default (ORFS sets `CORNER ?= BC`), while a calibration may use TT; tuning on the test set. Keep 3-4 designs held out.

## 6. Coverage of sources
Read in full: ORFS `synth.tcl`, `synth_syn.tcl`, `synth.sh`, the tpu PE.
Read in part (relevant sections or searched passages): "Reproducible but Not Robust", MasterRTL, RTL-Timer, PigMAP, ForgeEDA, DVCon, Fusion Compiler paper, XLS delay document, size figures in the design papers, NVDLA primer table, `variables.yaml`, `Metrics.md`, `Liberty.hh`.
Skimmed or summary only: LevelSyn, DAG orchestration, MBFF clustering, exactness study, Basilisk, HEP comparison.
Search summaries only: Genus, Synopsys datapath and multibit documents, LVF, LEKO/LEKU gap figures.
Memory: items marked as such.

## 7. Not verified
- No place and route was run. OpenROAD and OpenSTA are not installed here, so nothing above measures synthesis-to-route correlation; the 90% and 70% goals are proposals.
- Section 3.4 has no wires; ASAP7 adder ranking with wires is the first thing to redo.
- Vortex size; full nv_small and Gemmini cell counts on ASAP7; whether each candidate elaborates cleanly.
- NVDLA licence terms beyond the opening paragraph.
- LVF handling and any proprietary-PDK behaviour.
- Vendor claims in section 2.
