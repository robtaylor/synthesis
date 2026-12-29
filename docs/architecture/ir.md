# IR

*Reference: the current design as it stands in the code. The why lives in the decision records linked from each section; the not-yet-built work is under [Implementation status](#implementation-status). Present tense means "true today". If a claim here is stale, the code moved and this doc didn't.*

The IR is the data model every synthesis pass will read and write. Rationale: [Decision 0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md).

## Implementation status

**Implemented:** the word level in the [specification](../spec/ir-text-format.md). The code is in `src/ir/`:

| File | Role |
|---|---|
| `model.blood` | Data types |
| `names.blood` | How each operation is written, and how many operands it takes |
| `lex.blood`, `read.blood` | Text to graph |
| `order.blood` | Evaluation order and loop detection |
| `check.blood` | Type inference and validity rules, including graphs a pass has edited |
| `timing.blood` | Clock domains, crossings and reset release |
| `inline.blood` | Which modules use which, and inlining them |
| `write.blood` | Graph to canonical text |

**Deferred:** the rewrite log and the gate level. The sections below are the wider proposal, so parts of them go beyond the code. Work is tracked in the [plan for larger designs](../plans/larger-designs.md).

### Proposed word level

The word level will be a dataflow graph between explicit registers and memories. It won't contain processes or simulation events. Hierarchy is kept, and a module is the unit of caching and parallel work.

| Element | What it will keep |
|---|---|
| Value | Width, signedness, enum or struct type |
| Arithmetic | Exact result width, with truncation as a separate node |
| Sum of products | Any number of terms in one node, and a carry-save value type |
| Select | Indexed, priority and one-hot as separate kinds |
| Register | Clock, enable, reset, initial value, and whether it may move |
| Clock and reset | Their own types, with domains, crossings and release clocks |
| Memory | Ports, masks and read/write collision rules |
| Don't-care | Its own node with a scope, separate from an unknown value |

### Proposed facts

A fact is a statement such as a value range or "these signals are one-hot". Each fact will record where it came from: proven, asserted by the designer, or implied by the language. Passes can use proven facts freely. Designer claims about data, such as `unique case`, are ignored unless enabled. Any result that relies on an asserted fact will say so in its report and in its equivalence check.

Facts will be recovered during import, while the RTL structure is still visible. The order is: enable and reset, memories, signedness and false truncation, select kind, enums and state machines, value ranges, then mutual exclusion.

### Proposed gate level

The gate level will be a flat array-based network for one bounded region at a time. A node can hold several equivalent structures, so the mapper chooses between them with real timing. Each region links back to the word-level nodes it implements.

### Proposed provenance

Every object will carry one primary source range and a set of contributors. The rewrite engine merges these sets, so a pass can't forget to. A mapped cell takes the union of the logic it covers. Reports split area between contributing lines by weight.

Two parts of the path are at different stages. Below the AIG, the maintainer's ABC work already carries origin sets through standard-cell mapping, with the limits measured in the [origin precision spike](decisions/spikes/abc-origin-precision.md). Above it, the survey found no published method for keeping sources intact through carry-save merging. The first prototype tests that part early.

### Proposed rewrite log

Each rewrite will log its rule, location and side conditions. When a valuable rewrite fails, the log records the missing fact. That gives engineers advice such as "this truncation stops three adders merging". The same log can guide equivalence proofs.

### Proposed process boundary

The IR won't hold cell names or PDK data. Passes ask a separate technology model for costs, and each answer carries an uncertainty. If two options are closer than the uncertainty, the pass keeps both. The interface is in the [process-awareness notes](../research/process-aware.md), section 4.

## Decisions behind this

- [Decision 0001 — Separate synthesizer with its own two-level IR](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md)
- [Decision 0006 — Keep modules in the IR and inline them in the mapper](decisions/0006-keep-modules-in-the-ir-and-inline-them-in-the-mapper.md)
