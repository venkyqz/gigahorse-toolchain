# Which definitions can travel together with a control transfer?

**Question.** Given unstructured stack bytecode, can a lifter recover the successors of a jump and the definitions that can arrive on each successor before it knows the CFG, functions or SSA names? What distinctions can it safely forget during this computation?

A straight-line EVM block has a minimum stack requirement, a net change in height and a deterministic substitution for its surviving words. These quantities can be exact. At a join, however, a value that chooses the next edge and a value used after that edge may depend on the same input. Taking the union of possible values independently at each position forgets that dependence. A history key helps to the extent that it separates the alternatives and the transfer semantics can exploit the distinguishing information.

## An experiment that separates the two losses

[The generator](model/families.py) reads a word x and branches on it. Arm j leaves a destination tⱼ, a payload dⱼ and a live copy of x. A second branch tests x, possibly through ISZERO. Both successors are real. Only one of the two payloads belongs at each successor. Varying the destination, inverting the test and inserting extra jumps distinguish three phenomena.

* When t₀ equals t₁, the correct set of jump destinations can coexist with a wrong definition of the payload.
* Even explicit enumeration of incoming stacks can allow a spurious path when the semantics admits either answer independently on each test of an unknown word.
* Replacing the live copy with an independent input makes the crossed paths real. Filtering on the earlier branch in this variant would lose recall.

Two zero/nonzero inputs give four exhaustive truth classes for this straight-line family. The 24 programs include 12 independent controls. Ordinary definitions, the jump operand and the actual taken jump are scored separately. A loop adds a further obligation. Two executions of a load at the same PC may have opposite truth values. The PC identifies the static definition for DU. The lifetime of a symbolic bit is one dynamic production and all its surviving copies.

## Finite reference semantics

Each stack position has a pair (candidate label, direct defining PC) and a truth coordinate. A truth coordinate ranges over zero and nonzero. A free bit ranges independently until an operation copies or tests it. New, otherwise opaque results introduce distinct free bits. A block summary compiles an operand use to its direct local producer or to an input position. The unchanged suffix moves by the net stack change. The following three semantics give an ablation.

| Semantics | Information used to decide a branch |
|---|---|
| literal | PUSH truth and the block-local ISZERO chain at the branch. Repeated tests of an opaque input can choose independently |
| shared | The same unknown word has one consistent bit through moves and copies. A local branch can look through ISZERO |
| signed | An ISZERO result has the complement of the input bit across block boundaries. Its direct definition still changes |

A recognized low-bit mask can preserve a control label and produce a new definition and free truth bit. In this abstraction a known label need not force the truth of its masked result. Unmodeled numerical equalities, memory and storage correlations limit precision. A computed destination without a resolved valid label, an unsupported opcode, an invalid height or an exhausted budget prevents a negative certificate. The original host then receives no exclusions. The model targets legacy bytecode with the opcode metadata in [arity.txt](arity.txt).

**Observation.** The solver observes a transfer (jump PC, destination, producer), a use (PC, operand number, producer) or the presence of a surviving producer d on a conditional transfer (p,t). For the latter relation write R(p,t,d). Take the union over all incoming states, heights and surviving stack positions before projecting to R. The exported negative relation is

~~~
E(p,t,d)  iff  t is a reachable successor of p
              and some successor u of p carries d
              and no occurrence of p → t carries d.
~~~

This sparse complement is defined only after closure. It cannot express that a producer is possible in one slot and impossible in another on the same edge. A bytecode-level negative claim and the effect of enforcing it in a different IR are distinct obligations.

## A forward fixed point over choices

**Key observation.** The direct definition and label of any output either are fixed or come from one input word, possibly with a replaced definition. Its truth coordinate either is constant, copies or complements one input bit, or is fresh. Splitting these two columns allows each to depend on a different bit while retaining shared bits wherever required.

The [native implementation](src/choice_stack.cpp) extends the [binary row domain](CHOICES.md) to two columns per stack slot. A column is constant or selects between two constants with one bit. Constant values are full-width identifiers. The high tag on an encoded choice locates an anchor and an interned alternative pair. An entry row is indexed by block and height. New bits have names outside the input coordinate range. Renaming a row by first occurrence after each transfer forgets dead bits and gives a fresh scope to the next visit. The denotation of a row is the set obtained by all valuations of its independent live bits.

