# Yosys and sv-elab: notes for a new RTL synthesis tool

Sources: `yosys` ad144c70 (0.73-dev, 2026-12-28), `sv-elab` 906dd8b5 (2026-12-24). Paths are relative to each repo root.
Experiments: installed Yosys 0.72+post (ce77108c), slightly older than the source, without `read_slang`.

Labels: **[R]** read in source. **[X]** run on the installed binary. **[G]** grep only. **[I]** inference. **[M]** memory.
Line numbers prefixed with ~ are approximate.

Target use: an open-source-based flow that gives RTL engineers feedback. Priorities: SystemVerilog coverage, turnaround, provenance, and QoR that tracks reality.

## 1. SystemVerilog coverage

### Built-in frontend (`read_verilog -sv`) [X]
One small probe per feature. The first syntax error stops the file, so each failure shows one unsupported construct, not a full list.

| Works | Fails |
|---|---|
| interface + modport, interface arrays, enum cast, immediate assert | type parameters; `bind`; concurrent SVA; unpacked struct; assignment pattern `'{x:.., default:..}`; streaming `{<<{}}`; `inside`; parameterized class functions; `import` in module header; `break`; `foreach`; package function using `return` |

It is not usable for industrial SystemVerilog.

### sv-elab (slang-based) [R unless marked; nothing was run]
- slang does parsing, typing and elaboration, so packages, type parameters, interfaces and `bind` are resolved before sv-elab sees the design [I for `bind` and type parameters: no sv-elab-specific handling or test found, G].
- Tests exist for break, foreach, modports, interface arrays, hierarchy with interfaces, assignment patterns, memories, `$readmem`, async patterns [file names only].
- SVA: only `[disable iff] <boolean expr>` with a single-edge clock. Sequences and implication are rejected, repetition too (`src/yosys_plugin/sva.cc` 23-95). `--ignore-assertions` skips them, which is what a feedback flow needs.
- Errors rather than silent acceptance: 99 `DiagCode` definitions [G count], messages in `src/diag.cc` 168-361. Limits visible there: no interface port on a kept module boundary unless it is a modport or the module is dissolved; no hierarchical reference across a kept boundary; no inout on an inlined module; no mixed blocking and non-blocking assignment to one variable; no UDPs except as blackboxes; at most 2 async load branches; unroll limit.
- Hierarchy: the default **flattens during elaboration** (`should_dissolve`, `src/slang_frontend.cc` 3755 ff). `--keep-hierarchy` and `--best-effort-hierarchy` exist. This matters for incremental use (section 3).
- slang instance caching is used through `getCanonicalBody` (`slang_frontend.cc` 520).

### What sv-elab preserves or infers compared with the built-in frontend
| Topic | Built-in | sv-elab |
|---|---|---|
| `arr[idx]` | `$mul` by stride + `$shiftx` [X] | range/base/stride resolver, emits `$bmux`/`$demux`; `$shiftx`/`$shift` for bit-level selects (addressing.cc) [R] |
| unique/priority **case** | full/parallel attributes | same (statements.h ~841-844) [R] |
| unique/priority **if** | kept as attributes [X] | **dropped**: `handle(ConditionalStatement)` never reads `cond.check` (statements.h ~788 ff) [R] |
| Registers | recovered later by proc_dff/proc_arst | recognised in the frontend, emitted directly; `always_ff`/`always_latch` intent diagnosed [R] |
| Enum/struct type info | string attributes nobody reads | none exported [G] |
| Names | hdlname on flatten | hdlname plus struct/array subfield names (naming.cc) [R] |
| Memories | from memory declarations | any unpacked-dimension variable is a candidate; `--no-implicit-memories` [R] |

sv-elab has a backend-neutral builder (`BackendGraphBuilderBase`, slang_frontend.h ~703-808) and a build without Yosys. Its README names OpenROAD's integrated synthesis (`OpenROAD/openroad/syn`) as a user. That tool's README says it always flattens, does not map latches, and offers `-reduce_name_loss` and `-naming_threshold` to trade QoR for names; its IR derives from prjunnamed. It is the closest existing design to ours.

## 2. Source provenance

### Mechanism [R]
- `src` is a hash-consed set of file:line.col ranges with merge (`kernel/srcpool.h`). It has no record of which transform made a cell, nor any weighting. Flatten adds `hdlname`, optional `scopename`, and `$scopeinfo` cells.
- Classic `abc.cc`: BLIF carries no source data. On return only **wires** whose names map to an original wire get `src` (abc.cc ~1514-1520); mapped logic cells are created without it (~1625-1645).
- `abc_new`: with scratchpad `abc9.locations`, aiger2 writes name/source per literal (`backends/aiger2/aiger.cc` 1429-1438) and `abc_ops_reintegrate.cc` 447-488 attaches them. Partly free text ("containing signal ...", "defined in ...") inside `src`.

