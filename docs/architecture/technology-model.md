# Technology model

*Reference: the current design as it stands in the code. The why lives in the decision records linked from each section; the not-yet-built work is under [Implementation status](#implementation-status). Present tense means "true today". If a claim here is stale, the code moved and this doc didn't.*

The technology model answers questions about a process, such as which cells compute a function and how long one takes at a given slew and load. It's the only part of the synthesizer that sees a cell name. It lives in `src/tech/`. Rationale: [Decision 0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Implementation status

**Implemented:** reading NLDM Liberty files, cell roles, matching by function, and delay, slew, area and leakage for one corner.

**Not done:**

- Costs for whole operators, such as an adder of a given width. They need the mapper, so they come with the arithmetic work.
- An uncertainty on every answer. Today a delay only says whether it was inside the library's table.
- Wire delay, dynamic power, several corners and variation tables.
- User overrides such as extra `dont_use` cells. OpenROAD-flow-scripts excludes some ASAP7 cells that Liberty doesn't mark.
- Looking up flops, clock gates and adders by role. Passes read `Cell.role` for now.
- Synchronous resets built into a flop. Such a cell is listed as unknown.
- What a RAM macro does. The model has the pins and timing of each, and [descriptions](mapping.md#choosing-ram-macros) say the rest.

## Reading Liberty

`liberty.blood` reads the file's structure and `library.blood` gives it meaning. A library can be split over several files, as ASAP7's is. Files that measure delay at different thresholds can't be combined. If only the slew thresholds differ, by the same factor for both edges, as they do between ASAP7 and its RAMs, slews are converted to the way the first file measures them, taking each as part of a straight ramp.

Times become picoseconds, capacitances femtofarads and leakage picowatts. The unit's power of ten joins a number's decimal text before it's read, so two files that differ only in their units give the same results to the last bit. Area stays as written, because Liberty gives it no unit.

A cell's leakage is `cell_leakage_power` if the file has it. Otherwise it's the total over the supplies, averaged over the input values.

A file that isn't valid Liberty is refused, with the line. A single cell that can't be read is kept with the role unknown and the reason, and the rest of the library still works.

A `bus` has a pin for every bit of its type, even if the file only describes the whole. A pin can also be written as a range, such as `pin (A[7:0])`. A cell isn't read if a pin has no direction, or if a bus lists pins that aren't bits of its type.

Power tables, CCS data and three-state enable arcs are skipped.

## Cell roles

`roles.blood` works out what each cell does from its functions. Cell and pin names are never used.

| Role | How it's recognised |
|---|---|
| Logic | Every output has a function of the inputs. Constants, buffers and inverters are logic too |
| Adder | A logic cell with two outputs that are the parity and the carry of the same two or three inputs. Either can be inverted |
| Flop or latch | One `ff` or `latch` group. The enable and scan inputs are found by taking the next-value function apart |
| Clock gate | `clock_gating_integrated_cell` |
| Three-state, memory, physical | A `three_state` pin, a `memory` group, or no outputs |
| Unknown | Anything else, with the reason |

A flop is described as seen at its output pins, all of which are listed. Most ASAP7 flops output the inverse of their data, so a pin that sets the stored value counts as a clear there. A cell with several bits lists the data and output pins of each.

The scan pins come from `nextstate_type` or `test_cell` if the library has them, as sky130hd and gf180 do. Otherwise, if a flop chooses between two data pins, the one selected by a 1 is taken as the scan input.

## Matching

`Model.matches` takes a truth table of up to 6 inputs and returns every cell output that computes it, smallest first, with the pin for each input. Every input order of every cell is worked out when the library is loaded, so a lookup is one hash. Inversions matter: asking for `A & B` doesn't return a NAND.

If two inputs can be swapped without changing the function, only one of the two assignments is returned. Their delays can differ, so a pass that sizes gates has to try the swap itself.

A cell marked `dont_use` is returned only if no other cell computes the function.

## Delay

`Model.delay` gives the delay and slew from one edge of an input to one edge of an output. It interpolates in the library's tables, and carries on in a straight line outside them. It returns the worst case over the conditions on the other pins. The load is what the net adds. The model adds the output pin's own capacitance.

An output can depend on another output. In ASAP7's full adder, the sum has arcs from the carry pin as well as from the inputs. `Model.delay` doesn't follow such a chain, so the caller has to.

The edge caused by releasing a clear or preset is ignored, as in OpenSTA.

## Commands

`synth cells` lists a library's cells with their roles. `synth stubs` prints a Verilog declaration of each memory, so that RTL which uses one can be imported. `synth delays` looks up delays for a file of queries, each a line of `CELL FROM TO SLEW LOAD` in picoseconds and femtofarads.

## Tests

The scripts in `tests/tech/` need Liberty files, which aren't in this repository.

- `compare_opensta.py` gives each pair of pins that has an arc a random slew and load from its own table's range or just beyond. It compares every arc between them with OpenSTA, and the worst case from `Model.delay` too. ASAP7 RVT, sky130hd, Nangate45 and gf180 (7-track, 5 V) all agree at their typical corner. It skips three-state cells and arcs that start at an output.
- `compare_scrambled.py` renames every cell and pin in a library and changes its units. The roles, areas, leakage and delays stay identical for the same four libraries.

`src/tech/tech_tests.blood` covers matching, flop roles, table layouts, units and broken files with a small library of its own.

## Decisions behind this

- [Decision 0001 — Separate synthesizer with its own two-level IR](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md)
