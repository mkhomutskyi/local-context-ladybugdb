# Answer-validation follow-up

A useful reader suggestion sent me back to the answer checks: what if the number
and citations look right, but the sentence is wrong? Thank you to
[Tim Urista](https://timothy-urista.medium.com/a-useful-next-check-for-what-reasoning-changed-is-an-answer-that-contains-the-correct-value-and-5d51892f4f1d)
for raising that question. I kept the existing LadybugDB store and checked the answer
path. The document layout, model identities and original comparison results remain
unchanged.

The most useful new failure was an operation error. In a fictional account,
E4B selected a base of 2,400 cents and a signed adjustment of −1,599 cents, with
the correct source IDs. The question asked to add them. The model chose
subtraction, and the calculator returned 3,999 rather than 801. Reasoning ON
chose addition in both repeats of that controlled case.

The high-level answer path now checks clear two-input, same-unit add/subtract
requests before accepting a calculation. It rejects a conflicting plan and
asks for a bounded repair. This is a narrow intent check, not a general test of
meaning. The raw calculator executes its caller's selected operation and does
not know an outer chat's original question. Keep the operation, inputs, formula
and source IDs visible.

I also fixed a source-read defect. Search could return a complete 5,140-character
chunk while validation reread only its first 4,000 characters. A correct quote
near the end then failed validation. The answer path now completes the selected
source's pages within the same generation, with a 24,000-character bound. This
read happens on CPU and does not load the whole library into the model.

Input checks now cover signed amounts, ranges, sentence punctuation, locally
negated or conditional order inputs and an explicitly different order in the
same chunk. Conservative review states can reject some valid phrasings; source
matching still does not establish every business rule or OCR interpretation.

The final local checks passed:

| Check | Result |
| --- | --- |
| Eight new scenarios, twice per model, across the three Gemmas | 48/48 expected outcomes |
| Twelve historical fixtures per model | 36/36 fixture checks |
| Automated library, manager, grounding and pipeline checks | 73 passed |
| Ten scenarios through real Ladybug and local embeddings | 10/10 |
| Forced two-hop recovery from an incomplete initial retrieval | Target recovered |

The before/after service checks used reasoning OFF. The server performed the
arithmetic. These are small synthetic regression sets,
not model-accuracy rankings. I reused these cases while developing the checks;
they are not an untouched evaluation set. Before the operation guard, E4B returned
two wrong totals in the new set; those failures are retained separately.

An outer model can also drop IDs from a correct MCP tool result. In two local
controls it did so; directly displaying the source-bound result preserved the
IDs in both. The manager uses that direct rendering pattern. Other chat clients
must preserve or validate the result rather than assume a paraphrase is faithful.

One structured 12B reasoning-ON request showed repeatable runtime/cache-state
dependence: four observations with no cached prompt tokens completed, while
eleven cached observations exhausted the same output budget. A cache-displacement
control repeated the pattern three times. The lower-level cause is not proven.
No unsupported cache setting or persistent model-template change was applied.

Use the supported reasoning-OFF setting for the current routine answer path.
Reasoning can help interpretation, so OFF is not an accuracy guarantee. Keep
numeric fields, citation coverage, supported claims and failures to answer as
separate checks. The original article's numeric counts are reproducible; they
should not be relabelled as general answer accuracy.

## Try the checks

With the documented dependencies, native Ladybug extensions and tokenizer cache
prepared, run these from the repository root:

```text
python -m unittest discover -s tests -p test_grounding.py
python -m unittest discover -s tests -p test_answer_pipeline.py
python -m unittest discover -s tests -p test_manager.py
python -m unittest discover -s tests -p test_library.py
```

These 73 checks use fictional fixtures and mocked inference where needed. They
do not call a cloud model or open a personal document library. The separate
48-run model experiment and live retrieval checks above used the existing local
LM Studio installation; running these unit checks does not repeat those measurements.
