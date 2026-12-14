# SeaHorse research assessment

**Can we avoid materializing full stack histories while recovering the definitions that can travel along a control transfer?** Consider a stack machine in which a branch consumes a condition or a label, while later instructions read the remaining stack. Two different successors can receive exactly the same set of definitions, yet receive each definition in a different position. An accurate list of jump targets leaves this question open.

Our central observation is that the information a lifter needs is asymmetric. **The source of a direct read is selected from one input position, while its admissibility can depend on a different position.** A joint relation at a transfer can preserve this dependence. The rest of the analysis can then use much smaller per-position sets for direct reads. The scope is legacy EVM, the finite word semantics in [the formal model](RELATIONAL.md), and the specified projections. Arithmetic, memory aliasing and private-function inference impose additional limits.

## One representation and three linked techniques

1. **Compile the stack substitution.** The [local analysis](STACK.md) keeps an implicit suffix, an explicit selector prefix and a paired height effect. Copies and permutations are bounded by the instruction's access depth. A DUP reads one selector, a SWAP inspects two endpoints, and a suffix moves as a unit. The local interpreter can preserve the original substitutions while avoiding a full table at every statement.
2. **Condition delivery on the successor.** A [signed choice](CHOICES.md) represents dependent word alternatives without an explicit history string. When a jump selects a destination, fix the corresponding choice in every affected column before projecting to the [indexed delivery relation](INDEXED.md). At jump p this retains the triples (target, surviving slot, producer). Keeping only the three binary projections admits an observable counterexample.
3. **Preserve necessary observations in the consumer.** The masked client tests compatibility in main global propagation and functional stack propagation. A recovered private call can shift the apparent slot of a live word. On a fixed IR, the matrix variant restores derivations required by nonempty slots and possibly valid direct reads, before PHI construction. The stronger statement about preserving all observed output definitions through arbitrary IR rewrites remains open.

Bit vectors implement the selectors, the per-target support for a producer, the per-slot exclusions and the change detector. The experiments separate the mathematical representation from the choice of vector instructions. [SIMD measurements](SIMD.md) isolate one instruction-level change.

## What can be proved?