**Transfer lemma.** The image of a row for a fixed branch arm and destination is empty or representable by one row. First, substitute the local selectors into the input columns. Append independent bits for new opaque values. Restrict the condition to the chosen arm. Any unary test of a column accepts neither, one or both alternatives. If one remains, bind its bit in every occurrence, including the destination. Restrict the destination in the same way. The two restrictions cannot introduce a relation between distinct free bits. Retain both direct producers when two alternatives select the same destination. Projection, repetition, complementation and canonical renaming preserve the row form. The lemma depends on the restricted selector language. Extending it with numeric relations between multiple inputs would require a new argument.

**Exact union.** The [join test](src/choice_row.hpp) applies the [necessary and sufficient criterion](CHOICES.md#exactly-when-can-two-rows-share-one-representation) to all columns. Inclusion, complementary assignments of one bit and complementary signed equalities of two bits are the accepted cases. A failed union retains both alternatives. The implementation supports three policies, trying zero candidates, scanning the pending batch, or trying only its most recent row. These policies can differ in work and termination under a resource bound. No failed test is evidence that one input can be dropped.

**Fixed-point claim.** With empty entry stack, finite height, complete iteration and the stated semantics, the union of processed rows at each block and height denotes exactly the stacks of explicit interpretation. Inductively, entry, exact union and the transfer lemma never add a stack outside the collecting semantics. Conversely, each arrival is processed, already covered by a processed identical row, or included in a pending row by exact union. At quiescence the result therefore contains the entry and is closed under every feasible transfer. No exact union can suppress a successor. The integer-height bound, finite column alphabet and canonical names bound the number of distinct rows. Recording reads before the branch and recording successor data after restriction yields the stated projections. The claim quantifies over this finite semantics and excludes subsequent lifting decisions.

**Cost.** Let N count processed rows, H bound logical stack height, U count operand reads over these rows and P count attempted unions. One row emits at most two taken destinations and one fall-through. One union costs O(H) with direct anchor indexing and expected constant-time interning. A full batch search can be quadratic in the arrivals to a batch. Trying one pending row gives P ≤ 3N, so expected row processing is O(NH + U) plus local summary construction, set indexing and output costs. The native implementation also pays for ordered result sets and scans the product of participating destinations and definitions when emitting a complement. The number N can be exponential and can rise under a different scheduling policy.

For the [correlated-label family](model/families.py), n independent branches each choose a pair of matching labels. Each first jump determines which second label is possible. The explicit execution visits 8·2ⁿ−7 rows. One-candidate union visits 7n+1 rows with n live bits at peak. At n=10 these are 8,185 and 71. The result concerns this family, within the bytecode and height bounds. It does not imply linear total time or fewer host contexts.

## A backward formulation for the same observations

**Key observation.** A successor constraint can be rewritten on a predecessor's entry slots without knowing the values there. A copied unknown tested as both zero and nonzero gives a contradiction regardless of the history that supplied it.

The [backward implementation](model/relational.py) represents a query by masks Z and N of slots required to be zero and nonzero, plus a mask Mₜ per required destination tag t. A local selector table groups copies by displacement. Its transpose pulls a set of output obligations to input slots with mask intersections, shifts and union. An inversion mask I exchanges the selected polarities in parallel.

~~~
flip = (Z XOR N) AND I
Z'   = Z XOR flip
N'   = N XOR flip
~~~

Reject incompatible literal requirements, conflicting labels and any shared bit required both ways. Discharge a fresh bit only after checking all copies, including the branch. A new visit therefore introduces no equality to an earlier instance at the same PC. The sparse worklist alternates reachability of a guarded location and the possible words at a requested slot. A requested jump operand can discover a new edge, which can enable an older query. No CFG is an input.

One transfer adds tests on at most the condition and the destination. If r bounds the number of distinct entry slots in any requested guard, H bounds stack height and J counts known destination labels, the signed mode has at most

~~~
Σ (i = 0 .. r) binomial(H,i) · (3J + 2)ⁱ
~~~

guards per location. A used slot has three truth states and J+1 label states, excluding the unconstrained pair. This is a bound on keys. The cost of word facts, subscriptions and results is additional. DUP16 and SWAP16 bound single instructions. Repeated operations can expose much deeper words and increase r.

[One local contraction rule](model/forget.py) recognizes a two-arm diamond with a common exit height and input requirement. For each query, substitute into the two arms and check equality of the residual predicate and the requested word selector. Equal arms allow elimination of the complementary branch test before generating predecessor queries. Preserve the observations inside each arm and all independent side entries. A control query can pass this test while a data query at the same join fails it. This is a deliberately limited implementation of a known predicate simplification. In a family of ten independent consumed conditions, it reduces 6,109 backward keys to 101. Forward execution needs only 31 rows on that family. On other families the two methods have different worst cases.

## Transport to the host

**Key observation.** Control-flow recovery can change which instructions a lifter regards as calls or returns. A later stack join may then recreate an impossible pairing or leave a syntactically present operand with no source. Both outcomes must be measured at the client boundary.

The optional [front end](choice_stack.py) computes a separate fixed point from raw bytecode before the native run. Its only output to the host is E. The [host rule](logic/stack_support.dl) aligns raw jump, destination and definition through the existing instruction transformations. It consumes E in the main recursive global stack relation. The preliminary global instance retains the baseline transfer. The [IR transport](logic/stack_transport.dl) uses the same constraint for ordinary edges in a common owning function before PHI insertion. It does not filter synthetic return values or formal arguments. There is currently a separate solve followed by consumers in the host. A single mutually recursive solver for both analyses remains open.

**Support lemma for fixed IR.** Let B be the unfiltered functional stack equations on a fixed IR. Let S be their solution with strict edge restrictions. Relax a restriction at a destination input position (block,slot) exactly when S contains no variable at that position. Let C be the least solution of these relaxed equations. Then S ⊆ C ⊆ B. Furthermore C and B have the same nonempty positions. The [installer](stack.py) generates the lower stratum S and the positive recurrence for C from the same original equations.

The inclusions follow from monotonicity for a fixed IR and a fixed restriction. For coverage, induct on a derivation of a nonempty position in B. Seeds are unchanged. A copy, a suffix shift or a call-induced stack adjustment depends on a predecessor position and fixed IR metadata. Any witness at that position suffices for nonemptiness at the next one. On an edge, either S already supplies a witness or C accepts every arriving variable at that input position. This proves coverage in C. The argument would fail for a value-dependent copy rule outside this restriction. A surviving witness might still be the wrong definition. The lemma gives no general recall guarantee, especially if the global solver changes the IR itself.

## Run

Build the original and compressed engines as in [STACK.md](STACK.md). The optional comparisons need the following additional builds and the native choice library.

~~~bash
make -C seahorse check
for mode in guarded relational supported; do
    python3 -BI seahorse/stack.py "$builds/shrnkr-$mode" --policy shrnkr --seahorse "$mode"
done
python3 -BI seahorse/run_stack.py "$builds" input.hex --policy shrnkr \
    --supported --out work/supported
python3 -BI seahorse/ablate_stack.py "$builds" input.hex --policy shrnkr \
    --packed-frame --guarded --relational --factored --supported \
    --all-tables --out work/observations.json
~~~

| Switch | Proof computation | Host consumers |
|---|---|---|
| `--packed-frame` | None | Equivalent local and global stack substitution |
| `--guarded` | Backward signed queries | Main global stack |
| `--relational` | Backward signed queries | Main and strict functional stack |
| `--factored` | Forward choice rows | Same native binary as `--relational` |
| `--supported` | Forward choice rows | Main and support-preserving functional stack |

All modes keep evidence about observed and impossible facts outside the analysis. The operating budgets for the two proof algorithms differ. Use matching semantics and matched closures to evaluate precision. Include the costs and failures of all attempts for availability. See [the assessment](ASSESSMENT.md) for the experiments and related work.
