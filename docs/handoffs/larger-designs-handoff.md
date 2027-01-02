# Handoff — Larger designs (modules can be kept, and ABC knows when their inputs arrive)

**Created:** 2026-12-30
**Working tree:** clean
**Branch:** main

## Goal & next-up

**Goal of this session:** map designs with many copies of a module without flattening them, at little cost in speed and area. This is WS3 of the [plan](../plans/larger-designs.md).

**Next session should pick up:** follow-up 13, the rest of the proof of NVDLA. It has a working prototype of a much faster proof. The rest of Gemmini was dropped on 2026-12-31, because LogikBench has better designs with memories and controllers.

**State on 2027-01-02:** #33 to #50 are merged, and the small NVDLA is routed with both tools. `route.py` reads a file that describes the clocks (follow-up 15).

**Verification command:**

```sh
~/.blood/bin/blood test
~/.blood/bin/blood build synth.main -o build/synth
python3 tests/gate/check_netlists.py SYNTH_IMPORT build/synth ABC LIBERTY... \
  --rtl importer/tests/rtl/{boundaries,hierarchy,macros,kept_clocks,surroundings,modelled_gates}.sv "--map=--keep-levels 9" --break 8
# The same with same_registers.sv and "--map=--period 500", because registers are only joined with a period.
# Expect: 64 tests pass, "ok: built", "ok" for each of the seven files, and all wrong netlists and claims found, or
# nearly all. An error on a clock can get past the proof.
```

A build that's refused leaves the old binary in place, so check for `ok: built`.

## Done this session

| Pull request | Subject |
|---|---|
| #2 | Keep modules, map them separately and link them for timing |
| #3 | Choose what to keep, by a file, by levels or by size |
| #4 | Tell ABC when the inputs of kept modules arrive |
| #5 | Buffer the pins of macros and kept modules, and don't miss a period that can be met |
| #7 | Prove netlists one module at a time |
| #8 | Try all recipes only on modules that stay, and size again after a near miss |
| #9 | Find RAMs with banked write enables, and tell ABC when RAM outputs arrive |
| #12 | Size drafts only once for the same surroundings |
| #13 | Map modules that don't use each other at the same time |
| #14 | Share the time of paths that come back to a module |
| #15 | Buffer signals that pass straight through a kept module |
| #16 | Compare a Gemmini tile with Yosys, before and after routing |
| #17 | Count the load outside a module once for outputs that share a net |
| #18 | Make modules smaller again when the design is as fast as it gets |
| #20 | Run the tests, proofs and a comparison of results in CI |
| #21 | Compare with stored results of Yosys in CI |
| #23 | Compare the routed Gemmini arrays with the right clock latency |
| #24 | Time the mapper in CI, next to the version before and Yosys |
| #25 | See through modules that pass a signal on, and give each input its own load and slews |
| #26 | Share the rounds that several ABC recipes begin with |
| #27 | Try every arithmetic style with a quick recipe too |
| #28 | Add the routed Gemmini array for 700 ps |
| #29 | Map designs with many small modules faster, and give outputs that go straight back the right load |
| #30 | Count the copies of a module where they'd go, so that Gemmini keeps its tiles |
| #31 | Bring the README, changelog and architecture index up to date |
| #32 | Size a module that's used several times in a row for its critical use too |
| #33 | Keep the results of ABC for later runs |
| #34 | Size the fastest drafts again for other periods |
| #35 | Add `--effort quick` for runs after an edit |
| #36 | Import divisions by a power of two |
| #37 | Use much less memory for large designs |
| #38 | Time changes to large designs faster |
| #39 | Give Yosys enough stack to prove large tables |
| #40 | Leave out registers that are constant or the same as others |
| #41 | Leave out registers that do nothing because of the rest of the design |
| #42 | Use clock gating cells for clock gates that the RTL models with a register |
| #43 | Add `--clock-gates trust`, and route designs with macros that bring their own views |
| #44 | Route without Docker |
| #45 | Compare after global routing, and time clocks apart |
| #46 | Use less memory while mapping modules |
| #47 | Read which clocks are related from a file |
| #48 | Add the routed NVDLA of both tools |
| #49 | Keep the timer's connections in one list |
| #50 | Undo changes to a netlist without a copy of it |