The [equivalence argument](STACK.md#why-answers-should-be-preserved) applies to the compressed stack representation. An exact count on a family with n simultaneously live words separates quadratic and linear *numbers of local stack facts*. Different implementations may spend different amounts of time computing those facts.

The [row-union criterion](CHOICES.md#exactly-when-can-two-rows-share-one-representation) specifies when two products of binary selectors have a representable exact union. Failed comparisons retain both alternatives. Trying one candidate bounds the number of union tests per arrival. It cannot bound the total number of rows on all bytecode.

The [height-erasure argument](INDEXED.md#height-erasure-for-direct-uses) applies to the direct-use client. Given the exact graph and delivery exceptions of the same finite semantics, an analysis without height or history keys in its client state recovers the exact union of direct operand sources. A full solve is still required to produce the graph and exceptions. For 5,536 of 5,538 independently closed candidate programs, the emitter completed within its budget. The height-independent reconstruction agreed with explicit interpretation on all 42,890,037 incoming slot facts and 16,003,800 direct uses in those 5,536 programs. The other two exhausted the row budget. These figures establish agreement between algorithms under the stated semantics. They do not establish ground truth for arbitrary EVM execution.

## What the measurements establish

### End-to-end cost

The [native evidence](evidence/native-stack.json) compares isolated engines built from upstream `96a8bb7a419851396835f0f568bc8070c1dd18b7`. Each invocation exports facts from raw runtime bytes, computes any optional proof, runs the native decompiler and emits TAC and analytics. Timings exclude compilation, offline score projection and content comparison. There is one solver thread, a 45-second native limit, fixed context depth and the same output relation caps. Ratios below are paired geometric means over common successes. The denominator for CPU and native solver peak RSS is the original policy on the same input. RSS excludes a separate Python preprocessing process. The panels overlap and cannot be summed.

| Policy and setting | Sample | Paired success | CPU ratio | Native RSS ratio | Changed control or DU |
|---|---|---:|---:|---:|---|
| Gigahorse depth 1, fused | EtherVal 64 | 58/64 | 0.691 | 0.898 | None |
| Elipmoc depth 8, fused | EtherVal 64 | 63/64 | 0.638 | 0.893 | None |
| SHRNKR depth 20, fused | EtherVal 64 | 64/64 | 0.613 | 0.888 | None |
| SHRNKR depth 20, fused | EtherVal 256 | 256/256 | 0.612 | 0.873 | None |
| SHRNKR depth 20, indexed | EtherVal 256 | 256/256 | 0.622 | 0.882 | DU on 10 |
| SHRNKR depth 20, matrix | EtherVal 256 | 256/256 | 0.638 | 0.893 | DU on 10 |
| SHRNKR depth 20, indexed | Historical 256 | 253/256 | 0.669 | 0.910 | DU on 27, jumps on 2 |

The three policies use the same source tree with the corresponding context mechanisms. Their results are not measurements of three historical releases. On the 64-code comparison, four Gigahorse inputs timed out in both arms and two reached a cap. One Elipmoc input timed out in both arms. On the historical 256, SHRNKR had three timeouts. The indexed variant had two timeouts and one cap. Its native RSS at the 95th percentile rose from 71.1 to 74.1 MiB, even though the geometric mean fell. The sBold diagnostic reached the cap under stock and compressed SHRNKR. It provides no successful pair.

The first 64 and 256 EtherVal inputs are nested prefixes of the 27,439-code RQ1.1 corpus ordered by SHA-256 of the UTF-8 text `pre-local-ablation-v1/` plus the lowercase SHA-256 digest of the runtime bytes. Historical calibration uses the prefix `native-stack-1/`. The equivalent variants agreed on all 101 solver-exported tables in their successful comparisons. The complete driver writes three more files. On the separate 64-program whole-command comparison, including interpreter startup and driver overhead, CPU ratios for fused, indexed and matrix were 0.716, 0.792 and 0.805. Measure the command separately if startup costs matter to a deployment.

**Attribution.** On the 64-code SHRNKR profile the local stack recurrence fell from 33.61 to 4.03 CPU seconds. Materializing its observations rose from 1.18 to 7.09 seconds. The separate watermark recurrence fell from 5.31 to 0.01 seconds. The main global recurrence changed from 1.07 to 1.06 seconds. The evidence attributes most of the saving to a change in intermediate materialization and paired effect computation. Comparing the packed selector kernel by itself with the shared linked representation gives a CPU ratio of 1.009 on that panel. It would be misleading to attribute the whole gain to bit packing, SIMD or context pruning.

### Precision and recall

The [quality evidence](evidence/transfer-precision.json) uses 6,876 distinct historical runtimes. The comparison for the **indexed** variant uses bytecode-to-TAC runs against archived results from the same stock binary digest. It is a quality comparison. Native timing claims above come from separately paired experiments. Stock and indexed completed on 6,837 common programs. Another 11 completed only with the indexed solver. Twelve timed out in both arms, nine timed out under stock and reached the cap under indexed, and seven reached the cap in both. Completion differences can reflect scheduling.

For every observed position, let L contain positive facts from Geth and U be the complete may set from the independent explicit interpreter. Use precision, recall and F1 only where L is nonempty, L is contained in U and L equals U. For the other observed positions, report missing positives and predictions outside U separately. This assumes the soundness of the limited bytecode semantics on a completed input. We classify a changed fact inside U but outside L as undetermined. A DU is a triple of use PC, operand number and direct defining PC. The evaluator follows the host's calls, formal arguments, return variables, copies and PHIs with a bounded return-matching stack. This projection can lose or introduce associations.

| Complete-site query | Stock TP / FP / FN | Indexed TP / FP / FN | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Taken jumps | 115,244 / 2 / 6,943 | 115,244 / 2 / 6,943 | 99.998% → 99.998% | 94.32% → 94.32% | 97.07% → 97.07% |
| All direct DU | 1,178,107 / 6,000 / 184,943 | 1,178,107 / 2,281 / 184,943 | 99.49% → 99.81% | 86.43% → 86.43% | 92.50% → 92.64% |
| DU excluding POP | 1,178,107 / 6,000 / 67,373 | 1,178,107 / 2,281 / 67,373 | 99.49% → 99.81% | 94.59% → 94.59% | 96.98% → 97.13% |

There were 5,528 common native completions with usable upper bounds. The exact-site DU improvement occurs in 49 programs. Removing the largest error family, defined by a coarse opcode skeleton, leaves a reduction from 810 to 346 false DU. Over *all observed sites with an upper bound* the counts of impossible targets fall from 39 to 12 and impossible DU from 9,631 to 4,485. These broader sites do not have complete labels. The two precision measures answer different questions.

Among common completions, there were no gains or losses in observed positives. Of the 6,837 pairs, 738 show a verified query improvement without unclassified changes, 6,094 have identical jump and DU sets, three have unresolved changes and two introduce one impossible DU each. In both regressions the DIV statement reads the same formal argument in both arms. Newly recovered caller structure makes an operand that formerly had no complete projection visible. The projection mixes in a zero returned on an incompatible path. Counting this as a regression is appropriate. It does not imply that the actual DIV operand in the emitted program was edited. The general claim of no precision regressions is unsupported.

### Controlled interventions

The mechanism test selects 141 programs in which the reference model indicates a possible benefit from conditioning an ordinary jump or retaining a slot. The four-arm comparison uses one native binary, with all 141 disabled-arm jump and DU digests equal to those of stock SHRNKR. Exact-site DU false positives were 5,669 with no restriction, 5,642 with only conditional edges, 5,245 with all multivalued jumps, and 2,103 with slot-sensitive delivery. The count of true positives was 73,161 throughout. The strict indexed setting also lost six candidates in the may set whose truth is unknown. A backward derivation closure protecting direct reads retained these candidates, leaving 2,129 exact-site false positives. The new and old approaches should be compared on unselected inputs before attributing the targeted reduction to the whole benchmark.

A second test of the transfer algebra compares one-candidate merging against no merging under exactly the same signed semantics. On 27,439 EtherVal programs they completed on 19,417 and 19,386 respectively, with 19,384 common completions. The negative relations agree on every common completion. The paired mean CPU ratio of the proof solver is 0.991. This is a small effect on a different part of the pipeline.

## Publication boundary

A defensible claim couples an EVM-specific sufficient observation with an algorithm and an end-to-end consumer. The current results support cheaper lifting and more precise direct DU under the tested projection. An across-the-board improvement in control precision, observed recall, compiled output quality or true execution equivalence remains unproved. [The prior-work comparison](RELATED.md) separates semantic novelty from data layout.
