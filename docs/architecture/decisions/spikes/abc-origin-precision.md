# Spike — ABC origin precision

**Status:** Resolved (2026-12-28). Origins are exact through `&nf`, but `&dch` and `&dc2` keep only output-driver origins.

## Question

The origin-tracking ABC branch reports about 100% coverage. Does each mapped gate name the right original node, or only some node?

## Method

We used `robtaylor/abc@origin-tracking-clean` at `3632a04`, with a [small patch](abc-origin-precision/abc-dump-origins.patch) that makes `&origins` dump the graph. Each AND node started as its own origin. After a pass, [`check.py`](abc-origin-precision/check.py) simulated both graphs with 4,096 random patterns. When a new node had the same function as an original node, that original should have been in its origin set.

The test designs were ABC's `i10.aig` and picorv32. Mapping used Nangate45. For mapped flows, only nodes that became cells were counted.

### Reproducing it

Apply the patch to ABC at `3632a04` and build it. Then, for each design and flow:

```sh
rm -f dump.txt
ORIG_DUMP=dump.txt ./abc -c 'read_lib -a -G 250 nangate45_typ.lib; &r i10.aig; &origins_id; &origins; &dch -f; &nf; &origins'
uv run abc-origin-precision/check.py dump.txt 'i10 dch nf'
```

`i10.aig` is in the ABC repository. The picorv32 AIG came from Yosys 0.72+post (git sha1 ce77108c5df1b0fb4cbe2edbc2953d702f:

```sh
yosys -p "read_verilog picorv32.v; hierarchy -top picorv32; proc; flatten; opt; memory -nomap; memory_map; techmap; opt -fast; async2sync; dffunmap; setundef -zero; aigmap; opt_clean; write_aiger -zinit pico.aig"
```

The SHA-256 prefixes are `f862900d19d41857` for `picorv32.v` and `2efd0b32eb580e4e` for the Liberty file.

## Result

| Flow | Cells with an origin, i10 / picorv32 | Same-function cells naming the true origin, i10 / picorv32 | Original nodes still named anywhere, i10 / picorv32 |
|---|---|---|---|
| `&nf` | 100% / 100% | 100% / 100% | 46% / 44% |
| `&syn2; &nf` | 84% / 96% | 58% / 75% | 19% / 23% |
| `&dch -f; &nf` | 86% / 66% | 26% / 44% | 8% / 8% |

Output drivers are 8% of the original nodes in both designs. So after `&dch`, nothing else is named. `&dc2` alone behaves the same way.

The cause is `Gia_ManOriginsAfterRoundTrip` in `src/aig/gia/giaDup.c`. It copies origins for inputs and output drivers, then spreads the drivers' origins down through the logic. Choice nodes that no output reaches get none.

## Limits

- The check works on AND nodes, which is stricter than source lines. Several nodes often share a line, so line-level precision should be better.
- Inputs had no origin in this test. In the real Yosys flow they may, so coverage there can be higher.
- Matching by simulation can't confirm equivalence. It can only suggest it.

## Suggested fix

Match old and new nodes by simulated function after the round trip, then fill the rest from their fanins as `Gia_ManOriginsDupFill` does. In picorv32, 69% of the mapped cells had a same-function original, so they could be restored directly. This hasn't been built.
