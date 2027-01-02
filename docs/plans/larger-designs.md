# Plan — Larger designs: from single modules to an accelerator

**Status:** Active.

## Goal

Take the prototype from single modules to a design such as Gemmini or the small NVDLA configuration. That needs memories, hierarchy and caching. It also needs the word-level clean-up that the evaluation showed we lack. This continues [Decision 0001](../architecture/decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Prerequisites

- Done: the [first prototype](archive/first-prototype.md) is finished.
- Done: Decision 0001 is accepted.
- Done: a maintainer accepted NVDLA's licence for benchmarking, on 2026-12-31. Its RTL and netlists stay out of this repository.

## Where things stand (2026-12-29)

- WS1 is done, and routing confirmed it.
- WS2 is done, apart from a few later items. Memories become flops or RAM macros, and RTL can also instantiate macros.
- Of the 250 circuits in LogikBench, 186 import, up from 147. None of the others fails because of a memory. Most of them use gate primitives, which the importer rejects.
- The importer flattens every design, and nothing is cached.

## Workstreams

### WS1 — Word-level clean-up

**Status:** Done on 2026-12-29.

In the first prototype, nested `case` and `if` logic reached ABC much larger than it should be. For `ibex_compressed_decoder` we started with 4578 AND gates and Yosys with 1896, and ABC didn't make up the difference. It was the one module that stayed larger after routing when it aimed for the speed of Yosys, by 14%.

- Done: remove select branches that can't be taken, and share equal ones. See [mapping](../architecture/mapping.md#lowering).
- Done: recognise a rotate written as two shifts. Ours were over 30% larger than those of Yosys.
- Dropped: turning mux chains into `priority` nodes in a pass over the IR. Working on single bits during lowering also finds values that are only partly equal, and conditions that share gates.

Medians of five shuffled runs on ASAP7 before placement, as our result divided by that of Yosys:

| | Delay at full speed | Area at equal speed, before | Area at equal speed, now |
|---|---|---|---|
| `ibex_compressed_decoder` | 0.93 | 1.14 (after routing) | 0.73 |
| `rotl` | 0.79 | 1.34 | 0.76 |
| `rotr` | 0.83 | 1.38 | 0.75 |

Medians of five shuffled runs on ASAP7 after routing, at equal speed. No delay differs by more than the noise:

| | Our area divided by that of Yosys |
|---|---|
| `ibex_alu` | 0.78 |
| `rotr` | 0.79 |
| `ibex_compressed_decoder` | 0.80 |
| `rotl` | 0.80 |
| `ibex_multdiv_slow` | 0.82 |
| `ibex_fetch_fifo` | 0.89 |
| `ibex_load_store_unit` | 0.91 |
| `ibex_id_stage` | 1.03, within the noise |

At full speed, routed the same way. A `~` marks delays whose ranges overlap, so they may not really differ:

| | Our delay divided by that of Yosys | Our area divided by that of Yosys |
|---|---|---|
| `rotr` | 0.85 | 0.91 |
| `rotl` | 0.85 | 0.92 |
| `ibex_alu` | 0.91 | 1.17 |
| `ibex_fetch_fifo` | 0.93 ~ | 1.11 |
| `ibex_compressed_decoder` | 0.97 ~ | 0.83 |
| `ibex_load_store_unit` | 0.97 | 0.97 |
| `ibex_id_stage` | 0.97 ~ | 1.07 |
| `ibex_multdiv_slow` | 0.98 ~ | 0.87 |

We also tried keeping an inner select apart if it's ready before the condition around it. Over eight Ibex modules it changed delay and area by about 1%, within the noise, so we left it out.

**Exit criteria:**

- Met: `ibex_compressed_decoder` and the LogikBench rotators are no larger than those of Yosys at equal speed, beyond the noise.
- No other module in the evaluation gets clearly worse, and all of them still pass the equivalence and origin checks.

### WS2 — Memories

**Status:** Done on 2026-12-29, apart from what's marked as later. Memories work from RTL to netlist, built from flops or from RAM macros.

- Done: add memories to the IR, with ports, masks and the result of reading and writing one address at once. See [Decision 0003](../architecture/decisions/0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md).
- Done: recognise them in the importer. The RAMs that LogikBench takes from `lambdalib` are ordinary RTL, so they go the same way.
- Done: treat RAM macros as black boxes with timing from Liberty. See [Decision 0004](../architecture/decisions/0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md).
- Done: choose between macros and flops, from descriptions of the macros and the area of each. See [Decision 0005](../architecture/decisions/0005-describe-a-ram-macro-with-ordinary-rtl.md).
- Later: arrays with several dimensions as one memory.
- Later: memories built from latches, and macros with test pins.

We simulated the 39 circuits that newly import against their RTL with `importer/tests/check_logikbench.py`, and 37 match. The other two, `koios/lstm` and `koios/spmv`, access words past the end of an array. Verilator wraps those writes, and the standard ignores them. Both match once the RTL guards such accesses.

Random inputs don't exercise every design. In `large/vortex`, `large/rocket`, `large/blackparrot` and `blocks/hft`, few output bits ever change, so those results are weak.

`riscv32i` from OpenROAD-flow-scripts is a RISC-V core with four RAM macros. Before placement on ASAP7, in five shuffled runs, its delay was 0.82 of that of Yosys with 1.03 of the area. At equal speed, the area was 0.90. It passes simulation when its memories start with known contents. Its proof didn't finish in 7 minutes.

After routing, over five runs of each, ours was clearly faster and the areas overlapped:

| `riscv32i` | Ours | Yosys | Ratio |
|---|---|---|---|
| Delay | 949 ps (933 to 981) | 1025 ps (1009 to 1073) | 0.93 |
| Area without the RAMs | 1490 (1285 to 1646) | 1416 (1400 to 1528) | 1.05 |

With a description of the ASAP7 RAM `fakeram7_256x32`, whose area is 344, two single-port RAMs of LogikBench with 1024 words of 16 bits (`ramspwf` and `ramspnc`) become four macros each, with about 20 of area around them. A memory of 256 by 32 bits took an area of 5273 when it was built from flops with one quick recipe. Our estimate for that is about 4500. The two memories in `cache` stay flops, because one reads and writes different addresses at once, and the other has no register behind the read.

**Exit criteria:**

- Met, with the limits above: all LogikBench circuits that fail only because of memories import, and pass simulation against their RTL.
- Met: a design with a macro goes through routing.

### WS3 — Hierarchy

**Status:** In progress. Designed in [Decision 0006](../architecture/decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md). Steps 1, 2, 4 and 5 are done, and so are the naming in step 3, the sizing in step 6 and a first policy for step 7.

1. Check the connections between modules, and add an inliner that `synth map` uses for every instance. Loops, clock crossings and resets are checked on an inlined copy of the design, so they're found exactly as in a flat one.
2. Let the importer keep instances, behind an option. sv-elab has an experimental mode for this. The kept design, inlined, has to be equivalent to the flat import.
3. Give modules with the same content one name, and flatten the instances that can't be kept. Left to do: hierarchical references and ports used as reset values, which are errors today.
4. Prove equivalence one module at a time. Done: `check_netlists.py` does this for every netlist that keeps modules. All of `gemm_layer` is proved, and all of `ibex_core` but the module with the multiplier.
5. Map kept modules separately, link them for timing, and write a hierarchical netlist. Modules that make a clock are inlined. We first wanted the `pin` of a module to be a clock or reset in the file. That was dropped, because a module that only passes a clock on never uses its input as one, so its type would still be unknown.
6. Give each module the arrival times, required times and loads of its instances. Done: sizing uses all of them, and ABC gets the arrival times. With that and a fix to buffering, the area of `ibex_core` with seven modules kept at 1300 ps fell by 14%. ABC still doesn't know when outputs are needed.
7. Decide what to inline. Engineers can list the modules to keep in a file, or give a number of levels. Or the tool decides: `--keep-from` sets how small is too small, and modules on slow paths are inlined unless that makes too many copies. Left to do: arithmetic that would merge across a boundary, a number for what each boundary costs, and finding modules on slow paths before they've been mapped.

[Results with modules kept](../architecture/mapping.md#modules) are in the mapping reference. On `gemm_layer`, keeping modules is 27 times faster than flat and costs 18% in delay, when both use one recipe. With all recipes it reaches 423 ps, down from 838 ps. Most of that came from buffers: the reset drove one pin on each of 400 modules, without any.

First result on 2026-12-29: `ibex_core` was imported with 33 instances, inlined and mapped on ASAP7. It was 4% faster and 0.6% larger than the flat import, before placement. That's one run of each, so it may only be the order of things in the file.

**Exit criteria:**

- `ibex_core` with its hierarchy kept is within the noise of the flattened one, or the cost of each boundary is reported.

### WS4 — Caching and run time

**Status:** The cache is there, and `--effort quick` for runs after an edit. Results and times are in the [mapping reference](../architecture/mapping.md#cache). Incremental timing hasn't started, and there's no target for the time yet.

- Cache results by the content of a module, its constraints and the technology, so that an edit only redoes the modules that it changes.
- Reuse the work of ABC when only the clock period changes.
- Make timing incremental.

**Exit criteria:**

- After an edit to one module, a repeated run gives the same result as a clean one.
- The time for that is measured, and a target is agreed with the engineers who would use it.

### WS5 — Accelerators

**Status:** In progress. The compute array of Gemmini maps, see [Modules](../architecture/mapping.md#modules). The array for full speed needs more than 15 GB to route. The small NVDLA from LogikBench maps too. Its memories and controllers take the place of the rest of Gemmini, which was dropped on 2026-12-31 because LogikBench has better designs for that.

- Prove the netlist of the small NVDLA, compare it with Yosys and route it.
- Compare with Yosys and ABC after routing, as the first prototype did. Do it on GT2N as well as ASAP7, starting with one threshold voltage. See the [notes on GT2N](../research/process-aware.md#11-inventory-of-open-libraries-measured-typical-corner-unless-stated).
- Check on RTL variants of real modules how often we pick the winner, and whether pairs within 2% are really too close to tell. On ten small functions we predicted 21 of 24 clear differences.

One tile of the array, with four processing elements, on ASAP7 on 2026-12-30. These are medians of five shuffled runs with the cells that OpenROAD-flow-scripts allows. Yosys used its best of three adders, Kogge-Stone:

| | Our delay, ps | Yosys delay, ps | Our area | Yosys area |
|---|---|---|---|---|
| Full speed, before placement | 578 | 833 | 343 | 333 |
| Full speed, after routing | 651 (634 to 657) | 825 (785 to 912) | 422 (398 to 491) | 426 (411 to 439) |
| Aiming for the speed of Yosys, after routing | 711 (701 to 742) | 826 (789 to 909) | 234 (217 to 254) | 407 (398 to 424) |

The whole array, with 1024 processing elements, before placement and with the same cells. These are single runs. Ours keeps the tiles, and Yosys maps the array flat:

| | Delay, ps | Area | Time |
|---|---|---|---|
| Ours, full speed | 644 | 116,492 | 1 minute |
| Ours, `--period 700` | 699 | 89,432 | 1 minute |
| Ours, `--period 800` | 798 | 61,700 | 1 minute |
| Ours, aiming for the speed of Yosys | 914 | 61,551 | 30 s |
| Yosys, full speed, Kogge-Stone adders | 1043 | 84,932 | 21 minutes, with other jobs running |
| Yosys, full speed, its default adders | 1071 | 86,510 | 21 minutes, with other jobs running |

The times are from 2026-12-30. The delays and areas of ours are from 2026-12-31, after #25. Before that, full speed was 652 ps with an area of 117,566, and aiming for the speed of Yosys gave 849 ps with 61,427.

The array was also routed, once for each of these netlists. Ours aiming for the speed of Yosys was mapped before #25, and ours with `--period 700` after it:

| | Ours, aiming for the speed of Yosys | Ours, `--period 700` | Yosys, full speed |
|---|---|---|---|
| Delay between registers, ps | 795 | 758 | 1027 |
| Delay with ports, ps | 795 | 758 | 1034 |
| Cell area | 61,555 | 98,619 | 95,195 |
| Gates and registers | 480,745 | 840,488 | 790,591 |
| Clock period for the flow, ps | 782 | 524.5 | 782 |

Aiming for the speed of Yosys, ours is 23% faster with 35% less area. With `--period 700` it's 26% faster with 4% more area. So the last 5% of speed cost 60% more area, and the slower one is the better choice for most uses. Our two netlists had different periods in the flow, so part of that difference comes from the flow. None of the three met its period, and none has violations of hold times or design rules. Ports get the clock as late as registers do: about 400 ps in our array and 515 ps in that of Yosys. An earlier run assumed 36 ps for both, so the flow worked on paths to the outputs that only looked slow. With the right latency, both came out 1 to 3% faster with the same area, which may be noise. The report of the flow runs out of memory for the array from Yosys and for ours with `--period 700`, so OpenSTA timed all three. It agrees with the flow on the one where that finished.

First result for the small NVDLA on 2026-12-31, with `--keep-from 300 --period 1000 --effort quick`:

| Delay | Area | Of that, RAMs | Cells | Time | Peak memory |
|---|---|---|---|---|---|
| 999 ps | 185,200 | 85,965 | 849,745 | 10 minutes | 9.6 GB |

- It uses commit `771f20cc` of the design, as LogikBench packages it, without its FPGA models for the three largest kinds of RAM. Those are replaced by made-up macros with one read and one write port, because ASAP7 has none. Their size and timing aren't from any process, so these numbers can't be compared with others.
- The top module has 202,775 cells of its own, because the modules around it have little logic themselves and are inlined.
- About two thirds of the time go into `Kit.refine`. The results of ABC came from a cache.
- **Proof:** of the 129 modules below the top, 121 are proved and none is wrong. Eight ran out of time: seven with a lot of arithmetic after 1 to 7 minutes, and `NV_NVDLA_CSC_dl` after 30. With an error planted in each of 115 proved modules, all 115 proofs failed as they should. The top module isn't proved.

Compared with Yosys and ABC on the same day, with one run each, the same cells and RAMs, before placement, and timed by OpenSTA:

| | Ours, `--period 1000` | Ours, at the speed of Yosys | Yosys |
|---|---|---|---|
| Slowest path between rising edges, ps | 995 | 1293 | 1298 |
| Slowest path to a falling edge, ps | 843 | 1099 | 1033 |
| Cell area | 185,200 | 186,022 | 180,780 |
| Of that, logic | 49,465 | 49,815 | 49,308 |
| Of that, registers | 49,770 | 50,242 | 45,507 |
| Register bits | 159,514 | 160,901 | 145,553 |

- **Registers make up nearly all of the difference in area.** Yosys joins registers that are the same, and removes those that are constant. Ours does too since #40, inside each module. Since #41 it also leaves out what does nothing because of the rest of the design. With `--period 1000` it now gets 997 ps with an area of 177,696 and 146,052 register bits, in 9 minutes from a cache that was partly filled. That's 23% faster than Yosys with 2% less area.
- **The proof of that newer netlist:** 122 of its 129 modules are proved, and none is wrong. The other seven weren't: six had run out of time before and were left out, and `NV_NVDLA_CDP_DP_cvtin` hadn't finished after 25 minutes. The 10,792 register bits that are left out because of the rest of the design are proved in one step, in about 80 seconds. It rejects all of 20 wrong claims. The top module isn't proved.
- **Aiming for less speed didn't save area,** because fewer modules are on slow paths then, so fewer are inlined.
- **Falling edges:** NVDLA models its clock gates with a register on the falling edge, so the paths to them only have half a period. Our timer gives them a full one. On 2027-01-01, the mapper replaced 64 of these registers with real clock gates, see [Clock gates in the RTL](../architecture/mapping.md#clock-gates-in-the-rtl). Another 38 stay, nearly all because a reset could change their enable while their clock is off. The slowest path between registers still takes 997 ps, and the area is 177,775. But the slowest path to one of the 38 takes 799 ps, so it would need a period of 1,600.
- **With `--clock-gates trust`,** all of them become clock gates, and no path ends at a falling edge any more. Yosys got a clock gating cell inside `CKLNQD12` too. That's the fair comparison, and ours is 17% faster with 1.6% less area. Without clock gates it was 23%, but those netlists had half-period paths that don't fit. Both results are single runs before placement, with all cells of the library:

  | 2027-01-01 | Ours, `--period 1000` | Yosys |
  |---|---|---|
  | Slowest path, ps | 997 | 1203 |
  | Cell area | 177,841 | 180,821 |
  | Of that, logic | 46,264 | 49,384 |
  | Of that, registers and clock gates | 45,612 | 45,472 |

  Routing uses fewer kinds of cells, because OpenROAD-flow-scripts avoids some. With those left out for both tools, ours gets 999 ps with an area of 193,104, and Yosys 1315 ps with 196,840. Neither number changes when the two clocks of the design, which are asynchronous, are timed apart.

- **Both are routed,** without violations of design rules. These are single runs with OpenROAD 26Q3, full routing, and the two clocks timed apart. Both had a period of 749.2 ps in the flow, which neither met:

  | 2027-01-02 | Ours | Yosys | Ours against Yosys |
  |---|---|---|---|
  | Slowest path between registers, ps | 1213 | 1459 | -17% |
  | Slowest path with ports, ps | 1304 | 1675 | -22% |
  | Area of standard cells | 118,551 | 125,219 | -5% |
  | Area of RAMs | 85,833 | 85,833 | same |
  | Standard cells, without fill | 890,716 | 966,129 | -8% |
  | Hold violations, and the worst in ps | 376, 36 | 513, 21 | |
  | Clock skew for setup, ps | 475 | 588 | |
  | Peak memory of OpenROAD, GB | 10 | 9.3 | |

  Before placement, ours was 24% faster. Paths with ports depend on the assumed clock latency of 400 ps. The clock really takes 490 to 1080 ps to the registers at the ends of the skew, so paths to outputs look slower than they are.

  - **Paths to clock gates are left out above,** because OpenROAD 26Q3 doesn't report them. OpenSTA 3.2.0 does, and agrees on the other paths that were compared. There, both tools are slowest at a clock gate of the small FIFO between the clocks, by 809 ps over the period for ours and 1020 for Yosys. The clock tree step put dozens of delay buffers in a row before that FIFO. So it's a problem of the flow, and not of either netlist.
  - **Power can't be compared yet.** Without a simulation, the tools assume how often signals change. OpenROAD 26Q3 gets 629 mW for ours and 402 for Yosys, and OpenSTA 3.2.0 gets 418 and 397 from the same wires. Nearly all of the difference is in the logic and registers of ours. It needs the activity of a real workload.

- **The proof with the safe clock gates:** 136 of 137 modules are proved and none is wrong. `NV_NVDLA_CMAC_core` ran out of time after 25 minutes. The top and seven others that are slow weren't tried. With `--clock-gates trust`, every clock gate has been paired with the one in the RTL, but the modules haven't been proved again.
- **The same netlist with the new proof** (#51 and #52, 2027-01-02): all 145 modules are proved in 8 minutes, with three at a time, and the top takes four of them. With one fault planted in each module, 144 are rejected. The other fault only changes `reg2dp_cya` of `NV_NVDLA_CDP_reg`, which nothing in NVDLA reads, so the proof is right to ignore it. How it works is in the [mapping reference](../architecture/mapping.md#tests).
- **Resets:** Yosys leaves three reset nets with up to 18,602 loads without buffers, because place and route adds them. Paths through them are left out for Yosys.

**Exit criteria:**

- Both designs are mapped, pass simulation against their RTL, and are routed.
- The report covers delay, area, run time and memory use, with at least five runs for each tool.

### WS6 — Proofs of multipliers

**Status:** Done on 2027-01-02, in #51 to #53.

Nine designs pass simulation, but Yosys couldn't finish proving their flat netlists equivalent: `mac`, `sums`, `widths`, `mock-alu`, `ibex_core`, `ibex_ex_block`, `ibex_multdiv_fast`, `ibex_cs_registers` and `ibex_pmp`. All but `widths` are proved now, and all of NVDLA too. In each one, every planted fault is found.

- **What didn't finish** were the large sums, products included. ABC can't compare two of them that add their numbers in a different order.
- **No separate checker for multipliers was needed.** The reference adds in the same order as the mapper, which says when each bit arrives. How that works is in the [mapping reference](../architecture/mapping.md#tests).
- **`widths` isn't proved,** because of 50 bits of a product of two 61-bit numbers, after 300 seconds. Whether more time is enough wasn't tried.

**Exit criteria:**

- [x] All nine are proved, or the report says which part isn't and why.

## Phase exit criteria

- [ ] All workstreams are finished or explicitly deferred to another plan.
- [ ] An engineer can edit a module of an accelerator and see the effect on timing and area, with source lines.

## Risks

- A proof of large sums only finishes if the reference adds in the same order as the mapper. A new way to build sums has to go into `tests/gate/sums.py` too.
- Routing is slow. The 12 small modules took over an hour for five runs of each tool.

## References

- [Evaluation results](archive/first-prototype.md)
- [IR design](../architecture/ir.md)
- [Mapping](../architecture/mapping.md)
- [Benchmark notes](../research/process-aware.md)
