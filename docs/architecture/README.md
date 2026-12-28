# Architecture

The current design of the synthesizer, by area. Each area is a **reference** doc: what the code does today, present tense, no rationale and no dead history. The *why* behind each choice lives in the [decision records](decisions/README.md), linked from the section it explains. The *not-yet-built* work lives in each doc's Implementation status section and in [plans](../plans/).

If you're an agent or a new reader, start here: this page maps every area to its current-state doc and the decisions behind it.

| Area | Reference | Decisions behind it |
|---|---|---|
| IR (word level built, gate level proposed) | [ir](ir.md) | [0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) |
| SystemVerilog importer | [importer](importer.md) | [0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) |
| Technology model | [technology-model](technology-model.md) | [0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md) |
| Mapping | [mapping](mapping.md) | [0001](decisions/0001-separate-synthesizer-with-its-own-two-level-ir.md), [0002](decisions/0002-do-our-own-buffering-and-sizing-and-recover-origins-by-simulation.md) |