## Open follow-ups (priority-ordered)

### 1. Loads of outputs that feed the same module (done)

An output that's connected straight to an input of the same use now has the right load and limit, and both sides share the time. Of the designs we measure, only `ibex_core --keep-levels 1` is known to have such nets, five of them. Its results change by at most 1.3%, some better and some worse.

The other two questions were answered without a change:

- **The scan in `Linked.describe` stays.** It doesn't show up in a profile of Gemmini, with 256 uses of the tile.
- **A flat design keeps its rule for choosing a draft,** the cheapest within 2% of the fastest. With `EXCHANGE`, 46 of 146 LogikBench designs would get another draft. Those would be 24% smaller on average, but 5.5% slower, and up to 20%. Without a period, a design should be as fast as possible.

### 2. Keep whole tiles on Gemmini (done)

`--keep-from 300` now gets 622 ps, the same as keeping the tiles by name. A tile has little logic of its own, so it was inlined first, and the copies of its processing elements were counted in the mesh.

Four LogikBench designs change too. They get smaller, but at full speed `blocks-openpiton` is 11.8% slower and `koios-robot_rl` 6.1%. The numbers and reasons are in the [mapping reference](../architecture/mapping.md#modules). `blocks-openpiton` gets 461 ps flat and 605 with `--keep-from 300`, because `dynamic_input_top_4` is on the slow path and four copies of it are over the limit, `GROWTH`. If such designs matter, try to spend that limit on the modules that gain most, instead of in order.

### 3. Limits for each use of a module (done)

`refine` now also sizes a module for its most critical use only, if a path goes through several of its uses. On chains of 2 to 8 small modules with 20 to 40% of time to spare, that saves up to 15% of area. With little time to spare, it can cost some area. On LogikBench, it changes 4 of 18 designs that keep modules: `blocks-umidev` gets 14.8% faster, and with a period `blocks-reedsolomon` gets 6.2% smaller. The results are in the [mapping reference](../architecture/mapping.md#modules). Timing a module against all its uses at once would be exact, but the timer would have to do the work once for each use.

### 4. Buffers for critical pins of macros (small)

`Netlist.isolate` moves relaxed sinks of a critical net behind a buffer, but only sinks that are gates or registers. Pins of macros and kept modules stay where `prepare` put them.

### 5. Proof of `ibex_ex_block` (medium)

It's the only module of `ibex_core` without a proof. This belongs to WS6, with the other designs that have multipliers.

### 6. Let `Condition.implies` look inside `!(x & y)` (small)

`excludes` does since #9, but `implies` and `ReadUse.ignores` still take it as one item. That can cost a register or a macro. One function that says whether a condition forces a literal could serve all three.

### 7. Compare the Gemmini array with Yosys (done, except for full speed)

- **Input:** `gemmini.v` from HighTide's commit `0f386b8`, in `designs/src/gemmini/`. Its SHA-256 starts with `60f4edab`. Import it with `--top gemmini --best-effort-hierarchy`, and map it with a `--keep` file that says `keep Tile*`.
- **To repeat it for the tile:** cut the file before `module Tile_240`, so that `Tile` is the top. Then run `tests/gate/compare_yosys.py` with `--keep`, and `tests/gate/route.py` on what it leaves.
- **One tile is done,** with results in WS5 of the [plan](../plans/larger-designs.md). After routing it's 21% faster than that of Yosys at the same area, or 43% smaller and 14% faster when it only aims for the speed of Yosys.
- **The array is done before placement,** with results in WS5 too. Aiming for the speed of Yosys, ours has 28% less area. As fast as possible, it's 38% faster and 37% larger. With `--period 700` it's 33% faster and 5% larger.
- **The arrays are routed,** ours aiming for the speed of Yosys, each with its own `--latency`, with results in WS5. Ours gets 795 ps with an area of 61,555, and that of Yosys 1027 ps with 95,195. That's one run of each, on 2026-12-31. They took 54 and 97 minutes on the eight cores of Docker.
- **Give `--latency` for large designs.** Without it, `route.py` assumes that the clock takes 36 ps to the registers. It takes about 400 in our array and 515 in that of Yosys. The tile isn't affected, because its slowest paths go from port to port.
- **The last step runs out of memory for the array from Yosys.** The power analysis needs more than the 15 GB that Docker has. The routed design is complete before that. OpenSTA can time it from `6_final.v`, `6_final.sdc` and `6_final.spef`. For our array that gives exactly the timing of the flow. The areas above are from OpenSTA too, for both. They leave out 10,774 cells that aren't in the netlist, worth 0.5% of our area.
- **To start it again:** make a directory with the netlists and a `summary.json` like the one that `compare_yosys.py --keep` writes, with `gemmini` as `top`. Then run `route.py DIRECTORY --runs 1 --jobs 1 --cores 6 --seconds 28800 --latency 400 --equal-speed`. The latency is the same for both tools there, so each needs its own run.
- **Our array for full speed doesn't fit in memory.** It has 940,016 cells, and ran out of the 15 GB of Docker in detailed routing after two hours. #25 only made it 1% smaller with the cells below. Its gain of 15% needs all cells. Mapped with `--period 700`, the array has 762,976 cells, fewer than that of Yosys. That one was routed on 2026-12-31 and gets 758 ps with an area of 98,619. The report ran out of memory, so OpenSTA timed it. It was continued from `5_1_grt.odb`, after Docker was quit during the first run. To continue a run like that, use the flow's own targets for single steps, `make ... do-5_2_route do-5_3_fillcell do-5_route do-6_1_fill do-6_report`. A plain `make finish` runs synthesis again. HighTide routes the array at 1500 ps on ASAP7, with 660,386 cells and a shortest period of 1416 ps.
- **Same cells for both tools:** use `--dont-use '*x1p*_ASAP7*,*xp*_ASAP7*,SDF*,ICG*'`, as OpenROAD-flow-scripts does. The 622 ps in the mapping reference were measured with all cells.

### 8. Run time of `ibex_core` (medium)

A CI job on pull requests times the mapper next to the version before and Yosys, on the same computer (#24). It only shows a trend. For `ibex_core`, ours takes 2.4 times as long as one run of Yosys on four cores. Before #26 it was 3.6 times. Two builds of the same mapper differ by about 4%.

With many small modules, our own code and waiting for the disk took most of the time. #29 fixed that: the UART of LogikBench with 59 modules takes 15 s instead of 111. To find such a thing, build with `--symbols` and use `sample`.

For `ibex_core`, about 90% of the CPU time is ABC. Our own code, sizing included, took 15 of 170 seconds. #26 shares the rounds that several recipes begin with, which saves 22% without changing a netlist. Now half of what's left goes into trying six arithmetic styles, each with a recipe of 13 seconds. A cheaper recipe can't choose the style: it often picks another one. But trying each style with `&nf` too gives better results without a period. Over the 76 LogikBench designs that have several styles and finish in time, they get 0.5% faster and 3.8% smaller on average. Only 23 of them change, and none of the 11 largest. Another 15 large designs took the mapper more than 400 seconds and weren't compared. With a period it gained nothing, and with several modules `ibex_core --keep-levels 1` got 5.5% slower, so it isn't used in either case. The late recipes of `refine` only use the style that was best before, so a better way to choose the style of a kept module could still help. Cheaper options for `&dch` were tried: `-g` and `-x` made `ibex_core` 6 and 9% slower.

### 9. `mac` was slower without a period (done)

`mac` got 431 ps with `--period 300`, and 441 ps when it should be as fast as possible. Both came from the same draft, and only the period that sizing aims for differed. `Kit.size_again` now tries five more of them, and `mac` gets 434 ps. The results are in the [mapping reference](../architecture/mapping.md#candidates). `large-tpu` gets 2.6% faster and 3.5% larger, for 10% more time.

### 10. Faster runs after an edit (done, with ideas left)

ABC takes 80 to 90% of the CPU time. `--cache DIR` keeps each result under a hash of all that ABC gets: the logic, the gates, the arrivals, the commands and the ABC program. So nothing ever has to be invalidated. The code is in `cache.blood` and `Abc.map`. ABC now runs with `-s`, because it would otherwise run the commands of any `abc.rc` that it finds.

All netlists were the same with and without the cache. Times for `ibex_core --keep-levels 1`:

| Run | Without cache | With cache |
|---|---|---|
| Nothing changed, no period | 54 s | 19 s |
| Nothing changed, `--period 1300` | 19 s | 5 s |
| Only line numbers changed, `--period 1300` | not run | 5 s |
| Another period than before, 1300 | 31 s | 5 s |
| One line of `ibex_controller` changed, `--period 1300` | 22 s | 15 s |

These are single runs, partly with other jobs next to them.

**Why an edit gains so little:** the drafts that `draft_late` makes depend on the exact arrival at each input. After an edit in one module, the arrivals shift a little in all of them. In the last run, all 56 late calls missed. Of the 70 early ones, only the 11 of the changed module did. Ideas:

- **Tried and dropped: rounding the arrivals** to half, one or two fanout-of-4 delays. After an edit, all 56 late calls still missed, because a module has too many inputs for all of them to round the same way.
- **No late drafts at all** is what `--effort quick` does for kept modules. A full run needs them: in the reports from this work, one of them won for 57% of 2,914 modules, and no recipe stands out.
- Keep the arrivals of the last run for a module whose logic is the same, if they're close to the new ones. That's faster, but then a result depends on what ran before. The exit criteria of WS4 rule that out.
- Without ABC, 5 s of our own code are left, most of it sizing. `Kit.finish` depends only on the draft, the aim and the library, so it can be cached the same way.

### 11. Large designs: run time and memory (in progress)

The small NVDLA has 849,745 cells. It took 45 GB at first, because `recover.blood` kept a bit for each input of each signal, and `refine` had three copies of all candidates of all modules. Now it's 9.6 GB, with the same netlist. The highest point is in `refine`, while it sizes the candidates of the top module.

- **Time:** 625 s in quick mode, from a filled cache. It was 990 s before #38, in single runs. `refine` takes 414 s of that, and took 725. Each try still links and times the whole design again. #38 drops a change as soon as its price, or when signals arrive, shows that it can't be kept, and works out the timing on all cores. What's left to try, with the same netlists: summing the loads, `Timer.worst_end` and `Timer.connect` on all cores, and keeping the waves of cells whose inputs and load didn't change. Take a new profile first.
- **Memory:** NVDLA takes 2.9 GB since 2027-01-01, with the same netlist. That was 4.9 GB just before, in a run on a quiet computer. The run with 2.9 GB was on a very busy one, where fewer modules are mapped at once, so measure it again. The peak wasn't in `refine`, but where the modules are mapped. Modules that were used again were copied with all their drafts, every draft kept its sized netlist, and each instance had its own lists of sources, names and tied pins. Now only the best netlist stays, and `Kit.choose` sizes a dropped one again if it's needed after all.
- **To measure it:** `$S/heap/watch.py OUT COMMAND...` logs the footprint. `trace.py OUT GB COMMAND...` stops at a size and lists who allocated what, with `MallocStackLogging`, and `who.py OUT.tree` sums that up. Blood keeps small lists in slabs, which show up under whatever asked for a slab first. Allocators keep some of the memory that was freed, so the footprint is larger than what's in use.
- **Both peaks were worked on next,** on 2027-01-02. `Netlist.go_back` undoes an attempt to put sinks behind buffers, instead of keeping a copy of the netlist. That brings the second peak from 12 GB to 10, with the same netlist and run time. So the first one is the highest now, with 11 GB for a few seconds.
- **Tried and dropped: working out the signatures once for each logic** and sharing them between drafts. Neither the peaks nor the run time of `gemm_layer` changed.
- **Ideas after that:** register names are copied with each netlist, about 235 MB for every 11 copies, and each draft is copied again before it's sized. Reading the results of ABC for 11 drafts at once takes about 5 GB for a short time.
- **`gemm_layer` is the harder test.** With `--keep-from 300 --effort quick` and no period, it took 28.8 GB before #46 and 15 GB after it, with the same netlist of 959,335 cells. #49 brings that to 12 GB, in 233 s instead of 237 on a quiet computer with a filled cache. The timer had a small list for each net, and 9 to 11 netlists are sized at the same time. What's left has two peaks: one after about 40 s, when the results of ABC are read and sized, and one after 150 to 180 s. In the second, each netlist that's being sized has a copy of itself in `Netlist.optimize`, to go back to, which is 1.6 GB in all.
- **What's left on NVDLA:** the drafts of all modules, which `refine` sizes again, and the linked design with its timer, twice.
- **CI** reports the peak memory of the mapper in the speed job, next to that of the version before.
- **Tried and dropped: inlining only one module of a combinational loop,** instead of flattening the whole design. It works, but no design that we have forms such a loop. NVDLA was only thought to.
- **Wrong macros are found late.** A clock pin that isn't marked in the RTL gave its error after 104 s of mapping. The checks in `macros.blood` could run on all modules first.
- **RAMs that store the read address** instead of the word get no macro. NVDLA's FPGA models and the memories that Chisel makes are written that way.

**To repeat it:** use `large/nvdlasmall` of LogikBench. Import it with the defines in its `nvdlasmall.py`, `--single-unit`, `--best-effort-hierarchy` and `--top NV_nvdla`. Leave out `nv_ram_rws_256x64.v`, `nv_ram_rwsp_160x65.v` and `nv_ram_rwsp_80x65.v`, and give wrappers around black boxes with the same ports instead. Their clock port needs `(* clock *)`.

### 12. Registers of kept modules that do nothing in this design (done)

How it works is in the [mapping reference](../architecture/mapping.md#registers-that-do-nothing), and the effect on NVDLA in the [plan](../plans/larger-designs.md). Two reviews found real bugs, which the planted errors hadn't:

- **An undefined input had two values.** `push_constants` let it be whatever the other uses had, and the flat search took 0. It's 0 everywhere now.
- **A reset may come late or never.** A register with another power-up value than its reset value was still taken for a constant.

The proof of the claims was first an induction in Yosys. That was slow, missed clocks and accepted some wrong start values. Now it's one combinational check on an AND graph.

### 13. Finish the proof of NVDLA (in progress)

122 of 129 kept modules were proved with Yosys by 2026-12-31. The top and `NV_NVDLA_CSC_dl` ran out of time after 45 and 30 minutes, and the other six have a lot of arithmetic (WS6).

**A much faster proof works as a prototype** (2027-01-02, `$S/cec/cec.py`, on the branch `nvdla-proof`, not in the repository yet). Every register in the netlist has a known counterpart in the IR. So both sides are cut at their registers, and ABC compares the logic in between once, with `&cec`, as `prove_claims` does for the whole design. Of the 136 modules that were proved before, including those without the modules that stay slow, 127 took 98 s in all. The others needed the fixes below and then passed too. `NV_NVDLA_cbuf` takes 5 s instead of 63.

- **Pairing the registers can't make a wrong proof pass.** It's a guess from the names, and the check then shows that equal registers load equal values. Constant and joined registers are pairs too. As before, the power-up values and the clocks aren't compared.
- **Names:** `show_registers` already gives each bit a wire with its name. Those become outputs on both sides, and the register is the only one in the cone of its output. If a reset comes from another register, pair in rounds, and leave out those of earlier rounds. Latches of clock gates are paired by what they store.
- **If one check for the whole module is too slow, split its outputs** into groups (`split.py`). In `NV_nvdla`, 19,869 of 19,979 groups pass within 10 s each, about 4 minutes in all. The other 110 are single bits of multiplications. `NV_NVDLA_CSC_dl` has 3 such groups of 196, and `NV_NVDLA_CMAC_core` has 4 of 152.
- **Multiplications need a reference that adds like the mapper.** `tests/gate/sums.py` builds the sums with products like `arith.blood`, and `convert(..., sums=...)` uses it. Each step is exact, and 600 random sums agree with Python's integers (`$S/cec/rand.py`, which should become a test). The mapper chooses plain or Booth partial products for each module, so try both. `NV_NVDLA_SDP_HLS_C_int`, `NV_NVDLA_CDP_DP_MUL_unit`, `HLS_cdp_ocvt` and the `prelu` module pass with plain ones, and `HLS_cdp_icvt`, `NV_NVDLA_CDMA_CVT_cell` and `NV_NVDLA_CSC_dl` with Booth, all in 0 to 6 s. Before, none of them finished.
- **The top** has 19 open groups with plain ones, instead of 110. The run with Booth is in `$S/cec/topsplit1.log`.
- **Still open: four sums of eight masked products** in `NV_NVDLA_CMAC_core`. Bits 0 to 4 pass. The order of the additions probably differs from the mapper's. Compare with the graph that ABC gets, from a run with `--work`.
- **Next:** move all of it into `prove` in `check_netlists.py`, test it with `--break`, and drop the Yosys induction there if nothing needs it. That could also compare the clocks of the registers.

### 14. Clock gates that are modelled with a register (done), and routing NVDLA

The timer gives a path between opposite clock edges a full period. NVDLA models its clock gates in `CKLNQD12`, with a register on the falling edge and an AND with the clock. So the paths to them get twice the time that they have. A real clock gate gives them a full period.

Counting half a period would need a second clock edge in the timer, and `flow.blood` takes the delay as the period less the slack in many places. Finding the pattern is better, because the IR has `gate` and `lower.blood` maps it to a clock gating cell. It needs a pass over the whole design, before `see_through` in `map`:

1. **Find it:** `and(clock_level(c), r)`, where `r` is a register on the falling edge of `c` without a reset or enable, `init any`, that nothing else reads.
2. **Check that it's safe:** the register takes its value at the falling edge, and a clock gate just before the rising edge. So nothing in the enable may change in between. Refuse it if the enable depends on a register on the falling edge or on another clock. An input port can't be checked, so report it.
3. **Replace the AND** by `clock_level(gate(c, next))`. No port has to change. A clock leaves a module as data, and `Module.inline` cancels an `as_clock` of a `clock_level`. The register then has no reader and goes away.

**State:** done for the gates that are safe, in #42. The rules are in the [mapping reference](../architecture/mapping.md#clock-gates-in-the-rtl), and the effect on NVDLA in the [plan](../plans/larger-designs.md). The first review found a wrong netlist, when the design resets the enable itself, and clock gates that the proof skipped. Both are fixed.

**The option is there too** (#43). `--clock-gates trust` uses a cell for the 38 that stay registers in NVDLA. They're behind another clock gate, or their reset comes from another clock. In a chip, `CKLNQD12` would be a clock gating cell anyway. It isn't the default, because the netlist can differ from the RTL by a clock pulse after a reset. `check_netlists.py` skips the simulation then. NVDLA has no path to a falling edge with it, and the comparison with Yosys is in the [plan](../plans/larger-designs.md).

**NVDLA is routed with both tools.** How that was done:

`$S` is the scratchpad of the session, `/private/tmp/claude-501/s/723884178134/scratchpad`.

1. **Both netlists without the cells that the flow avoids are made** (2027-01-01). Ours is `$S/mem/nvroute.v`, mapped with `--dont-use '*x1p*_ASAP7*,*xp*_ASAP7*,SDF*'`, because the `ICG*` have to stay allowed here. It gets 999 ps before placement, with an area of 193,104 and 790,815 cells. That of Yosys is `$S/nvyosys/gated/yosys_route.v`, made by `abc_route.py`, with 1315 ps, an area of 196,840 and 834,445 cells.
2. **The delay of Yosys has to leave out its reset nets,** which it doesn't buffer. `sta.py` reads them from `resets.txt`, and `resets.py` writes that for one netlist. With the list of another netlist, the slowest path is a reset with 33 ns, which means nothing.
3. **Run `$S/nvroute/setup.py OURS YOSYS`** with both delays in ps. It writes the `summary.json`, with `$S/nvdla/ram/rams.lib` as a macro. `route.py` takes the LEF next to it. A small design with one RAM went through the whole flow that way (`$S/rtest`). `one/NV_nvdla/` also needs the netlist of Yosys as `yosys.v`.
4. **Routing without Docker works.** The user asked for that on 2027-01-01, because Docker emulates an Intel CPU, which makes the computer very hot. `route.py --flow DIR` runs the flow directly, and `tests/gate/route.nix` has the tools for it, all prebuilt. A small design with a RAM gets 272.9 ps that way, and 274.9 in Docker with a smaller core (`$S/rtest`). OpenROAD is 26Q3 there, older than in the image, so route both netlists of NVDLA natively. Compiling the image's version failed, because a unit test of slang fails, which nixpkgs needs for Yosys.
5. **Then route one tool at a time,** ours first: `python3 one_tool.py ours one --runs 1 --jobs 1 --cores 6 --seconds 28800 --latency 400 --flow $FLOW` in `$S/nvroute`, inside that `nix-shell`. The other tool is reported as "left out".
6. **The run in Docker was stopped during global routing.** Everything up to the clock tree went through in about 40 minutes, with at most 7.7 GB. Native runs go to `route-native`, so it stays. OpenROAD 26Q3 is older than its databases, so don't count on continuing from them.
7. **The first native run of ours failed in the clock tree step,** after 84 minutes on 2027-01-01. `dla_core_clk` and `dla_csb_clk` are asynchronous, with a FIFO between them in the CSB master, but `route.py` timed them as one clock. The flow put 13,298 of its 16,567 hold buffers there, and they didn't fit. `--asynchronous`, now `--clocks`, times them apart. **With it, ours is routed** without rule violations, in 8.7 hours with at most 11.1 GB. The slowest path between registers takes 1213 ps, and the slowest of all 1304 ps. The standard cells have an area of 118,551, and the RAMs 85,833. There are 376 hold violations, the worst 36 ps, and the clock skew is 475 ps. The last step ends with an error about a picture, after all results are written. **That of Yosys is routed too,** on 2027-01-02 in 18.4 hours on a busier computer, with at most 9.3 GB. The comparison is in WS5 of the [plan](../plans/larger-designs.md). To time the results again, use `6_final.v`, `6_final.spef` and `6_1_fill.sdc` with OpenSTA (`$S/nvroute/sta`), which takes about five minutes with the power reports.
8. **For everyday comparisons, use `--global-only`.** The user agreed to keep full routing for milestones. On five Ibex modules it gives the same order of the tools in half the time. `ibex_id_stage` failed both ways, because its pins don't fit around the core. It needs a lower `--utilization`.
9. **Check the free memory first.** On 2027-01-01 the computer had 28 of 30 GB of swap in use, mostly for other work and for Docker's virtual machine. That one keeps its 15 GB until Docker is restarted, which would stop a database of the user, so ask.

### 15. A file that describes the clocks (first step done)

On 2027-01-01 the user suggested a config file for the clocks of a design, and chose a simple format of our own over SDC for now. `route.py --clocks FILE` reads it and replaces `--asynchronous`. The format is in the [mapping reference](../architecture/mapping.md#tests). `compare_yosys.py` still times all clock ports as one, because the stored results of Yosys depend on the source of its `time_netlist`.

**Next, when it's needed:** let the mapper read the same file, with a period for each clock, such as `clock NAME period PS`. Now every path gets the one `--period`, so logic on a slow clock is sized for the fast one. Related clocks can become `clocks sync` facts of the IR.

**If we need SDC later,** let OpenSTA read it, as Jacquard does (its Decision 0037). SDC is a Tcl script, so don't parse it ourselves.

- **OpenSTA can read it before there's a netlist.** A Verilog module with only the ports of the design is enough, with any Liberty file. `write_sdc` then gives plain commands without variables or loops. That was tried with OpenSTA 3.2.0 on a small SDC with a loop, a divided clock on a port, clock groups, port delays and path exceptions.
- **A misspelled port is only a warning there,** and the clock becomes a virtual one. We'd have to make that an error.
- **Clocks on internal pins don't work that way.** A divided clock on `u_div/q_reg/Q` stops with an error, because the module has no such pin. Dividers could be found in the IR, where each `as_clock` starts a domain.
- **SDC and our IR have opposite defaults.** Clocks are related in SDC unless it says otherwise, and unknown in the IR.

## Critical context

- **macOS deletes files in `/private/tmp` that haven't been used for three days,** every night. On 2027-01-02 it took the Ibex RTL, the SKY130 and Nangate45 libraries and `abc_speed.script` from the scratchpad. All of them can be downloaded again.

- **`memory-ramtdpdc` can't be mapped without a RAM.** It writes a memory on two clocks, which registers can't do. The error is right.
- **Tried for #25 and dropped,** because they gained nothing once the loads and slews were right: judging the arrival at each use by that use's own limits, keeping changes that only cost area for a while, and not shrinking gates below zero slack in a module that misses its target.
- **The proof of a module doesn't see clocks.** Yosys ignores which clock a flop has, so a wrong one passes there. The simulation finds it, but there's none for designs that come as IR, such as NVDLA. The graph of `prove_claims` shows how clocks could be compared too.
- **Test the proof after changing it.** `check_netlists.py --break 8` makes wrong netlists, and the proof has to fail on them. Yosys's `opt` after a first round of `equiv_simple` removed points that weren't proved yet, so wrong netlists passed. `connect -set` without `-nounset` takes away drivers.
- **To test the arrivals, force them.** The small designs in the netlist check rarely end up with a draft made with arrivals: 1 of 13 modules did. For the pull request, a changed copy of `refine` that always took such a draft was built and proved too. With it, 12 of the 13 used one.
- **`refine` needs a way out.** Drafting with arrivals from the first link made `gemm_layer` 18% slower than no arrivals at all, until `refine` also tried the best draft without them.
- **Keeping small wrappers was tried and dropped.** When inlining a module would make 400 copies, its small parent can be kept instead, so that it's merged there. That worked, but once the buffers were fixed, the mapper found as good a split without it.
- **When a module meets its limits but the design gets slower, the limits are wrong.** Compare the module's own delay with that of the design for each try in `refine`. That found two bugs, which had looked like bad luck with the order of changes. Printing the lines in the report works, because `dbg` does nothing in a release build.
- **Small changes move the results.** Other orders of the same steps moved the delay or area of `ibex_core` by several percent in either direction. Measure `ibex_core` with `--period 1300 --keep-levels 1`, with `--keep-levels 1`, with `--period 1300 --keep-from 500`, with `--period 1300 --keep-from 1`, and `gemm_layer` with `--keep-from 300`.
- **Kill the whole process group when a mapping takes too long.** `timeout` only stops the mapper, and its ABC processes go on. With `python3`, start it with `start_new_session` and use `killpg`. While an array is being routed, map only small designs.
- **Time old and new in turn, with nothing else running.** The CPU time of the same run varies by up to 30% with what runs next to it. This made a change look 13% faster on `ibex_core` that gains nothing there.
- **Keep the order of `Parts.units`.** `refine` goes through them in order, and another order gives other results.
- **The importer stays on slang and sv-elab.** The user confirmed this on 2026-12-30, instead of Surelog. If sv-elab gets in the way, write our own lowering on slang's syntax tree. Its project doesn't accept contributions written with AI.
- **The ABC in use** is upstream commit `f53b016`, unmodified. Its `&dch` loses some origins. The user has said that fixing this can follow the prototype.

## References

- [Plan for larger designs](../plans/larger-designs.md): state of all workstreams
- [Mapping reference, section "Modules"](../architecture/mapping.md#modules): how it works, and all results
- [Decision 0006](../architecture/decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)

## Migration note

- Follow-ups 1 to 4 go to WS3 in `docs/plans/larger-designs.md`, unless they're done. Follow-up 6 goes to WS2.
- The first four points of critical context go to the sections "Tests" and "Modules" of `docs/architecture/mapping.md`.
- Then `git rm docs/handoffs/larger-designs-handoff.md` in the same commit.
