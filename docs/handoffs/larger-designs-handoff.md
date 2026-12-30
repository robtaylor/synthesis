# Handoff — Larger designs (modules can be kept, and ABC knows when their inputs arrive)

**Created:** 2026-12-30
**Working tree:** clean
**Branch:** main

## Goal & next-up

**Goal of this session:** map designs with many copies of a module without flattening them, at little cost in speed and area. This is WS3 of the [plan](../plans/larger-designs.md).

**Next session should pick up:** merge the modules inside one processing element of `gemm_layer`, without copying it 400 times. `Kit.map_all` in `src/gate/flow.blood` keeps `qadd` and `qmult` because inlining each one makes 400 copies. Inlining them into a parent that's itself kept would make far fewer. First find out why `Parts.copies` counts 400 there, and which module could be that parent.

**Verification command:**

```sh
~/.blood/bin/blood test
~/.blood/bin/blood build synth.main -o build/synth
python3 tests/gate/check_netlists.py SYNTH_IMPORT build/synth ABC LIBERTY... \
  --rtl importer/tests/rtl/{boundaries,hierarchy,macros,kept_clocks}.sv "--map=--keep-levels 9"
# Expect: 47 tests pass, "ok: built", and "ok" for each of the four files.
```

A build that's refused leaves the old binary in place, so check for `ok: built`.

## Done this session

| Pull request | Subject |
|---|---|
| #2 | Keep modules, map them separately and link them for timing |
| #3 | Choose what to keep, by a file, by levels or by size |
| #4 | Tell ABC when the inputs of kept modules arrive |

## Open follow-ups (priority-ordered)

### 1. Merge modules inside one processing element (medium)

See above. With one recipe, `gemm_layer` with modules kept is still 27% slower and 17% larger than flat.

### 2. Remap before deciding what to inline (small)

`Linked.crossed` picks the modules in the way of slow paths from netlists that ABC made without arrivals. `ibex_core` at 1000 ps inlines all of them and takes 71 s instead of 32. See whether calling `Kit.draft_late` first saves any.

### 3. A better search in `Kit.refine` (small to medium)

It changes one module at a time and never goes back. Keeping `ibex_ex_block*` and `ibex_if_stage*` in `ibex_core` got 4% larger with arrivals.

### 4. Arrivals for flat designs with RAMs (small)

Three flat designs without macros gained about 2% in delay for twice the time. RAM outputs arrive much later than registers, so designs with RAMs may gain more. To try it, let `map` call `Kit.refine` when there's only one unit.

### 5. Equivalence of large netlists that keep modules (medium)

`ibex_core` and `gemm_layer` with modules kept were only timed with OpenSTA, not proved equivalent. Proofs per module are step 4 of WS3. These netlists haven't been proved again since the change to selects either: `ibex_core`, `ibex_cs_registers`, `ibex_ex_block`, `ibex_multdiv_fast` and `mock-alu`.

### 6. Map modules in parallel (small)

`Kit.map_parts` maps one module after another. Each needs the cells of its children, but the others could run at the same time.

## Critical context

- **To test the arrivals, force them.** The small designs in the netlist check rarely end up with a draft made with arrivals: 1 of 13 modules did. For the pull request, a changed copy of `refine` that always took such a draft was built and proved too. With it, 12 of the 13 used one.
- **Arrivals have to be fresh, or `refine` needs a way out.** Drafting with arrivals from the first link made `gemm_layer` 18% slower than no arrivals at all, until `refine` also tried the best draft without them.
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
