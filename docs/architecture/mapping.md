# Mapping

*Reference: the current design as it stands in the code. The why lives in the decision records linked from each section; the not-yet-built work is under [Implementation status](#implementation-status). Present tense means "true today". If a claim here is stale, the code moved and this doc didn't.*

Mapping turns a checked module into a sized netlist of library cells in Verilog, where every cell names its RTL lines. The command is `synth map`, and the code is in `src/gate/`. ABC does the logic restructuring and matching as a separate process. Rationale: [Decision 0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) and [Decision 0002](decisions/0002-do-our-own-buffering-and-sizing-and-recover-origins-by-simulation.md).

## Implementation status

**Implemented:**

| Part | Where |
|---|---|
| And-inverter graph with origins | `aig.blood` |
| Adders, multipliers and sums of products | `arith.blood` |
| Nested selects | `select.blood` |
| Choosing RAM macros for memories | `ports.blood`, `ram.blood`, `place.blood`, `edit.blood` |
| Building memories from flops | `memory.blood` |
| Word level to graph | `lower.blood`, `flops.blood`, `settle.blood` |
| Files exchanged with ABC, and running it | `xaiger.blood`, `abc.blood` |
| Origin recovery | `recover.blood` |
| Netlist and Verilog | `netlist.blood`, `verilog.blood` |
| Timing, buffering and sizing | `timer.blood`, `size.blood` |
| Trying several candidates, and mapping modules separately | `flow.blood` |
| Choosing which modules to keep | `keep.blood` |
| Linking modules for timing | `link.blood` |

**Not done:**

- Wire load and clock skew. Clocks are ideal and nets have only pin capacitance.
- Half-cycle paths. A path between flops on opposite edges is timed as a full cycle.
- One arithmetic style per sum. Every sum in a module gets the same one.
- Full-adder cells, scan flops and latches. The mapper never uses them.
- Hold fixing, power, and more than one corner.
- Protecting clock-domain crossings. The [specification](../spec/ir-text-format.md) says logic that feeds a crossing can't be restructured, but all logic goes to ABC together. An inverter can also end up between two synchronizer flops. `synth check` lists the crossings.
- Keeping the logic on asynchronous resets free of glitches, for the same reason.
- Choosing between clocks, which stops with an error at the RTL line.
- RAM macros for memories whose read isn't clocked, or that registers the address instead of the word. Neither gets a macro.
- RAM macros with pins for tests or margins, because a description can't say what to put on them.
- Copying a macro to get more read ports, and building memories from latches.
- Macros with a combinational path, such as a RAM with an asynchronous read. They stop with an error.
- Telling ABC when registers arrive in a flat design without macros. It was tried on 2026-12-30 with three of them: they got 1.5 to 2.5% faster, area changed by -2.7 to +4.3%, and mapping took about twice as long.
- Telling ABC when the outputs of a module are needed. Its mapper uses one required time for all of them.
- Dropping logic in a kept module that feeds only outputs that no parent reads.
- Files with more than one top module. The top one has to be the only module that no other uses.

## Lowering

`lower` builds an and-inverter graph. Each AND remembers up to 8 word-level nodes that asked for it.

A sum absorbs other sums that feed only it, so `a * b + c + d` becomes one heap of bits with one final adder. This also works through a cut to fewer bits, if the outer sum needs no more than those. Only the bits that something reads are built.

A sum with other uses keeps its own adder. With the `repeats` setting, its terms are also added again in each sum that uses it, so that those don't wait for its result. This made a 256-bit modular adder 3.7 times faster on ASAP7.

Products use plain partial products or radix-4 Booth recoding. Columns are reduced three bits at a time, always taking the earliest to arrive. The final adder is a prefix adder planned for the arrival time of each bit. Its `slack` setting allows extra depth in exchange for fewer cells, and its `fanout` setting limits how many longer spans share one. A comparison is a subtraction that keeps only the sign.

Muxes and indexed selects, which `case` and `if` become, are built one bit at a time by `Selects`. A select that only feeds another select becomes part of it, as a list of conditions and the values they choose. Equal values are joined, and branches that can't be taken are left out. A bit that a condition fixes, such as an opcode bit inside its own `case` item, becomes a constant. This took the decoder of Ibex from 4578 ANDs to 1480. Chains of more than 4 muxes whose conditions can overlap are built as a balanced tree instead, and so are chains of more than 64. Selects inside those aren't joined with them.

An OR of two opposite shifts whose amounts add up to the width becomes one rotation.

Each AND records who asked for it only once something uses the result, because `Selects` tries conditions that it may not need.

A register that needs a flop the library lacks can store its inverse, use the other clock edge through an inverter, or tie off controls it doesn't need. Enabled clocks become clock-gate cells. A gated clock rests low, whichever edge is used behind it.

## Clock gates in the RTL

Some designs model a clock gate with a register on the falling edge and an AND with the clock. NVDLA does. `clock_gates.blood` uses a clock gating cell of the library instead, because that gives the enable a full period and the register only half of one. The timer doesn't know about the half.

The register takes its value at the falling edge, but a real clock gate follows its enable for as long as the clock is low. So the enable may not change in that time:

- **Registers in the enable** have to use the rising edge of the same clock, or of one that's gated from it.
- **If a register in the enable has an asynchronous reset,** the same goes for what makes that reset.
- **If the design makes the clock,** such as with another clock gate, it can stay low for long. Then inputs and asynchronous resets aren't allowed in the enable either.
- **If the clock is a port,** inputs and resets are allowed, but have to keep still while it's low. The proof and the simulation assume that.

The mapper decides for each use, and prints a note with the reason if the register stays. `--clock-gates trust` uses the cell there too. That's for RTL whose clock gates are cells in the real chip anyway. The netlist can then differ from the RTL by a clock pulse, for example after a reset, and the notes say where. The proof treats the RTL as if it had real clock gates, so it still finds wrong enables. It inlines the modules that hand out such a clock, which it would do anyway. Without a clock gating cell that has a latch, for example with `--dont-use 'ICG*'`, nothing changes.

## Choosing RAM macros

`synth map --rams FILES` takes descriptions of RAM macros. Each is a module with the name and ports of a cell, which does what the macro does. Rationale: [Decision 0005](decisions/0005-describe-a-ram-macro-with-ordinary-rtl.md). This one gives nothing useful on its output while it writes:

```systemverilog
module fakeram7_256x32 (
    output reg [31:0] rd_out, input [7:0] addr_in, input we_in, input [31:0] wd_in, input clk, input ce_in);
    reg [31:0] mem [0:255];
    always @(posedge clk) if (ce_in) begin
        if (we_in) begin mem[addr_in] <= wd_in; rd_out <= 'x; end
        else rd_out <= mem[addr_in];
    end
endmodule
```

Import descriptions with `synth-import --max-array-bits 0`. Otherwise the importer makes registers of an array of up to 4,096 bits.

`ram_of` in `ports.blood` finds the ports of a memory, in a description or a design. A read needs a register behind it, with nothing but muxes in between. An enable becomes a list of bits that all have to be true or false. Comparing those lists shows that one thing implies another, or that two never happen together. Where the lists can't show it, the answer is no. A condition like `!(we & bank)` isn't a list, so it stays one item. `excludes` looks inside such an item, but `implies` doesn't yet. That can cost a register or a macro, but it can't make the netlist wrong.

`ram.blood` tries each macro with each choice of its ports. An enable of the macro is idle at one level, and only has the other while a port that wants it is in use. From that follows when a port would act without being asked, and which ports can't be used together. A macro is refused if:

- it can't do in one cycle what the design may ask for
- it would give something else than the design wants when a word is read and written at once
- it can't write parts of a word as small as the design does
- it uses the other clock edge
- it would write when the design doesn't

Gated versions of one clock count as the same clock here, and so do clocks that a `clocks sync` fact relates.

`place.blood` then builds what's needed around it:

- Several macros side by side for wider words, and several banks for more words.
- A register that keeps the word, if the macro's output changes at times when the design's doesn't.
- Registers for the other values of the muxes between the read and its register. This covers a RAM that returns the new data while writing.
- A mux for the address, if the design reads and writes different addresses but never at once.
- A check of the address, if a write outside the memory could otherwise reach one of its words.

The smallest choice wins, if it's smaller than flops. That area is an estimate: one flop, and a gate for each read and two for the enable, for each bit. Timing isn't considered, so a slow macro can win. The report has a line for each memory, with the macro or the reason that none fits.

## Memories

`build_memories` runs before lowering, on the memories that didn't become macros. It turns each word into a register, or into one register for each part that has its own enable, and each read into an `index` over the words. A ROM becomes constants. The words are named as in the RTL, such as `m[4]`, and parts add a number, such as `m[4].1` for the second byte. Rationale: [Decision 0003](decisions/0003-a-memory-owns-its-writes-and-reads-are-not-clocked.md).

## Macros

`macros.blood` matches each `inst` with a cell in the library before anything is lowered. Rationale: [Decision 0004](decisions/0004-an-instance-has-named-pins-and-no-meaning-of-its-own.md). It stops with an error if:

- the cell or a port doesn't exist, or a port has another width or direction
- an input isn't connected
- a clock pin gets something that the IR doesn't call a clock, unless it's a constant, or a clock goes to a pin that samples data
- the cell has a combinational path, or can switch an output off
- the library doesn't say when an output that's in use changes after a clock

A data input without a setup time only gives a warning, because RAMs often have pins for settings that don't change.

The bits on its inputs become outputs of the graph, and its outputs become inputs. The netlist holds macros apart from the other instances, because nothing ever resizes them. A macro always keeps its name from the RTL. A path can start at a macro's output, with the delay from its clock, and end at an input, with its setup time. Everything that feeds a macro counts as used.

As with flops, a macro on the falling edge gets a full clock period, so a path between the two edges looks better than it is. Falling-edge RAMs are common enough for that to matter.

Some RAM models give the same delay for any load. The first buffering pass therefore also limits the load on a macro's output to what the strongest buffer could drive.

## Registers that do nothing

Four kinds of register bits are left out, and each is reported with its line:

- Bits that can never leave their reset value. They become constants, which assumes the reset is applied before the register is used. A register with another power-up value stays, because its reset may come late or never.
- Bits without a reset that only ever load one constant. Their power-up value is `any`, so it can be that constant.
- Bits that always have the same value as an earlier one, which is used instead. Both have the same clock, edge and reset. If neither has a reset, their power-up values are `any`, so they can be the same.
- Bits that nothing reads, apart from other such bits.

`settle.blood` finds the first three by assuming too much and taking it back. It assumes that all bits with the same clock and reset value are the same, builds the logic again with that, and splits those that then load different things. That goes on until nothing changes, so two counters that go together are found too. After 500 rounds it gives up and leaves the registers in, because each round only settles one more stage of a long shift register. The whole search repeats until it finds no more, because leaving a bit out can show that others aren't needed.

Registers are only joined if there's a period. Designers sometimes copy a register on purpose, to split a large load. Ibex does that for part of the instruction. These are medians of `ibex_core` with its input in five orders, on 2026-12-31:

| Options | Before | With constants left out | Copies joined too |
|---|---|---|---|
| `--period 1300` | 1295 ps, 1170 | not run | 1292 ps, 1158 |
| `--period 1300 --keep-levels 1` | 1298 ps, 1308 | not run | 1296 ps, 1294 |
| `--keep-levels 1` | 1087 ps, 1377 | 1078 ps, 1388 | 1112 ps, 1374 |
| none | 827 ps, 1424 | 822 ps, 1469 | 823 ps, 1496 |

With modules kept and no period, joining made it 3% slower. In a flat design it made no difference that we could measure, because single runs vary by several percent.

With kept modules, some registers only do nothing because of what's around their module. So `find_idle_everywhere` searches the flat design first. A bit of a kept module is left out if it has the same constant in every use of the module, or isn't read in any. If the uses don't agree, the bit stays, and so does everything that was only constant because of it, or that's only read by it. The mapper reports such bits with `as used here` at the end. Copies aren't joined across modules, because the one that's used instead could be in another module.

Synchronizers are always kept. So are registers without a reset whose power-up value isn't `any`. A power-up value can't be kept in a flop, so it gives a warning.

## Candidates

`flow.blood` builds up to 23 netlists for a module, in parallel. It first tries eight arithmetic styles with one ABC recipe, leaving out those that give the same logic as another. If the design has only this module, and no period is given, it also tries each style with the quick recipe `&nf`, because the best style can be another one there. With several modules, the style that's best for one of them isn't always the best for the design. It then tries seven more recipes with the best style. While `--keep-from` is still deciding what to inline, that second step waits, because most of those netlists would be thrown away. The recipes differ in how much they restructure and how much delay they trade for area.

ABC takes about 90% of the CPU time for `ibex_core`, and in the first recipe, `&dch` and `&synch2` take about 80% of that. They look for other structures of the same logic with a SAT solver. So recipes that begin with the same rounds share them. `Recipe.first` ends with `halfway.xaig` in the candidate's directory, and `Recipe.from` says which recipe to go on from. The netlists are the same as with separate runs, for 22% less CPU time. The report has all commands of each recipe, to repeat it with `--recipe`. Cheaper versions of `&dch` don't pay off: with `-g` or `-x`, `ibex_core` got 6 or 9% slower.

For a design with many small modules, the rest counts more. `link` merges families that several modules have, because the timer works out the paths of every cell in each family. The files for ABC are written without waiting for the disk. Together, that maps the UART of LogikBench with 59 modules in 15 s instead of 111, and `koios-softmax` with 39 modules in 32 s instead of 92. The netlists don't change.

Each candidate is buffered and sized before they're compared. Of those that meet `--period`, the one with the lowest price wins. If none does, or no period was given, the winner has the lowest price of those within 2% of the fastest. Without a period, a flat design should be as fast as possible. The [price](#leakage) combines area and leakage. The report lists them all.

Sizing is a random search, and the period that it aims for moves the result by 1 to 3% either way, with no trend. So for a flat design without a period, `Kit.size_again` sizes the three fastest candidates again for five other periods, and keeps the fastest result of each. Over 22 flat LogikBench designs on 2026-12-31, that made them 0.5% faster and 1.0% larger on average, and none slower. With three periods instead of five, `blocks-openpiton` got 1.9% slower.

ABC gets a generated library with one gate per function, with names of its own. Its delays come from the technology model.

## Cache

ABC takes 80 to 90% of the CPU time. With `--cache DIR`, `synth map` keeps every result of ABC in that directory, and uses it when a later run needs the same one. The name of a result is a hash of all that ABC gets: the logic, the gates, the arrivals, the commands and the ABC program itself. So a result never gets out of date, and the netlist is the same as without a cache. After an upgrade of `synth` or ABC, or with another library, there are simply no results yet. The code is in `cache.blood`.

ABC runs with `-s`. Otherwise it would run the commands of any `abc.rc` that it finds, which the hash doesn't cover. It doesn't cover files that a `--recipe` reads either, or a program that a script given as `--abc` starts. Delete the cache if one of those changes.

Nothing is ever removed from the directory. It can be deleted at any time, and several runs can use it at once. `ibex_core` with one set of options takes about 8 MB.

Times for `ibex_core --keep-levels 1` on 2026-12-31, as single runs:

| Run | Without a cache | With one from the run before |
|---|---|---|
| Nothing changed, `--period 1300` | 19 s | 5 s |
| Without a period before, now `--period 1300` | 31 s | 5 s |
| One line of `ibex_controller` changed, `--period 1300` | 22 s | 15 s |

An edit in one module changes when signals arrive in the others. Each module is also mapped for its arrivals, and those results can't be used again.

`--effort quick` leaves those drafts out. A flat design has none, so there it leaves out the seven extra recipes instead. This is `ibex_core` after the same edit, with the cache from before it, on 2026-12-31:

| Options | Full | Quick | Delay, quick | Area, quick |
|---|---|---|---|---|
| `--keep-levels 1 --period 1300` | 14 s | 4 s | +0.4% | +6.9% |
| `--keep-levels 1` | 29 s | 25 s | +2.3% | +2.3% |
| `--period 1300` | 53 s | 29 s | +0.7% | +3.0% |

So it helps most with kept modules and a period. It's a bad choice for a flat design without a period: `ibex_core` gets 6 to 13% slower, for about 30% less CPU time. Don't use it to judge a small change: here the full runs say that the edit saves 1.5% of area, and the quick ones that it costs 3.5%.

## Origins

Restructuring in ABC blurs or drops origins, so `recover.blood` works them out again. It simulates the graph before and after ABC with the same 10,240 random input patterns. A signal that has the same function as one of our gates that's in use, or its inverse, gets that gate's origins. Any other signal gets the origins of what it feeds. Rare signals, which change in fewer than 8 patterns, must also depend on the same inputs to match.

The simulation goes through all signals for 512 patterns at a time, and through the inputs that each signal depends on for 64 inputs at a time. Keeping all of that at once took memory that grew with the square of the module.

A buffer takes the origin of its driver. Every cell in the Verilog has a `src` attribute with up to 24 places. Flops also have a `register` attribute with the RTL name and bit, and `is_inverted` says whether the flop stores the inverse.

## Modules

By default, `synth map` inlines every module into the top one. It can also map some of them on their own, and then the netlist has a module for each. Rationale: [Decision 0006](decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md). There are three ways to say which:

- **`--keep FILE`** keeps the modules that a file lists. Each line is `keep NAME` or `inline NAME`, and a `*` in a name stands for any text. `keep` also keeps every module above, so it's enough to list the bottom-most ones. Everything else is inlined. `inline` makes an exception, and later lines win. A name that matches no module is an error. Comments start with `#`.
- **`--keep-levels N`** keeps the modules up to N levels below the top. A module that's used at several levels counts at the highest.
- **`--keep-from N`** leaves the choice to the tool. It keeps modules with at least N ANDs of logic, unless they turn out to be on a slow path. Together with `--keep-levels`, it only inlines the smaller modules.

For example, this keeps the execution block of `ibex_core` and the core around it:

```text
# The ALU and the multiplier are inlined into it.
keep ibex_ex_block*
```

`--write-keep FILE` writes a file that keeps the same modules as the current run. That's a way to start from what the tool chose and edit it. The names are those in the IR, which include the parameters. The code is in `keep.blood`.

First, `Design.push_constants` looks for inputs that get the same constant in every use of a module, and uses the constant inside. An undefined value counts as 0 there, as it does everywhere else in the mapper. Then modules are mapped children first, all as fast as possible. `Hierarchy.steps` puts those that don't use each other in one step, and a step's modules are mapped at the same time. A parent sees a mapped child as a cell of the library, described by `Linked.describe`. A path through a child looks like one that ends at its input and another that starts at its output, at the times that they really have. An output gets later with its load, and an input is needed earlier if it switches slowly, as with any cell. Without the second part, the parent saves area with weak gates in front of the child, and the time that this costs inside comes as a surprise.

`link` puts the mapped modules together into one flat netlist, which the usual `Timer` times. This serves two purposes:

- **Finding modules in the way.** `Linked.crossed` finds modules with a slow path that has at least 12% of the slowest path's delay on each side of a port. Nothing can restructure the logic on both sides together, so such a path would stay slow. With `--keep-from` alone, the module is inlined, and its parents are mapped again. When no more modules are in the way, the other recipes are tried and the check is repeated. With the other options it stays, and the report says so. A path that meets `--period` doesn't count. All the copies together may add up to half of the cells that the design has with each module counted once. Modules over that limit are kept, and the report names them. `Design.copies` counts the copies up to the next module above that may stay. That includes one that was inlined for having too little logic, because it stays once it holds the logic of others.
- **Mapping again for what's around.** `Kit.draft_late` runs ABC again for each module, with the latest arrival of each input of its logic over all uses of the module. Then `Kit.refine` goes through the modules up to eight times, or until nothing gets better. It aims for 3% less time than the design takes, or for the period if that's longer. If the design doesn't meet the period, it then goes through them up to three more times and aims for just the time the design takes, because most modules don't need to be any faster. It sizes all drafts of a module for the latest arrival, earliest requirement and largest load over all its uses. In the whole design, it tries the best draft, and also the best of those that were made without arrivals. It keeps a change only if the design gets better. Without a period, faster is better at first, whatever it costs, because a costly change can pay off later. Then `Kit.refine` goes back to the design with the lowest price × delay⁴ of all that it tried, also those that it didn't keep. From there on, more speed has to lower that score. If a module saves area but makes the design up to 5% too slow, it's sized again for a little less time, up to three times. Drafts keep their sizes from the round before if nothing around or inside the module has changed since. That saves 3 to 9% of the CPU time for small designs with a RAM and a period, and nothing measurable for `ibex_core`.
- **Sharing the time of a path that comes back.** A path can leave a module, go through others and enter it again. If the module could use all the slack of that path each time, the design would end up too slow, although the module meets its limits. `Linked.returning` finds the nets on such paths. On those, both sides count on a time halfway between arrival and limit. If each part of a path keeps to these times, the whole path meets its limit. That includes an output that's connected straight to an input of the same use, without any logic outside.
- **Several uses in a row.** If a path goes from one use of a module to the next, the worst over all uses combines the late inputs of the last use with the early limits of the first. No use really has that, and the module gets larger than necessary. So `Kit.refine` also sizes the module for only its most critical use, which `Linked.critical_use` finds. There, the agreed time on each net is as far along as the net is on its slowest path. With halfway, the uses in between would get none of the spare time. The change stays only if it makes the whole design better.

An output can come straight from an input of its module. It's one wire, so `Design.see_through` connects what such an output feeds to the net at the input, and leaves the output pin open. Then the parent sees all loads on that net, and times it once.

One net can also be on several pins of a module, such as copies of a sign bit. Its load has to count once:

- **Outputs.** While a module is sized, each of them has the whole load outside, and `Bound.outside` says which ones share it. The timer counts it once for each net, so a draft that drives these outputs from separate gates still sees a load on all of them. The parent doesn't know that such outputs are one net, so it times each of them without the load of the others. Adding that load made no difference to any design we measured.
- **Inputs.** `Linked.port_loads` has the load that a module itself puts on each pin. When each pin had the load of the whole net, a net on 13 pins of Gemmini's tile looked 13 times as heavy. The mesh added large buffers for a path that wasn't slow.
- **An output and an input of the same use.** The input's load is part of what the output drives outside, both for the module and for its parent. `ibex_id_stage` has five such nets.

If a module meets its limits but the design gets slower, what the module sees is wrong. Both the slews and the loads of the inputs were found that way: each time the mesh around the tiles was sized again, Gemmini got slower.

ABC gets the arrivals twice, because its commands read them from different places. `&nf` takes them in ps from a file of constraints. `&syn2`, `&syn4` and `&b` take them as levels from the timing part of the XAIGER file, with one fanout-of-4 delay as a level. `&if` works with that too, but `&dch` and `&synch2` ignored them in our test and can undo what the others did. No change to ABC was needed. In the report, `arrivals` marks the drafts that were made this way. A flat design with macros gets the same treatment, because a RAM's outputs arrive much later than registers.

These are always inlined, with a line in the report if you asked to keep them: modules with an output that's used directly as a clock, also through other modules, modules that use a clock on both edges, modules without inputs or outputs, and modules with the name of a library cell. If mapping modules separately closes a combinational loop, all of them are inlined and a note says so.

Results on ASAP7 before placement, on 2026-12-31. The times are from 2026-12-30. The last column is from before ABC knew about arrivals, and before pins of modules could go behind buffers:

| Design | Options | Modules left | Delay, ps | Area | Time, s | Delay and area before |
|---|---|---|---|---|---|---|
| `ibex_core` | `--period 1300` | 1 | 1291.5 | 1169 | 31 | the same |
| `ibex_core` | `--period 1300 --keep-from 500` | 2 | 1296.9 | 1200 | 48 | 1294.5, 1239 |
| `ibex_core` | `--period 1300 --keep-from 1` | 9 | 1270.9 | 1300 | 84 | not run |
| `ibex_core` | `--period 1300 --keep-levels 1` | 7 | 1298.4 | 1309 | 42 | 1298.4, 1538 |
| `ibex_core` | `--period 1300`, keeping `ibex_ex_block*` and `ibex_if_stage*` | 3 | 1289.3 | 1211 | 34 | 1289.1, 1313 |
| `ibex_core` | none | 1 | 796.7 | 1512 | 34 | the same |
| `ibex_core` | `--keep-levels 1` | 7 | 1065.1 | 1377 | 32 | 1166.9, 1446 |
| `gemm_layer` | `--keep-from 300` | 4 | 421.3 | 161,088 | 147 | 837.8, 134,543 |

The two times of 84 and 32 seconds are with modules mapped at the same time. The others are from before that. The time of 32 seconds also has more rounds of `Kit.refine`, which take about 7 of them. In turns on the same machine, `--keep-levels 1` took 50 seconds without it and 30 with it, for the same netlist. `--period 1300 --keep-from 500` hardly gains, because nearly everything ends up in one module. We couldn't tell for `gemm_layer`, because the machine was too busy.

The compute array of Gemmini has 1024 processing elements in 256 tiles, and about half a million cells. The Verilog is what [HighTide](https://github.com/VLSIDA/HighTide) had in its commit `0f386b8`, and imports as it is. With the tiles kept by name, it reaches 622 ps with an area of 71,463, before placement. With `--period 640` the area is 70,616, and at 700 ps it's 55,778. Before the mesh knew the load and the slews of each input, the area was 84,333 at 622 ps and 79,636 at 640 ps. With the cells that OpenROAD-flow-scripts allows, that change only gained 1%. The last row of tiles is a module of its own, where one gate drives 13 copies of a sign bit. While each copy counted the load of all of them, that module never got smaller, and the array was 5% larger at 700 ps. One tile mapped flat by itself takes 546 ps. The mesh around the tiles and the top are proved. The proofs of the two kinds of tile, with four multipliers each, didn't finish in four minutes, but both pass simulation against their RTL. With `--keep-from 300`, the mapper finds the tiles by itself and gets the same result. While it counted copies wrongly, it kept the processing elements instead, and got 773 ps with an area of 70,757. A tile passes some control signals straight through. Before the mapper knew that these get later with their load, one small inverter drove 177 gates through a tile, and the array took 1458 ps.

Keeping modules hardly pays off for `ibex_core`. At 1300 ps it costs 3 to 12% more area. As fast as possible, seven kept modules make it 33% slower. At 1000 ps, `--keep-from 500` finds every module on a slow path and inlines all of them, so the time spent on them is lost. That's the right choice. We tried `Kit.refine` on the modules before deciding, and inlined only those that were still in the way. It kept three more modules at 1150 and 1200 ps, for 8 to 9% more area and no less time. At 1000 ps it still inlined all of them.

Sizing again after a near miss matters most when nearly all logic is in one module. With `--period 1300 --keep-from 1`, `refine` used to reject a much smaller top module because the design then took 1302.9 ps. The area was 1531, and it's 1237 now. At 1150 and 1200 ps with `--keep-from 500`, the area is up to 1.7% larger than before these changes.

`Kit.refine` changes one module at a time, so where it ends depends on the order. Still, most of what looked like bad luck with the order had other causes. With `--keep-levels 1`, it took the design from 1162 to 1124 ps to share the time of paths that come back, and to about 1083 ps to go on for more than three rounds. The area fell by 5%. Also, a module that was sized again after a near miss used to get limits that belonged to other nets.

Keeping modules is meant for designs with many copies. `gemm_layer` from LogikBench has 400 processing elements and 1.4 million cells. The mapper keeps `processing_element` and an adder that's used as often.

Since the copies are counted correctly, `--keep-from 300` gives another netlist for 4 of the 20 LogikBench designs that keep modules and finish in 400 seconds. Another 16 designs didn't finish. The second pair of columns is with a period 10% longer than the delay before:

| Design | Delay | Area | Delay, with a period | Area, with a period |
|---|---|---|---|---|
| `blocks-openpiton` | +11.8% | -6.7% | +2.5% | -2.8% |
| `koios-softmax` | +1.4% | -10.7% | +0.5% | -8.8% |
| `koios-robot_rl` | +6.1% | -5.2% | 0.0% | -1.7% |
| `gemm_layer` | -0.4% | +3.3% | -2.6% | -7.0% |

So these get smaller, but not faster. In `koios-robot_rl`, the delay is that of the best recipe for one large module, and most of the others are over 10% slower. In `blocks-openpiton`, a module on the slow path is too large to be copied. Flat, it gets 461 ps, and 605 this way.

With the single recipe `&syn4; &dch; &nf`, we also mapped it flat:

| `gemm_layer`, one recipe | Delay, ps | Area | Time, s | Memory, GB |
|---|---|---|---|---|
| Flat | 687.9 | 126,754 | 658 | 9.5 |
| `--keep-from 300` | 812.0 | 135,895 | 24 | 3.0 |

So with the same recipe, boundaries cost 18% in delay and 7% in area, for a run that's 27 times faster. All recipes together take less time on the kept modules than one does on the flat design, and give a much faster result. The flat design hasn't been mapped with all of them.

Chains of the same small module without registers, with one 16-bit adder and a mux in each use, show what sizing for the critical use does. All modules are kept. The periods are multiples of the delay that a separate module for each use gets:

| Uses | Period | Before, delay and area | Now, delay and area |
|---|---|---|---|
| 2 | none | 456.4, 57.6 | 436.5, 60.4 |
| 2 | 466 (1.05) | 468.6, 57.6 | 464.4, 59.9 |
| 2 | 533 (1.2) | 515.4, 52.5 | 525.3, 50.1 |
| 2 | 622 (1.4) | 497.0, 53.3 | 621.0, 47.8 |
| 4 | none | 838.1, 104.5 | 828.6, 116.2 |
| 4 | 853 (1.05) | 850.1, 104.4 | 849.6, 109.6 |
| 4 | 975 (1.2) | 930.9, 94.1 | the same |
| 4 | 1137 (1.4) | 1017.6, 87.6 | 1126.8, 85.1 |
| 8 | none | 1611.6, 198.2 | 1540.9, 215.1 |
| 8 | 1677 (1.05) | 1644.9, 198.1 | the same |
| 8 | 1916 (1.2) | 1644.9, 198.1 | 1904.9, 167.7 |
| 8 | 2236 (1.4) | 2114.1, 167.0 | 2089.7, 158.0 |

On LogikBench with `--keep-levels 9`, 18 designs keep modules and finish in 120 seconds. This changes the netlists of four of them. The second pair of columns is with a period 20% longer than the delay before:

| Design | Delay | Area | Delay, with a period | Area, with a period |
|---|---|---|---|---|
| `blocks-umidev` | -14.8% | -1.2% | -2.2% | -0.2% |
| `blocks-openpiton` | +3.3% | -0.8% | -0.1% | -0.1% |
| `blocks-reedsolomon` | -1.0% | -4.7% | +0.8% | -6.2% |
| `large-tpu` | the same | the same | -0.1% | -4.8% |

All of them meet their period. The Gemmini array with its tiles kept, and `ibex_core` with `--keep-levels 1`, give the same netlists as before.

Two other ways were tried. Moving the times of each use until they line up doesn't work, because the bits of a bus arrive in a different order at each use. Spreading the time evenly in all cases made the Gemmini array 12% larger at full speed, for 1% less delay.

## Timing and sizing

`Timer` computes arrival times, slews and slacks for rising and falling edges, using worst-case tables from `Cell.paths`. Inputs are driven by the library's smallest buffer, and each output drives four of them.

`Netlist.optimize` works in this order:

1. Choose first sizes and add buffer trees, aiming to keep the delay from each load within one fanout-of-4 delay. Outputs of macros and kept modules get twice that, because their drivers can't be made stronger from here. Pins of macros and kept modules can go behind buffers too. For the order, a pin with a long setup time counts as one with a lot of logic behind it.
2. Resize cells near the worst path until it stops helping.
3. Put the relaxed sinks of critical nets behind a buffer, and resize again.
4. Where there's time to spare, change to cells that are smaller or leak less.

After that, each constant pin and port bit gets a tie cell of its own, because routers don't take constants. If the library has no tie cell, the constant is written as `1'b0` or `1'b1`.

### Leakage

Libraries often have the same cells in several threshold voltages, with the same area. Cells of the same function form one family, whatever their size or threshold voltage, so sizing can mix them. If only area counted, nothing would favour the cells that leak less.

The price of a netlist is area × leakage^weight, where `--leakage-weight` sets the weight. Sizing and the choice between candidates both use it. No exchange rate between area and power has to be set for each process.

The default weight is 0.25. We compared it with a weight of 0 on eight small designs before placement (2026-12-29). The numbers are geometric means:

| Library | Period | Area | Leakage |
|---|---|---|---|
| GT2N, all ten flavours | as fast as possible | +1.9% | -38% |
| GT2N, all ten flavours | 300 ps | +2.6% | about 300 times less |
| ASAP7, one threshold voltage | as fast as possible | +0.5% | -3% |
| ASAP7, one threshold voltage | 600 ps | +0.4% | -11% |

The mean delay changed by at most 0.3% when going as fast as possible. With a period, delay goes up to use the time there is. Weights of 0.5 and 1 cost more area and saved little or no more leakage. Dynamic power isn't considered.

## Command

```sh
synth levels FILE LIBERTY...
synth map [--abc PROGRAM] [--period PS] [--dont-use NAMES] [--work DIR] [--cache DIR] [--effort quick|full] [--clock-gates safe|trust] [--recipe TEXT] [--leakage-weight N] [--rams FILES] [--keep FILE] [--keep-levels N] [--keep-from N] [--write-keep FILE] FILE OUTPUT LIBERTY...
```

`--dont-use` takes a list with `*` wildcards. `--work` keeps the files exchanged with ABC.

## Tests

`src/gate/gate_tests.blood` checks adders and sums of products against integer arithmetic, nested selects against choosing one at a time, graph files, clock gates, origin recovery on a small example, and that modules time the same linked as described to a parent. The scripts in `tests/gate/` need Liberty files, the importer, ABC and Yosys:

- `check_netlists.py` simulates each netlist next to its RTL, and proves that it does what the IR does. Its cell models come from Yosys's own reading of the library. A proof that takes over 40 seconds counts as simulated only.
  Yosys turns both sides into graphs of ANDs that are cut at the registers, and ABC compares them once (`graphs.py`). If registers with the same name hold the same value, then all outputs have to be the same, and what those registers load, and their clocks. The pairs are only guesses, and a wrong one can only make the proof fail. Registers without a partner can have any value. This replaced an induction in Yosys, which took 63 seconds for a module of NVDLA that now takes 5, and didn't finish for its top. If everything at once takes too long, each word is proved by itself, and then each bit.
  ABC can't compare two large sums that add their numbers in a different order. So `sums.py` builds every sum of more than two numbers in the reference like the mapper does, once with plain partial products and once with Booth's. The order depends on when each bit arrives, and `synth levels` prints that, straight from the mapper. A mistake there can only cost time, because any order gives the same sum. Both are exact, so each output can be proved with either, as long as the registers are paired in the same way. `check_sums.py` compares them with Python's integers.
  With one of the `--keep` options in `--map`, it simulates the whole netlist, and proves each kept module by itself with the modules in it as black boxes. A module only has to be right in this design. An output that nothing connects doesn't count, and an input that gets the same constant in every use has that value. The proof of the parent shows that it does.
  Registers that are left out `as used here` take one more proof. The proof of their module assumes the values that the mapper claims. `prove_claims` then checks the claims on the flat design. Every register gets any value there, except for those that are claimed to be constant. A claim that contradicts a power-up value fails. After one clock, those have to be the same again, and the value of an unread one can't change an output, a clock, a reset or what another register loads. That's one combinational check for ABC, and nearly all of it is the same logic on both sides. For `ibex_core` it takes seconds, where an induction in Yosys didn't finish in 250.
  The clock of each pair of registers has to be the same too, with its edge and the clock gates in front of it. For that, Yosys writes each graph a second time, where every register loads its own clock (`clocks.v`). The clock pins of macros and kept modules are compared like their other inputs. `show_gates` pairs each one with its AND in the IR, by what it clocks, and the proof compares their latches. One that can't be paired is an error. The proof takes the mapper's word that the enable keeps still while the clock is low, so only the simulation tests that.
  `--ir` proves designs that come as IR, without a simulation, and `--seconds` gives each proof more time. With `--must-finish`, a proof that runs out of time is an error. CI uses that, with 300 seconds.
  `--break N` tests the proof itself. It inverts one input of a gate, N times for each module, and puts one register on the other edge of its clock or on another clock, N times too. Every clock fault has to be found, while a few inverted inputs may make no difference. The proof has to fail each time. It also adds N wrong claims about registers. Run it after any change to how the proof is set up. While the proof of single modules was written, one such change let 6 of 11 wrong netlists pass, and every correct design still passed too.
  Most ASAP7 flops only have an inverted output. `show_registers` adds a signal with the value of each register under its own name, and that's what the pairs come from.
  It treats macros as the importer's check does. `test_ram.lib` has a made-up RAM that works with any standard cells.
- `check_rams.py` makes up memories and RAM macros, maps one with the other, and simulates the netlist next to the RTL. An X in the netlist where the RTL has a value is an error, so it shows when a design relies on something that the macro leaves undefined.
- `check_origins.py` takes the right answers from the graph that `synth map` gives to ABC, so it tests recovery but not the lowering before it. It measures how many gates name the right line, and fails if a gate names none, if fewer than 98% of the gates with a known function are right, or if fewer than 95% of the new ones are near.
- `compare_yosys.py` compares delay and area with Yosys and ABC, timed by OpenSTA. It also fails if our timer and OpenSTA differ by 1% or more. Both tools break ties by the order of things in their input, and that alone moved Yosys's delay on `sums` between 711 and 915 ps. So each tool runs five times with its input shuffled, and the median counts.
- `route.py` places and routes the netlists that `compare_yosys.py` kept, using OpenROAD-flow-scripts in Docker, and compares the results over several random seeds. With `--equal-speed`, it uses the netlists of ours that only aimed for the speed of Yosys. With `--flow DIR` it runs the flow without Docker, and [`route.nix`](../../tests/gate/route.nix) has the tools for that. On a Mac, that avoids emulating an Intel CPU. The flow's last step then ends with an error about a picture, after it has written all numbers.
  `--global-only` leaves out detailed routing and times the wires of the global router. Use it for everyday comparisons, and full routing for milestones. On 2027-01-01, five Ibex modules were routed both ways, twice for each tool. The ratio of our delay to that of Yosys moved by at most 0.013, and the order of the tools was the same for each module. The delays themselves are 1 to 4% longer with global routing. It took half the time, and at most 0.5 GB instead of 2.1 for one run. That hasn't been checked on a large design yet.
  All clock ports are one clock, unless `--clocks FILE` is given. The file first has a line for each clock port. Paths between two of them are only timed if a `sync` line names both:

  ```
  clock clk_a
  clock clk_b
  clock clk_slow
  sync clk_a clk_b
  ```

  Clocks that have a `sync` line in common with a third one count as related too. A clock port without a line is an error, and so is a name that isn't a clock port. Without the file, the flow repairs hold times between asynchronous clocks too. In the small NVDLA, that put about 13,000 buffers around one FIFO, and they didn't fit.
  `--platform` chooses between ASAP7 and GT2N, and `PLATFORMS` in the script has what differs. For GT2N, the libraries given to `compare_yosys.py` have to be the `w13_svt` flavour. That platform has no extraction rules, so its delays use the wires of the global router.
- `pick_variants.py` routes functions that are written in several ways, and checks whether our timing before placement picks the one that's fastest after routing.

Results on 2026-12-28:

- **Equivalence.** Ten small designs passed on ASAP7, SKY130, Nangate45 and gf180. `mock-alu` and 20 Ibex modules passed on ASAP7. All were simulated. Nine designs have no finished proof: `mac`, `sums`, `widths`, `mock-alu`, `ibex_core`, `ibex_ex_block`, `ibex_multdiv_fast`, `ibex_cs_registers` and `ibex_pmp`. On 2026-12-30 it was the same nine on ASAP7. Most contain multipliers. Five of them were also tried for 15 minutes on ASAP7: `mac`, `sums`, `widths`, `mock-alu` and `ibex_cs_registers`.
- **Kept modules.** On 2026-12-30, seven designs whose netlists keep modules were simulated and proved on ASAP7: `boundaries`, `hierarchy`, `macros`, `kept_clocks`, `ibex_id_stage`, `ibex_if_stage` and `ibex_prefetch_buffer`. The proof found all 140 wrong versions of them. `gemm_layer` with `--keep-from 300` is proved against its IR in 271 seconds, but the netlist isn't simulated. `ibex_core` with `--period 1300 --keep-levels 1` keeps six modules. They and the top are proved, except for `ibex_ex_block`, which has the multiplier and ran out of 550 seconds. `mock-alu` with three modules was only simulated.
- **RAM macros.** On 2026-12-30, 1,000 made-up pairs passed, 600 on SKY130 and 400 on Nangate45, with some memories that only write if the word is for their bank. A planted bug in how conditions are compared made 44 of 200 pairs fail.
  Four small designs with `fakeram7_256x32` were mapped flat on ASAP7. In `tags`, two ways of a cache with banked write enables, the mapper used to miss all four RAMs. The area is 1,488 with them, and was 15,422 with flops. Telling ABC when the RAM outputs arrive made the designs 0.2 to 4.3% faster at the same area, for about twice the CPU time. With a period, it saved up to 1.2% of area.
  On 2026-12-29, 1,200 made-up pairs of a memory and a macro passed on SKY130 and Nangate45. In over a third of them the macro was used. We planted 15 bugs, and 200 pairs showed each of them. Memories on gated clocks only have a unit test. These netlists are simulated, not proved.
- **Origins.** On 12 modules on ASAP7 and 8 on SKY130, at least 98.5% of gates with a known function named the right line in every module. At least 97.9% of new gates named nearby logic.
- **After routing.** OpenROAD keeps the `src` attribute of each cell as a property. In a routed `ibex_fetch_fifo` on ASAP7, all 796 cells that kept their name also kept their exact lines. The flow had replaced the other 71, all buffers or tie cells. Cells that the flow adds have no lines.
- **Speed and area on GT2N.** On 2026-12-29, five small designs were routed five times each for us and for Yosys, all without design rule errors. Taking medians, our delay was 0.81 to 0.91 times that of Yosys, and our area 0.71 to 1.01 times. The delay ranges overlap slightly on `sums`, and the areas on `operators` and `absdiff`. Before routing, our lead in delay was larger on all but `rotl`. The delays use estimated wires, so they're less certain than on ASAP7. The designs are `sums`, `operators`, and `rotl`, `popcount` and `absdiff` from LogikBench.
- **Timing.** Our timer and OpenSTA agreed within 1% on every netlist compared.

## Decisions behind this

- [Decision 0001 — Separate synthesizer with its own two-level IR](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md)
- [Decision 0002 — Do our own buffering and sizing, and recover origins by simulation](decisions/0002-do-our-own-buffering-and-sizing-and-recover-origins-by-simulation.md)
- [Decision 0005 — Describe a RAM macro with ordinary RTL](decisions/0005-describe-a-ram-macro-with-ordinary-rtl.md)
- [Decision 0006 — Keep modules in the IR and inline them in the mapper](decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)
