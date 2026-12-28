# Decision 0002 — Do our own buffering and sizing, and recover origins by simulation

**Status:** Accepted (2026-12-28).

**Current architecture:** [Mapping](../mapping.md).

**TL;DR.** In the context of mapping with ABC while every gate must name its RTL lines, facing passes that drop or blur origins, we chose to size and buffer in our own code and to recover origins by comparing functions in simulation, accepting that we maintain a timer and that new gates get an approximate line.

## Context

[Decision 0001](0001-separate-synthesizer-with-its-own-two-level-ir.md) used the origin-tracking ABC branch as an external mapper. Two problems followed.

First, that branch doesn't carry origins from GIA into ABC's older network, where `buffer` and `upsize` run. Sizing had cut delay by about 58% in our ABC runs, so leaving it out wasn't an option.

Second, restructuring matters for control logic, and it blurs origins. With plain `&nf -p`, `ibex_id_stage` on ASAP7 was 2.4 times slower than Yosys and ABC's speed script. With restructuring it was slightly faster than them. The ABC branch keeps origins through `&dch`, with the limits measured in the [spike](spikes/abc-origin-precision.md). After recipes that contain `&if -g` or `&synch2` it wrote no origins at all.

## Decision

1. Buffer and size in our own code, with a static timer on top of the technology model. ABC sees only a generated library with one gate per function.
2. Give each AND its origins when we build the graph. After ABC, simulate both graphs with the same random inputs. A signal with the same function as one of ours takes its origins.
3. A signal that matches nothing takes the origins of the logic it feeds. ABC's own claim narrows that down when the two overlap.
4. Judge origins with a separate checker that simulates the finished netlist and shares no code with the tool.

## Alternatives considered

- **Size in ABC and match gates by name afterwards** — rejected because buffering and resizing in ABC would need a second recovery step, and ABC times each arc from one library with no origins to report.
- **Size in OpenROAD** — rejected for the prototype because choosing between arithmetic structures needs sized timing during synthesis. OpenROAD still resizes after placement.
- **Fix every ABC pass to carry origins** — deferred. The maintainer put the `&dch` fix after the prototype, and `&if -g` and `&synch2` would need the same work.
- **Only use passes that keep origins** — rejected because of the delay on control logic given above.
- **Prove matches with SAT instead of simulation** — rejected for now. A wrong match gives a wrong source line, not wrong logic, and the checker measures how often that happens.

## Consequences

- Any ABC works, including one without the origin branch.
- We can try restructuring recipes freely, because origins no longer limit the choice.
- We own a timer. It has to be checked against OpenSTA, and it has no wires yet.
- Gates that compute something new get a line from nearby logic, which isn't exact.
- Signals that almost never change in simulation can be missed or matched wrongly.

## Walk-back options

- **If ABC passes learn to carry origins precisely** — use ABC's claim first and keep simulation as the check.
- **If our timer falls behind on wires or corners** — hand sizing to OpenROAD and keep our timer for choosing structure.

## Links

- [Decision 0001](0001-separate-synthesizer-with-its-own-two-level-ir.md)
- [Spike: ABC origin precision](spikes/abc-origin-precision.md)