### Measured on picorv32, flattened, `-nofsm` [X]
| Stage | Logic cells with src | FFs with src |
|---|---|---|
| before ABC | 4234/6475 (65%) | 563/1597 |
| after default `synth` (generic gates) | **0/7981** | 562/1596 |
| sky130, `abc` | **0/4337** | 563/1597 |
| sky130, `abc -dress` | 0/4337 (dress only recovers net names) | 563/1597 |
| sky130, `abc_new` + `abc9.locations` | 2651/6605 (40%), mean 3.9 locations, max 37 | 563/1597 |

- 1024 of the 1034 FFs without src are the `cpuregs` memory: memory-to-FF mapping drops it.
- `recover_names` finds candidates by simulation and proves them by SAT; it recovers net names, not cell provenance (log text read, body not).

Conclusion: mapping area or delay back to RTL lines needs provenance designed in, including through the mapper.

## 3. Runtime and incremental turnaround

### Measured [X] (14 cores, generic gates, N flattened picorv32 copies, `-nofsm`)
| N | cells | wall s | CPU s (user) | peak RSS |
|---|---|---|---|---|
| 1 | 9,587 | 1.09 | 2.9 | 77 MB |
| 4 | 38,566 | 3.70 | 11.1 | 204 MB |
| 16 | 153,081 | 15.9 | 46.2 | 750 MB |
| 48 | 459,424 | 48.9 | 145 | 2.27 GB |

At N=16, `-d` attributes 78% of pass time (47 s, apparently CPU including child processes) to `abc`, then opt_expr and opt_clean at 6% each.

About linear: roughly 9.4k cells/s wall and 5 kB/cell, with average use near 3 to 3.5 cores of 14. Replicated small cores are a kind case: no large cones, no big datapaths. Extrapolating gives minutes per million cells [I]; not measured beyond 0.46M cells.

### Structure
- Threading [G for the list, R for abc.cc and opt_merge]: opt_clean, opt_merge (only from about 2000 cells, `opt_merge.cc` 378), and abc jobs per module/clock domain (abc.cc 2241-2245). Everything else is single-threaded.
- `opt` is a whole-design fixpoint driven by one global flag, and pass workers rebuild SigMap/ModIndex per module. There are no preserved or incremental analyses.
- No change-driven re-synthesis found: no per-module result cache or design diff [G on CHANGELOG and passes; `libcache` caches Liberty only]. Flattening by default in sv-elab removes the natural reuse unit.
- `abc_new` processes modules one at a time, in dependency order.

### Reliability finding [X]
`synth` on `tests/functional/picorv32.v` **aborts** in 0.72+post during `fsm_extract`: `Assert cell->hasPort(ID::Y) failed in kernel/consteval.h:136`. Runs above use `-nofsm`. At ad144c70 the same place is `if (!cell->hasPort(ID::Y)) return false;`, so it looks fixed; not tested there.

## 4. QoR against reality

### Process information [R]
- `synth` takes no Liberty, clock or constraint. All coarse choices (sharing, adder and multiplier architecture, FSM encoding, memory mapping) are process-blind.
- `abc -liberty`: libraries are merged into one SCL (abc.cc ~1040-1058), so several files mean more cells, not corners. `-D` is one global delay target. `-constr` holds one driving cell and one load for all I/O. Buffering and sizing run **only** with `-constr` (script at abc.cc:33, chosen at 1091).
- `dfflibmap` picks FFs by area, then pin count; no setup, clk-to-q or drive.
- SDC: experimental `passes/cmds/sdc/sdc.cc` resolves get_pins/get_nets/get_ports; `sdc_expand`/`opensta` call OpenSTA to expand it. I saw no path into mapping [I].
- `timeest` (AIG-based) and `sta` (specify arcs) exist; neither drives optimisation, as far as I read.
- Missing: multi-corner, multi-clock targets, boundary slews, placement-aware wires, Vt choice, and feedback from mapping to coarse passes.

### Measured on sky130_fd_sc_hd tt [X]
`abc -liberty -constr` (inv_2 driver, load 10.0), ABC `stime` result. One library, small blocks, no placement or OpenSTA check.

