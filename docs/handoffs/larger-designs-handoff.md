# Handoff — Larger designs (modules can be kept, and ABC knows when their inputs arrive)

**Created:** 2026-12-30
**Working tree:** clean
**Branch:** main

## Goal & next-up

**Goal of this session:** map designs with many copies of a module without flattening them, at little cost in speed and area. This is WS3 of the [plan](../plans/larger-designs.md).

**Next session should pick up:** finish follow-up 8 on the branch `yosys-results`, which contains `route-arrays`. Then read the routed array from Yosys (follow-up 7) and route both arrays again with `--latency 400`. After that comes follow-up 1, starting with a limit on what a picosecond may cost.

**Verification command:**

```sh
~/.blood/bin/blood test
~/.blood/bin/blood build synth.main -o build/synth
python3 tests/gate/check_netlists.py SYNTH_IMPORT build/synth ABC LIBERTY... \
  --rtl importer/tests/rtl/{boundaries,hierarchy,macros,kept_clocks}.sv "--map=--keep-levels 9" --break 8
# Expect: 51 tests pass, "ok: built", "ok" for each of the four files, and all 104 wrong netlists found.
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

## Open follow-ups (priority-ordered)

### 1. Exact timing for signals that pass through a module (medium, important)

The user asked on 2026-12-30 to treat this as important. An output that comes straight from an input is one wire, but the parent sees two. #15 made the output get later with its load, which took the Gemmini array from 1458 to 622 ps. The timing that the parent is sized with is still wrong in three ways:

- The driver of the input doesn't see the load behind the output, so it can be too weak.
- The output doesn't show the other loads on the input, so what follows it is timed too early.
- `Linked.bounds` gives such an output no load and no limit.

The reported delay is right, because the linked design has one wire. But `refine` can only reject a bad result, and not find the better one.

**Tried, and not merged:** the branch `see-through` connects whatever such an output feeds to the net at the input, and leaves the output pin open. The proof accepts that, and the design is right. But on top of #17 it made the Gemmini array 0.3 to 2.4% larger at fixed periods, and 17% larger as fast as possible, for 1 ps. With `--keep-from 300` it was 3% faster and 22% larger. `ibex_core` got 1.2% smaller in one setting and 1.4% slower in another. A better model shouldn't make designs larger, so something else is probably off. Two suspects:

- **Outputs that share a net.** `Linked.describe` times each of them without the load of the others, so the parent sees them too early. Either note in the `Cell` which outputs are one net, or let the parent read only one of them.
- **`refine` takes any gain in speed at any price.** As fast as possible, it accepted 3 ps for 18% more area. Since #18 it makes modules smaller again where that costs no speed, but the tiles of Gemmini are on the slowest paths and stay large. Try a limit on what a picosecond may cost.

The parent's own delay was within about 1% of the design's, and on the slow side, in a trace of the Gemmini array with `see-through`. So the second suspect is more likely.

On top of #18 (branch `see-through-2`), as fast as possible, the Gemmini array with tiles kept gets 619.9 ps and an area of 99,662, against 622.5 ps and 84,333 without. `ibex_core` with `--keep-levels 1` gets 1060.9 ps and 1371, against 1054.5 ps and 1378. At 1300 ps, `--keep-levels 1` gets smaller, 1292 against 1308, and `--keep-from 1` stays about the same, 1297 against 1295. So it still isn't worth merging. Measure it again when `refine` has a limit on cost.

### 2. Keep whole tiles on Gemmini (medium)

`--keep-from 300` keeps processing elements and gets 831 ps, and keeping the tiles by name gets 622. The report says that the processing elements stay because inlining them would make 512 copies. But they'd go into two kinds of tile, so only two of each have to be mapped. Check how `Parts.copies` counts that, and why the tiles didn't stay.

### 3. Limits for each use of a module (medium)

`Linked.bounds` gives a module the worst arrival, limit and load over all its uses. With three or more uses in a row without registers, that asks for more than any one use needs, and the module gets larger than necessary. No design we measure has such a chain. Timing a module against each use, or each group of similar uses, would fix it. Try it on a design with a combinational chain of modules first.

### 4. Buffers for critical pins of macros (small)

`Netlist.isolate` moves relaxed sinks of a critical net behind a buffer, but only sinks that are gates or registers. Pins of macros and kept modules stay where `prepare` put them.

### 5. Proof of `ibex_ex_block` (medium)

It's the only module of `ibex_core` without a proof. This belongs to WS6, with the other designs that have multipliers.

### 6. Let `Condition.implies` look inside `!(x & y)` (small)

`excludes` does since #9, but `implies` and `ReadUse.ignores` still take it as one item. That can cost a register or a macro. One function that says whether a condition forces a literal could serve all three.

### 7. Compare the Gemmini array with Yosys (in progress)

- **Input:** `gemmini.v` from HighTide's commit `0f386b8`, in `designs/src/gemmini/`. Its SHA-256 starts with `60f4edab`. Import it with `--top gemmini --best-effort-hierarchy`, and map it with a `--keep` file that says `keep Tile*`.
- **To repeat it for the tile:** cut the file before `module Tile_240`, so that `Tile` is the top. Then run `tests/gate/compare_yosys.py` with `--keep`, and `tests/gate/route.py` on what it leaves.
- **One tile is done,** with results in WS5 of the [plan](../plans/larger-designs.md). After routing it's 21% faster than that of Yosys at the same area, or 43% smaller and 14% faster when it only aims for the speed of Yosys.
- **The array is done before placement,** with results in WS5 too. Aiming for the speed of Yosys, ours has 28% less area. As fast as possible, it's 37% faster and 38% larger.
- **Our array is routed,** aiming for the speed of Yosys: 818 ps between registers, with a cell area of 61,582 and 490,118 cells, no design rule errors and no hold violations. It took 2.3 hours on six cores. That's one run, on 2026-12-30.
- **Its delay with ports is wrong.** `route.py` assumed that the clock takes 36 ps to the registers, and in the array it takes about 400. So every path to an output looked 350 ps too slow, and the flow spent its effort there. The tile isn't affected, because its slowest paths go from port to port. `route.py` now has `--latency`, and reports the delay between registers by itself.
- **The array from Yosys was started with the same wrong assumption.** Compare the two between registers only. For a clean comparison, route both again with `--latency 400`.
- **To start it again:** make a directory with the netlists and a `summary.json` like the one that `compare_yosys.py --keep` writes, with `gemmini` as `top`. Then run `route.py DIRECTORY --runs 1 --jobs 1 --cores 6 --seconds 28800 --latency 400 --equal-speed`.
- **After that:** our netlist for full speed. HighTide routes the array at 1500 ps on ASAP7, with 660,386 cells and a shortest period of 1416 ps.
- **Same cells for both tools:** use `--dont-use '*x1p*_ASAP7*,*xp*_ASAP7*,SDF*,ICG*'`, as OpenROAD-flow-scripts does. The 622 ps in the mapping reference were measured with all cells.

### 8. Results of Yosys in CI (in progress)

Since #20, CI runs the tests, the proofs of four small designs, and `tests/gate/check_results.py`, which compares our delay and area with `results.json`. The user wants a comparison with Yosys too. They suggested to store its results by version, and to make them again only when that changes.

**State of the branch `yosys-results`:** `check_results.py` compares `mac`, `sums` and `ibex_core` with `yosys.json`, at full speed and at the speed of Yosys. Each entry has a key made from the version of Yosys, the RTL (the commit for Ibex), the ABC script, the libraries, the driver, load and tie cells from our report, the adders, the number of runs and the time limit. A wrong key fails the check, and `--yosys STA --update` makes the results again. CI only checks keys, so it doesn't need OpenSTA or sv2v. Their versions aren't in the key. It was tried on `mac` only.

**Left to do:**

- Run it for all designs with `--yosys STA --update`, and commit `results.json` and the new `yosys.json`. Put the Yosys of the same version as in `.github/tools.sh` first on the path. The release of OSS CAD Suite for macOS from the same day has it.
- Let `.github/tools.sh` fetch `flow/scripts/abc_speed.script` from the pinned commit of OpenROAD-flow-scripts. Its SHA-256 starts with `b9fdf10e`. In `ci.yml`, load the environment of OSS CAD Suite in the results step, and pass the script after Ibex.
- See the check fail with a wrong key, as was done for a wrong number.
- Run /simplify on this branch, including the changes to `route.py`, before merging.
- Run time is only worth showing as a trend. Compare with `main` or Yosys in the same job.

### 9. `mac` is slower without a period (small)

`mac` gets 431 ps with `--period 300`, and 441 ps when it should be as fast as possible. A run without a period should never be slower. Both are in `results.json`.

## Critical context

- **Test the proof after changing it.** `check_netlists.py --break 8` makes wrong netlists, and the proof has to fail on them. Yosys's `opt` after a first round of `equiv_simple` removed points that weren't proved yet, so wrong netlists passed. `connect -set` without `-nounset` takes away drivers.
- **To test the arrivals, force them.** The small designs in the netlist check rarely end up with a draft made with arrivals: 1 of 13 modules did. For the pull request, a changed copy of `refine` that always took such a draft was built and proved too. With it, 12 of the 13 used one.
- **`refine` needs a way out.** Drafting with arrivals from the first link made `gemm_layer` 18% slower than no arrivals at all, until `refine` also tried the best draft without them.
- **Keeping small wrappers was tried and dropped.** When inlining a module would make 400 copies, its small parent can be kept instead, so that it's merged there. That worked, but once the buffers were fixed, the mapper found as good a split without it.
- **When a module meets its limits but the design gets slower, the limits are wrong.** Compare the module's own delay with that of the design for each try in `refine`. That found two bugs, which had looked like bad luck with the order of changes. Printing the lines in the report works, because `dbg` does nothing in a release build.
- **Small changes move the results.** Other orders of the same steps moved the delay or area of `ibex_core` by several percent in either direction. Measure `ibex_core` with `--period 1300 --keep-levels 1`, with `--keep-levels 1`, with `--period 1300 --keep-from 500`, with `--period 1300 --keep-from 1`, and `gemm_layer` with `--keep-from 300`.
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
