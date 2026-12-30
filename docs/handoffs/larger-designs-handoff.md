# Handoff — Larger designs (modules can be kept, and ABC knows when their inputs arrive)

**Created:** 2026-12-30
**Working tree:** clean
**Branch:** main

## Goal & next-up

**Goal of this session:** map designs with many copies of a module without flattening them, at little cost in speed and area. This is WS3 of the [plan](../plans/larger-designs.md).

**Next session should pick up:** check that the netlist of `gemm_layer` with modules kept does what the RTL does. It went from 838 to 423 ps, and only its timing has been checked, with OpenSTA. `seq_mac`, the one module that's kept, was mapped by itself from its RTL, flat and with modules kept. Those netlists match the RTL in simulation, and the proof ran out of time. What's left is the whole design: the 400 uses of `seq_mac`, and the logic and buffers around them. Proving that part with `seq_mac` as a black box avoids the multipliers.

**Verification command:**

```sh
~/.blood/bin/blood test
~/.blood/bin/blood build synth.main -o build/synth
python3 tests/gate/check_netlists.py SYNTH_IMPORT build/synth ABC LIBERTY... \
  --rtl importer/tests/rtl/{boundaries,hierarchy,macros,kept_clocks}.sv "--map=--keep-levels 9"
# Expect: 48 tests pass, "ok: built", and "ok" for each of the four files.
```

A build that's refused leaves the old binary in place, so check for `ok: built`.

## Done this session

| Pull request | Subject |
|---|---|
| #2 | Keep modules, map them separately and link them for timing |
| #3 | Choose what to keep, by a file, by levels or by size |
| #4 | Tell ABC when the inputs of kept modules arrive |
| #5 | Buffer the pins of macros and kept modules, and don't miss a period that can be met |

## Open follow-ups (priority-ordered)

### 1. Equivalence of large netlists that keep modules (medium)

See above for `gemm_layer`. `ibex_core` with modules kept hasn't been proved either. Proofs per module are step 4 of WS3. These netlists haven't been proved again since the change to selects: `ibex_core`, `ibex_cs_registers`, `ibex_ex_block`, `ibex_multdiv_fast` and `mock-alu`.

### 2. Remap before deciding what to inline (small)

`Linked.crossed` picks the modules in the way of slow paths from netlists that ABC made without arrivals. `ibex_core` at 1000 ps inlines all of them and takes 71 s instead of 32. See whether calling `Kit.draft_late` first saves any.

### 3. A better search in `Kit.refine` (small to medium)

It changes one module at a time and never goes back. `ibex_core` with `--keep-levels 1` gives 1162 ps, and an earlier version found 1120 ps. Sizing for 99.8% of the period, to avoid near misses, made things worse.

### 4. Arrivals for flat designs with RAMs (small)

Three flat designs without macros gained about 2% in delay for twice the time. RAM outputs arrive much later than registers, so designs with RAMs may gain more. To try it, let `map` call `Kit.refine` when there's only one unit.

### 5. Buffers for critical pins of macros (small)

`Netlist.isolate` moves relaxed sinks of a critical net behind a buffer, but only sinks that are gates or registers. Pins of macros and kept modules stay where `prepare` put them.

### 6. Map modules in parallel (small)

`Kit.map_parts` maps one module after another. Each needs the cells of its children, but the others could run at the same time.

## Critical context

- **To test the arrivals, force them.** The small designs in the netlist check rarely end up with a draft made with arrivals: 1 of 13 modules did. For the pull request, a changed copy of `refine` that always took such a draft was built and proved too. With it, 12 of the 13 used one.
- **`refine` needs a way out.** Drafting with arrivals from the first link made `gemm_layer` 18% slower than no arrivals at all, until `refine` also tried the best draft without them.
- **Keeping small wrappers was tried and dropped.** When inlining a module would make 400 copies, its small parent can be kept instead, so that it's merged there. That worked, but once the buffers were fixed, the mapper found as good a split without it.
- **Small changes move the results.** Other orders of the same steps moved the delay or area of `ibex_core` by several percent in either direction. Measure `ibex_core` with `--period 1300 --keep-levels 1`, with `--keep-levels 1`, with `--period 1300 --keep-from 500`, and `gemm_layer` with `--keep-from 300`.
- **The ABC in use** is upstream commit `f53b016`, unmodified. Its `&dch` loses some origins. The user has said that fixing this can follow the prototype.

## References

- [Plan for larger designs](../plans/larger-designs.md): state of all workstreams
- [Mapping reference, section "Modules"](../architecture/mapping.md#modules): how it works, and all results
- [Decision 0006](../architecture/decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)

## Migration note

- Follow-ups 1 to 6 go to WS3 in `docs/plans/larger-designs.md`, unless they're done.
- The first three points of critical context go to the sections "Tests" and "Modules" of `docs/architecture/mapping.md`.
- Then `git rm docs/handoffs/larger-designs-handoff.md` in the same commit.