| Design | Flow | Area | Delay ps |
|---|---|---|---|
| add32 | default `synth`, then map | 975 | 5286 |
| add32 | `-noabc`, then map | 1067 | 4999 |
| add32 | `-noabc`, `-D 500` or `-D 5000` | 1013 | 5926 |
| add32 | `-noabc`, Kogge-Stone | 1280 | 4579 |
| add32 | `-noabc`, Kogge-Stone, `-D 500` | 1230 | 4591 |
| 16x16+32 MAC | default `synth`, then map | 9512 | 5840 |
| MAC | `-noabc` | 9469 | 6288 |
| MAC | `-noabc -D 500` | 9265 | 6688 |
| MAC | `-noabc -booth` | 8685 | 6203 |
| MAC | `-noabc -arith_tree` | 9523 | 7067 |
| MAC | `-noabc -booth -arith_tree -D 500` | 8313 | 8434 |

- **Setting a delay target made these results slower**, and 500 and 5000 ps gave identical add32 results. `-D` also swaps `dretime` for `dretime; retime -o {D}` (abc.cc 1094-1100); I did not isolate the cause.
- `arith_tree` cuts unit depth but was slower here. Unit-depth models do not predict mapped delay.
- Gate depth misleads as well. Default `synth` turns the 32-bit adder from depth 18 (220 cells) to 57 (172 cells), yet mapped delay is only 6% worse.
- An RTL engineer would therefore see options reorder unpredictably. Feedback needs a real timing model and calibration against placed results.

### Representation decides results [X]
- Byte select `d[i*8+:8]`: `$bmux`, 482 cells after default synth. The same function through an array of wires: 31 `$eq` + `$pmux`, 558 cells.
- `s ? a*b : c*d`: 1384 cells by default, **714** with `-noalumacc` or with `share` run before `alumacc`. `alumacc` (synth.cc:304) runs before `share` (308) and turns `$mul` into `$macc_v2`, which `share` does not merge: even `share -aggressive` after `alumacc` left two `$macc_v2` [X]. HEAD has the same pass order.
- `s ? a+b : c+d`: 361 cells by default, 228 with `share -aggressive` before `alumacc`.

## 5. RTLIL data model [R]
- Module (`kernel/rtlil.h` 1495): dicts of wires, cells, memories, processes, plus an alias list `connections_`. Signals are untyped bit concatenations (SigChunk 667, SigBit 694, SigSpec 772). SigMap resolves aliases.
- Wire 1952: width, offset, direction, `is_signed`. Memory 2004: width, offset, size. Cell 2019: type, ports, parameters.
- Processes: CaseRule 2101, SwitchRule 2119, MemWriteAction 2136, SyncRule 2145, Process 2157.
- State 39-46: one `Sx` for both unknown and don't-care; `Sa` only in case patterns.

| Information | Where it is lost or awkward |
|---|---|
| Signedness | A property of cell parameters, not values. `frontends/ast/genrtlil.cc` 79-130. A signed struct member became a hand-built sign-extension concat into a 16-bit `$mul`, hiding the 8x8 multiply [X] |
| Arithmetic width | genrtlil.cc 1863 uses max(left, right, context). Natural-width code is under `#if 0` at 1850. `wreduce` recovers MSBs only |
| Enums | `frontends/ast/simplify.cc` 182-237 writes string attributes. No consumer in passes/kernel/backends [G]; `fsm_detect` ignores them [R] |
| Structs/arrays | simplify.cc ~2550-2586: members become bit ranges, `wiretype` remains. Index by `$mul`+`$shiftx`, undone by peepopt |
| full_case | genrtlil.cc 726 ff: default branch assigns x. "Cannot happen" becomes data x, not an assumption |
| parallel/unique | consumed in proc (`passes/proc/proc_mux.cc` 430-540), survives only as `$pmux`. "Undefined for multi-hot select" is [M] |
| Don't-care | abc.cc 1152-1153 replaces undef with zero at the mapper |
| Hierarchy | flatten copies contents; keeps hdlname/scopeinfo. `keep_hierarchy -min_cost` is a fixed gate estimate |
| Provenance | section 2 |

## 6. `synth` flow (`techlibs/common/synth.cc` 267-357)
Coarse: proc; [flatten]; opt_expr; opt_clean; opt -nodffe -nosdff; fsm; opt; wreduce; peepopt; [booth]; alumacc; [arith_tree]; share; opt; memory -nomap. Fine: opt -fast -full; memory_map; opt -full; techmap; opt -fast; abc without Liberty; opt -fast; check.

