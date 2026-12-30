# Handoff — Larger designs (modules can be kept, and ABC knows when their inputs arrive)

**Created:** 2026-12-30
**Working tree:** clean
**Branch:** main

## Goal & next-up

**Goal of this session:** map designs with many copies of a module without flattening them, at little cost in speed and area. This is WS3 of the [plan](../plans/larger-designs.md).

**Next session should pick up:** stop `Kit.refine` from sizing the same draft twice (follow-up 2), which should win back some of the time that #9 costs designs with macros. Then map independent modules at the same time (follow-up 4). Remapping before deciding what to inline was tried, and it made designs larger.

**Verification command:**

```sh
~/.blood/bin/blood test
~/.blood/bin/blood build synth.main -o build/synth
python3 tests/gate/check_netlists.py SYNTH_IMPORT build/synth ABC LIBERTY... \
  --rtl importer/tests/rtl/{boundaries,hierarchy,macros,kept_clocks}.sv "--map=--keep-levels 9" --break 8
# Expect: 48 tests pass, "ok: built", "ok" for each of the four files, and all 104 wrong netlists found.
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

## Open follow-ups (priority-ordered)

### 1. A better search in `Kit.refine` (small to medium)

It changes one module at a time and never goes back. `ibex_core` with `--keep-levels 1` gives 1162 ps, and an earlier version found 1120 ps. Sizing for 99.8% of the period from the start made things worse. After a near miss, the module is now sized again for less time, which helps.

### 2. Don't size the same draft twice in `Kit.refine` (small)

Each round sizes all drafts of a module, even if its period and surroundings haven't changed. In a flat design with a macro that easily meets its period, that's all of them. Remember what each was sized for, including the cells of the modules inside.

### 3. Buffers for critical pins of macros (small)

`Netlist.isolate` moves relaxed sinks of a critical net behind a buffer, but only sinks that are gates or registers. Pins of macros and kept modules stay where `prepare` put them.

### 4. Map modules in parallel (small)

`Kit.map_parts` maps one module after another. Each needs the cells of its children, but the others could run at the same time.

### 5. Proof of `ibex_ex_block` (medium)

It's the only module of `ibex_core` without a proof. This belongs to WS6, with the other designs that have multipliers.

### 6. Let `Condition.implies` look inside `!(x & y)` (small)

`excludes` does since #9, but `implies` and `ReadUse.ignores` still take it as one item. That can cost a register or a macro. One function that says whether a condition forces a literal could serve all three.

## Critical context

- **Test the proof after changing it.** `check_netlists.py --break 8` makes wrong netlists, and the proof has to fail on them. Yosys's `opt` after a first round of `equiv_simple` removed points that weren't proved yet, so wrong netlists passed. `connect -set` without `-nounset` takes away drivers.
- **To test the arrivals, force them.** The small designs in the netlist check rarely end up with a draft made with arrivals: 1 of 13 modules did. For the pull request, a changed copy of `refine` that always took such a draft was built and proved too. With it, 12 of the 13 used one.
- **`refine` needs a way out.** Drafting with arrivals from the first link made `gemm_layer` 18% slower than no arrivals at all, until `refine` also tried the best draft without them.
- **Keeping small wrappers was tried and dropped.** When inlining a module would make 400 copies, its small parent can be kept instead, so that it's merged there. That worked, but once the buffers were fixed, the mapper found as good a split without it.
- **Small changes move the results.** Other orders of the same steps moved the delay or area of `ibex_core` by several percent in either direction. Measure `ibex_core` with `--period 1300 --keep-levels 1`, with `--keep-levels 1`, with `--period 1300 --keep-from 500`, with `--period 1300 --keep-from 1`, and `gemm_layer` with `--keep-from 300`.
- **The ABC in use** is upstream commit `f53b016`, unmodified. Its `&dch` loses some origins. The user has said that fixing this can follow the prototype.

## References

- [Plan for larger designs](../plans/larger-designs.md): state of all workstreams
- [Mapping reference, section "Modules"](../architecture/mapping.md#modules): how it works, and all results
- [Decision 0006](../architecture/decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)

## Migration note

- Follow-ups 1 to 4 go to WS3 in `docs/plans/larger-designs.md`, unless they're done. Follow-up 6 goes to WS2.
- The first four points of critical context go to the sections "Tests" and "Modules" of `docs/architecture/mapping.md`.
- Then `git rm docs/handoffs/larger-designs-handoff.md` in the same commit.
