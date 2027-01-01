# IR specification, version 0

**Status:** Approved on 2026-12-28. [Memories](#memories) and [instances](#instances) were added on 2026-12-29, and instances of modules in the same file later that day. The reader, writer and checker are in `src/ir/`.

This spec defines the word-level IR and its text format for the [first prototype](../plans/archive/first-prototype.md). It doesn't depend on an implementation language. The gate level isn't covered here, because the prototype hands logic to ABC as XAIGER.

## Example

A signed multiply-accumulate with an enable and an asynchronous reset:

```systemverilog
module mac(input logic clk, rst_n, en,
           input logic signed [7:0] a, b,
           output logic signed [19:0] acc);
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n)  acc <= '0;
    else if (en) acc <= acc + a * b;
endmodule
```

```
ir 0
file 0 "mac.sv"
src 0 = 0:1.24-1.26
src 1 = 0:1.29-1.33
src 2 = 0:1.36-1.37
src 3 = 0:2.37-2.37
src 4 = 0:2.40-2.40
src 5 = 0:3.39-3.41
src 6 = 0:6.18-6.35
src 7 = 0:6.25-6.35

module "mac" {
  %0 = input "clk" clock !0
  %1 = input "rst_n" reset low !1
  %2 = input "en" u1 !2
  %3 = input "a" s8 !3
  %4 = input "b" s8 !4
  %5 = reg "acc" s20 clock posedge %0 next %7 enable %2 reset async %1 to 0 init any !5 (6)
  %6 = sum s21 [+ %5, + %3 * %4] !7
  %7 = wrap s20 %6 !6
  fact #0 = release %1 %0 from designer !1
  output "acc" %5 !5
}
```

The whole expression is one `sum`, so nothing has to rediscover the multiply-add. The cut from 21 bits to 20 is its own `wrap` node, so a report can say exactly where precision was dropped. The enable and reset stay on the register. The `release` fact is a designer constraint, not something the RTL says.

## Values and types

| Type | Meaning |
|---|---|
| `uN` | Integer from 0 to 2^N - 1 |
| `sN` | Two's complement integer from -2^(N-1) to 2^(N-1) - 1 |
| `clock` | A clock. See [Clocks](#clocks) |
| `reset low`, `reset high` | A reset signal and the level that asserts it. See [Resets](#resets) |

N runs from 1 to 65536. Every value has exactly one definition. Apart from registers, memories and instances, a definition can't depend on itself, so a combinational loop is an error.

## Arithmetic is exact

Arithmetic works on integers, not on bit patterns. Operands can mix widths and signedness, and nothing is extended first. The result type must be able to hold every possible result, or the checker rejects the node. The checker works out the possible results from the operand types, using the exact value of any `const`. It doesn't use facts, or notice that an operand appears twice. SystemVerilog's context-width rules are resolved by the importer, and appear as explicit `wrap` nodes.

| Operation | Meaning |
|---|---|
| `sum T [± t, ...]` | Adds and subtracts any number of terms. A term is a factor or a product of two factors. A factor is a value or an integer |
| `wrap T x` | Keeps the low bits of `x` and reads them as type `T`. The only operation that can lose bits |
| `eq`, `ne`, `lt`, `le` | Compare as integers and return `u1` |
| `shl T x, n`, `shr T x, n` | Multiply by 2^n, or divide by 2^n and round down. `n` is unsigned |

## Bits and selects

| Operation | Meaning |
|---|---|
| `and`, `or`, `xor`, `not` | Bitwise, on `uN` operands of equal width. All but `not` take two or more |
| `concat`, `slice T x, low` | Join bits, most significant first, or take a range |
| `const T n` | A constant |
| `mux c, x, y` | `x` if `c` is 1, otherwise `y`. All choices of a select have the same type |
| `index i [x0, x1, ...] else y` | Pick by position |
| `priority [c0: x0, c1: x1, ...] else y` | The first true condition wins |
| `onehot [c0: x0, ...] by #F` | Exactly one condition is true, as stated by fact `#F` |

`onehot` can't exist without a `onehot` fact about the same conditions. That stops a pass from assuming exclusivity that nobody promised.

## Don't-care

`any T` is a value that the synthesizer may choose. It has one value per cycle, and every use of the node sees the same one. A pass may replace it with any value of its type.

This is stricter than treating each use as independent, so it gives up some optimization. In return, `x ^ x` is always 0 and ordinary rewrites stay correct.

There's no X value. The importer turns an X in the source into `any`, and `init any` on a register means its power-up value is unknown.

## Clocks

A clock isn't data. Arithmetic, bitwise and select operations reject it, so no ordinary rewrite can touch a clock path.

| Operation | Result | Meaning |
|---|---|---|
| `gate c, en` | `clock` | `c` passes while `en` is 1, without glitches. Otherwise the result is low. `en` is sampled while `c` is low |
| `clkmux sel, c0, c1` | `clock` | Chooses between two clocks |
| `as_clock x` | `clock` | Uses a data bit as a clock, such as the output of a divider register |
| `clock_level c` | `u1` | Reads a clock as data. Always reported to the user |

A register enable stays an enable until a pass decides that gating pays off on the target process. That pass then creates the `gate`.

### Clock domains

Each clock input and each `as_clock` starts a new domain. A `gate` stays in the domain of its source clock. A `clkmux` starts a new domain that records both sources. Tools compute domains from the graph, so the file doesn't store them.

Relations between domains are facts:

```
fact #2 = clocks async [%0, %8] from designer !3
fact #3 = clocks sync [%0, %9] from designer !4
```

`async` and `sync` match the usual timing-constraint meanings, and `exclusive` means the clocks never run together. Without a fact, the relation is unknown and passes treat it as async. Clock periods aren't in the IR. They come from the SDC file, matched by name.

### Crossings

A register or `gate` that captures data launched in another domain is a crossing, unless a fact says the two clocks are synchronous. The checker lists every crossing, but it can't tell which domain an input port belongs to, so it doesn't report those. Passes can't move registers or merge logic across one, and can't restructure the logic that feeds one, because a new glitch could be captured.

A register marked `sync` belongs to a synchronizer. Passes can't move, merge, duplicate or remove it, or place logic between it and the next `sync` register.

## Resets

A reset carries its active level in its type, so polarity is stated once and can't be mixed up at each register.

| Operation | Result | Meaning |
|---|---|---|
| `as_reset low x`, `as_reset high x` | `reset` | Uses a data bit as a reset, such as the output of a reset synchronizer |
| `reset_level r` | `u1` | Reads the raw signal level as data |
| `reset_any [r0, r1, ...]` | `reset high` | Asserted when any input reset is asserted |

Whether a reset is synchronous belongs to each register, because one signal can be used both ways.

Logic that drives an asynchronous reset is protected like logic that feeds a crossing: passes can't restructure it. An asynchronous reset that is released in the wrong clock domain can leave registers in different states. A fact records which clock a reset is released on:

```
fact #4 = release %1 %0 from designer !2
```

The checker lists asynchronous resets that have no `release` fact for the clock of a register they reset. Two cases need no fact. A reset taken straight from a register is released on that register's clock, and a `reset_any` is released on a clock if all its inputs are.

## Registers

```
%5 = reg "q" u8 clock posedge %0 next %7 enable %2 reset async %1 to 0 init any !7
```

| Field | Required | Meaning |
|---|---|---|
| `clock posedge` or `clock negedge` | Yes | The active edge and the clock |
| `next` | Yes | The value to load |
| `enable` | No | A `u1`. The register holds its value while this is 0 |
| `reset async` or `reset sync`, then `to` | No | The reset and the constant it loads |
| `init` | Yes | The power-up value, or `any` if it's unknown |
| `sync` | No | Marks a synchronizer stage |

An asserted reset wins over the enable, for both kinds of reset. The importer turns RTL where the enable wins over a synchronous reset into explicit logic. A register with two asynchronous controls, such as set and clear, is an error in version 0.

Registers, [memories](#memories) and [instances](#instances) share one set of names, which are unique within a module. So are port names.

## Memories

```
%6 = mem "m" u16 words 0 to 255 write posedge %0 at %3 data %4 enable %5 init any !2
%7 = read %6, %2 !3
```

A `mem` holds an array of `uN` words and lists everything that writes it. A `read` takes a `mem` and an unsigned address. No other operation takes a `mem`.

| Field | Required | Meaning |
|---|---|---|
| `words A to B` | Yes | The addresses of the first and last word, as the RTL numbers them. At most 16,777,216 words |
| `write posedge` or `write negedge` | No, and repeatable | The active edge and the clock of one write |
| `at`, `data`, `enable` | For each write | The unsigned address, the new word and the enable |
| `init` | Yes | A list with a value for every word, or `any` if they're unknown |

An `enable` with one bit covers the whole word. With more bits, each one covers an equal part of the word, lowest part first, so `u2` for a `u16` word enables each byte. If two writes change the same bit at the same clock edge, the later one in the list wins.

A `read` isn't clocked. It gives the content as it is before the next clock edge, like the output of a register. That leaves the usual styles of RAM as ordinary logic around it:

- **Read first:** a register loads the `read`.
- **Write first:** a register loads a `mux` of the `read` and the data being written.
- **No change:** the register that loads the `read` has an enable.

Reading an address that the memory doesn't have gives `any`, and writing one does nothing. A memory without writes is a ROM.

Two writes on unrelated clocks can hit the same word at almost the same time. The result is then `any`.

For [clock domains](#clock-domains), a memory launches data on the clock of each write and captures the operands of each write on its clock. It follows that reading on another clock is a crossing.

## Instances

```
%6 = inst "bank.ram" of "ram_256x32" ["addr": %3, "we": %4, "clk": %0] !2
%7 = pin u32 %6 "q" !2
```

An `inst` is one use of a module, or of something that this file doesn't describe, such as a RAM macro. It names the module or library cell, and gives a value to each input by port name. An input takes data, a clock or a reset, whichever the value is. A `pin` is one output of an instance. It takes an `inst`, and no other operation does. Each output has at most one `pin`, and one that nothing reads needs none.

If the file has a module with that name, the instance does what the module does. It has to connect every input, and names and types must match the module's ports. A `pin` always has a data type, so a module can't pass a clock or reset out to another one yet. A module can't contain itself.

The rest of this section is about instances of anything else, which are black boxes. Nothing here says what one does, so no pass can remove one, merge two or move logic through it. The checker can't compare its ports with anything. The mapper does that against the library.

The outputs are treated as if they only change at a clock edge. A combinational path through an instance is therefore not seen as part of a loop. For [clock domains](#clock-domains), an instance launches and captures data on each clock that goes into it, because nothing says which clock belongs to which port. With several clocks, some reported crossings may not exist.

## Facts

| Fact | Meaning |
|---|---|
| `exclusive [%a, ...]` | At most one is true |
| `onehot [%a, ...]` | Exactly one is true |
| `range %a low high` | `%a` stays within these limits, which are included |
| `clocks relation [%a, ...]` | How clocks relate. See [Clock domains](#clock-domains) |
| `release %r %c` | Reset `%r` is released on clock `%c`. See [Resets](#resets) |

```
fact #0 = exclusive [%4, %5, %6] from language !9
fact #1 = range %8 0 9 from proof !12
```

The origin is one of three. `proof` means a tool proved it. `language` means the source language guarantees it. `designer` means someone asserted it, as `unique case` does.

Passes ignore a `designer` fact about data, such as `exclusive` or `range`, unless the user enables it. The tool can still report what enabling it would save. A result that relies on one has to say so. Clock and reset facts always apply, because they come from the design's constraints.

## Source locations

A source range is `file:line.column-line.column`. Lines and columns start at 1, and the end is included. Each definition ends with `!N`, its primary source range. Contributors follow in parentheses. A pass that merges nodes must keep the union of their sources. The checker rejects a node without a primary source.

Nodes that a pass invents, such as a compressor in an adder tree, take the sources of the nodes they replace.

## Canonical form

A writer numbers values in file order: input ports in declaration order, then registers, memories and instances, then everything else by levels of logic. Those three are ordered together by primary source range, then name. Within each level and within facts, the order is primary source range, then text. A value's text for this purpose shows every fact as `#0`, because facts are numbered last. Facts and then outputs follow the values. Modules are sorted by name, and outputs keep their declaration order. Only a register, a memory or an instance may refer to a later value.

File and source tables are sorted, without repeats or unused entries. Reading a canonical file and writing it again gives identical bytes. A reader accepts any order within a module, any numbering and any spacing.

Unknown operations, fields and versions are errors.

## Not in version 0

Enums, structs, latches, tristates and carry-save values. Clock gates built from a latch and an AND gate are rejected too, until latches are supported. The importer must reject RTL that needs them, with a source line.

## Settled in review

On 2026-12-28 the maintainer agreed to:

- exact arithmetic with explicit `wrap`
- one consistent value per `any` node
- ignoring `unique case` and similar claims unless they're enabled
- clocks and resets as their own types from the first version