- **proc**: clean, rmdead, prune, init, arst, rom, mux, dlatch, dff, memwr. Decision trees to `$mux`/`$pmux`, sync rules to FFs.
- **opt**: opt_expr, opt_merge, then a loop of opt_muxtree (known-select propagation, no SAT), opt_reduce, opt_merge, opt_share (-full), opt_dff (enable/reset inference, optional SAT), opt_hier, opt_clean, opt_expr.
- **wreduce**: worklist trimming of MSBs from extension and unused outputs. No range analysis, no LSBs. The signed-to-unsigned branch at 342 looks unreachable [I].
- **peepopt**: muldiv, shiftmul, shiftadd, shiftpow2, bmuxarith. C++ matchers; pmgen deprecated.
- **share**: activation patterns through muxes, SAT proof of exclusivity, loop check, first workable partner. Mul/div/mod/shift/memrd by default. No timing or area cost.
- **alumacc**: chains to `$macc`, simple sums to `$alu`, compares merged with a matching subtraction. `drop_plain_macc` applies only with `-macc-only` (632-642).
- **maccmap**: greedy 3:2 packing, no arrival times. **booth**: radix-4, opt-in.
- **arith_tree** (0.65+): 3:2 or 4:2 trees, FMA-style fusion, ripple or prefix final adder by fixed thresholds; all inputs start at depth 0. **mcm** (0.70+) and **opt_balance_tree**: not called by any script [G].
- **fsm**: detects registers with constant next states compared with constants; auto recode is one-hot under 32 states, else binary. No process input.
- **memory**: port merging, widening, SAT exclusivity. Generic `synth` does not call `memory_libmap`, so **memories become FFs**; memory macros need a user-written memlib. `memory_libmap` has a real cost heuristic over a declarative library.
- **techmap**: Brent-Kung `$lcu` by default; Kogge-Stone, Han-Carlson, Sklansky chosen by hand with `-extra-map`.
- **clockgate**: groups FFs by clock and enable, `-min_net_size`; picks one ICG per clock polarity from Liberty by fewest test pins, then area. No activity data, and test pins are tied low.
- **abc_new**: XAIGER2, submodules as boxes with derived timing arcs, so timing crosses hierarchy. Experimental.

## 7. Side notes
- UPF: no support found in passes, kernel or common techlibs [G]. Liberty reading mentions retention cells only.
- Scan/DFT: no scan insertion found [G]. `dft_tag` is information-flow tagging, not scan.
- Multibit flops: no banking pass found, and `dfflibmap` looks only at `ff`/`latch` groups, not `ff_bank` [R for dfflibmap, G for the rest].
- Retiming: ABC `dretime` is in the scripts, but FFs reach ABC only with `-dff`.
- ECO: none found [G]. `fsm_recode` can write a Formality file.

## 8. Weaknesses, and what to keep
Weak: (1) the ABC boundary loses words, don't-cares, names and source; (2) coarse passes are process-blind with fixed thresholds; (3) pass order destroys options (share/alumacc); (4) FFs are chosen outside timing optimisation; (5) whole-design fixpoints and rebuilt indexes, with little threading and no incremental mode.

Keep: a small word-level cell set, readable text dumps, scriptable passes, hash-consed src sets, `$scopeinfo`, SAT sharing with budgets, compare/subtract merging, declarative memory library, `abc_new` boxes, sv-elab as frontend.

## 9. Lessons for our IR
1. Provenance is a core field: source set plus transform history, carried through mapping and memory lowering, with rules for splitting cost among sources. Structured data, not text.
2. Module results are cacheable by content hash; hierarchy is kept as a reuse unit even when optimisation crosses it.
3. Typed values: signedness, enum legal sets, struct and array layout with stride.
4. Separate unknown, don't-care, and assumed-impossible. Facts such as one-hot and value range persist to mapping.
5. First-class indexed select, multi-operand sum/MAC, compare, and priority/parallel select. Keep alternatives (shared or not, adder type) open until mapped timing is known.
6. One driver per value, with incrementally maintained analyses.
7. A process model available to every pass: Liberty, corners, clocks, loads, wire estimate, memory macros.

## 10. Not verified
- sv-elab output: no build or run. Its coverage claims are from code, diagnostics and test names. builder.cc and most of slang_frontend.cc were not read.
- Experiments used 0.72+post, not HEAD. No OpenSTA, placement or commercial reference. No run on Gemmini or NVDLA.
- Behaviour above 0.46M cells, or on designs with large cones or datapaths.
- "No support" statements marked [G] rest on keyword searches.
