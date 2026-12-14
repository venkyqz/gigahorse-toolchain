# Why the destination and the surviving slot must be related

## A separating pair

**Which input definition reaches position i on the successor t of a particular jump?** The two [example programs](model/families.py) produced by `permuted_payloads` agree on the complete list of taken (jump, destination, producer) triples. They have the same stack height and all the same pairwise projections of destination, output position and surviving definition at the shared jump. Nevertheless their answers disagree on all six ordinary uses in the two successor blocks.

Both programs push three values A, B and C, with C at the top, and read a calldata word. Its zero test selects one of two permutations of those three values. The arms push distinct literal destinations and merge at the same JUMP at offset 0x17. Each successor reads the top three positions in order with ISZERO followed by POP. The programs differ only in which arm performs SWAP1 and which performs SWAP2. The destination is consumed by JUMP and does not appear in the table.

| Destination | Program P, slots 0, 1, 2 | Program Q, slots 0, 1, 2 |
|---|---|---|
| 0x18 | B, C, A | A, B, C |
| 0x20 | A, B, C | B, C, A |

The top position ranges over A and B, the second ranges over B and C, and the third ranges over A and C. Each destination receives all three definitions and all three positions. Taking the natural join of the three binary projections produces twelve triples. Each program admits six, and their two sets are disjoint. Exhaustive zero and nonzero executions in Geth confirm the six definitions in each program.

This separates the expressive power of these **projections at the join**. An analysis that propagates additional context, keeps a disjunction of incoming substitutions or reexamines the input paths can distinguish P and Q. In particular, SHRNKR retains enough information on this small example and produces no false observed DU there. Claims about the frequency of actual host errors require independent measurements.

## A condition for discarding a column

**The distinction can be retained only where the choice of successor affects a slot.** For each source p, let R(t,i,d) hold when destination t can receive definition d at output slot i after the jump. Use all complete states before taking projections. Let D(t,d), I(i,d) and A(t,i) be its three binary projections. A scheme using just these projections is exact at this boundary if and only if

~~~
R(t,i,d) = D(t,d) ∧ I(i,d) ∧ A(t,i).
~~~

Every real row belongs to the right side. Exactness thus reduces to checking for rows formed by the join that have no common witness. The separating pair shows why this test can fail even with two targets and one entry height.

The implementation supplies negative evidence only for known successors. For a producer carried on one successor and absent everywhere on t, one edge-wide exclusion suffices. Otherwise, for every observed pair (i,d) that does not occur on t, emit a position-specific exclusion. The latter entries are emitted only if d occurs elsewhere on t. For candidates from I and a known t, membership after both exclusions is exactly R. The two cases are disjoint. Each missing pair of a producer that still occurs on t requires an exception in this representation with equality tests on whole slots. No claim of global minimum storage among all representations follows.

## What this condition implies for lifting

**A fixed control graph can still permit impossible data combinations.** Hold fixed the graph of the reference semantics with a node for each reachable block and input height. Propagate sets of direct origins independently per slot through the same straight-line substitutions. A branch sends the entire output row along every feasible outgoing edge. An edge that can be taken with one definition can thereby carry an incompatible definition that reaches the same source slot.

For a fixed source and height h, write Rₕ for the delivered tuples and Iₕ for their projection to (i,d). Include a terminal sink for exits that consume the output without advancing to a live block. At that height the exact transfer restriction is to send d at i on edge t only when Rₕ(t,i,d) holds. If each local output has a constant definition or copies a single input position, this restriction recovers the explicit unary definition sets. Every concrete witness is preserved by the restriction. Conversely every forwarded (i,d) has a witness on that edge, and each ordinary operation reads one of those positions or a local definition. The same induction over derivation length applies at loops. This is a diagnostic with a fixed graph and an exact delivery oracle. It does not compute the graph or the oracle for free.

The deployed filter unions over heights. For an edge available at height h it is sufficient to have Rₕ(t,i,d) = Iₕ(i,d) ∧ R(t,i,d) for every candidate. Height erasure can fail this test. Across 141 targeted programs, the projected relation would admit 12,857 additional height-specific combinations in 77 programs. A weaker and more useful statement holds for the height-independent use query.

## Height erasure for direct uses

**Key observation.** At a fixed instruction, the input position used by a particular operand does not depend on the height of the stack below it. A definition witnessed at that input position at *any* reachable height is sufficient to justify a height-independent direct use. This remains true when the instruction belongs to a cyclic region.

**Claim.** Given the exact reachable edge set and the complete indexed delivery exceptions of the same finite semantics, [a client keyed only by block, position and direct definition](model/delivery.py) recovers exactly the union of all incoming definition sets and all direct DU triples across heights. It needs neither the height nor the particular path that witnessed a definition as part of the client state.

Assume an empty initial stack, valid heights on every reachable block, total transfer for each nonterminal entry and a fixed single-input selector or local producer for each output position. Record the implicit stop after a final untaken JUMPI when calculating the set of possible source words. This virtual exit participates only in the source projection. It creates no jump or physical successor. Restrict propagation to reachable edges. These conditions hold for a completed supported run of the finite model.

**Proof.** Maintain the invariant that every incoming fact (b,i,d) has a witness at some reachable entry of b. It holds at the empty entry. A local write at a reachable block has a witness. A copy into output slot j has a witness from the selected input position by induction. The rest of the input stack is irrelevant to this selector. Totality places this output fact on at least one exit, so the fact belongs to the domain on which the exceptions are complete. For a chosen successor t the filter therefore admits it precisely when R(t,j,d) has a witness. The height of this witness may differ from the height that justified the copy. The new fact at t satisfies the invariant. In the opposite direction, induction on path length preserves every actual entry fact because no exception can reject its own witness. The same selector property for operand reads proves equality of direct use triples. Finite least-fixed-point iteration handles loops.

The result does not preserve tuples of several operands, paired entry and exit heights, or arbitrary expressions that combine two unknown values. It assumes exact edges and complete exceptions as inputs. The producer still has to compute these relations. In particular, it gives no end-to-end guarantee about private-call renaming or a transformed instruction whose physical slot correspondence is unknown.

## From a model to a host analysis

[The signed solver](src/choice_stack.cpp) constructs the relation from raw bytecode using the [choice semantics](RELATIONAL.md). It has no model CFG as input. For each incoming row, it first binds the condition and the destination, then projects the surviving words. Taking this projection before binding the target would reintroduce exactly the error in the separating pair. A record reserves twenty low bits for the producer PC. The remaining field is zero for an unrestricted slot or i+1 for a specific output slot. The code-size limit and the height limit make both fit in a signed 32-bit key. The column therefore has no extra Python-level state during fixed-point iteration.

The [indexed host rules](logic/stack_indexed.dl) look up matching raw branch sites, definitions and cloned destinations. The main global recursion consumes the restriction as it propagates a stack variable into the successor. Ordinary intra-function edges apply the same test before PHI generation. The [support rule](RELATIONAL.md#transport-to-the-host) protects the existence of a source at each previously defined position on the fixed functional graph. A role change or misaligned position may still invalidate a particular definition. Raw model exactness, role alignment, final DU quality and timing are separate tests.

The proof solver declines on unknown jumps and resource limits. If Tₚ successors and Kₚ distinguishable producer or position keys occur at p, explicit complement generation may cost O(TₚKₚ) membership checks. It can be expensive for shared dispatchers. The runtime and memory of this projection must be charged to the corresponding variant.

## Reproduction

~~~bash
make -C seahorse check
python3 -BI seahorse/stack.py "$builds/shrnkr-indexed" --policy shrnkr --seahorse indexed
python3 -BI seahorse/run_stack.py "$builds" input.hex --policy shrnkr --indexed --out work/indexed
python3 -BI seahorse/ablate_stack.py "$builds" input.hex --policy shrnkr \
    --packed-frame --supported --indexed --all-tables --out work/delivery.json
~~~

The paired invocation also needs the off, on, fused and supported builds. The code and generated examples are tests of a research hypothesis. Consult [the end-to-end results](ASSESSMENT.md) before choosing an analysis policy.
