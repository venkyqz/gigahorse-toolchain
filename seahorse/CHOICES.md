# Which stack correlations survive a control transfer?

**Research question.** Can an EVM lifter discover control edges and the definitions they deliver by carrying just the choices that remain distinguishable? A block's minimum input height and its map of stack positions are useful ingredients. The difficult step is a join, where two possible stacks may allow different successors, or may deliver different words to a common successor.

[The initial experiment](LOCAL-GLOBAL.md) identified a missing predicate on an incoming word. This note studies a domain in which the predicate and the surviving words can depend on the same choice. The implementation starts at bytecode PC 0 with an empty stack. It takes no function boundaries, precomputed CFG, execution trace or call strings as inputs.

## A decision about one word can constrain another

Suppose that a join receives either the stack prefix `[0,A]` or `[1,B]`. The top word is tested by a conditional jump. Each destination is feasible. The fall-through destination can receive only `A`, and the taken destination only `B`. A pair of marginal sets admits both crossed outcomes.

Let one free bit x select the two incoming alternatives. Store the prefix as

~~~
[if x then 1 else 0, if x then B else A]
~~~

The same bit occurs twice. Once an edge fixes x, every occurrence is fixed. For another word that is genuinely independent, leave its own bit free. The bits name choices among co-occurring words at this point in the program. They do not name preceding blocks, branch locations or individual loop iterations.

A second situation is equally important. The same successor can be reached through two different PUSH instructions containing the same number. Any observation that keeps only that number loses the distinction between those definitions. We therefore keep each word's abstract destination and its direct definition as separate fields.

## Compile substitutions first

**Key observation.** DUP preserves a word, SWAP permutes words and POP deletes one. A newly computed word has a fresh direct definition. The finite model can also preserve an input destination through a low-bit mask, with the mask operation as the fresh definition. Each resulting word depends on at most one input word.

[The block compiler](model/semantics.py) computes the minimum stack demand, maximum temporary growth, net height change, an output prefix of selectors, operand reads and guarded exits. Untouched positions move by the net height change. A selector is a constant or a unary map on one input position. The test on a conditional jump may include a block-local ISZERO chain. Tests of an unknown definition admit either direction. A destination is a known literal label, a symbolic input destination when interpreting a fragment, or unknown.

After selecting a particular outgoing arm and destination, the edge predicate is an intersection of at most two unary tests. A fall-through needs only the condition test. A taken edge also checks its destination. Discovery of those destinations is part of the fixed point.

This statement depends on the observation. An ADD can have two different operand origins. Its result has a single new direct definition. Predicting the numeric sum from its operands would change the selector language. Likewise, the model does not recover word values from memory or storage.

## Transfer preserves independent choices

**Key observation.** A test on a word that depends on one bit allows neither value, one value or both. An individual edge therefore binds at most two bits and never creates a dependency between previously independent bits.

For a fixed program point, stack height and relative input demand, a row of length h consists of constants w or selectors x ? w₁ : w₀, where the alternatives differ. A bit may occur in several positions with different alternatives. All bits in a row vary independently. A set of rows denotes their union, with no requirement that the rows be disjoint. Canonicalize each bit by its first surviving slot and order its two words at that slot. Every occurrence of that bit follows the same orientation. A row with d live bits denotes exactly 2ᵈ stacks, since each bit can be read back from its first slot.

**Transfer lemma.** The image of one row under one fixed arm and destination is empty or a single row. Its number of bits is at most the input rank. For each test, substitute its word expression and eliminate impossible alternatives. If two tests use the same bit, intersect their requirements. Apply each output selector to the remaining alternatives. Equal results become a constant. Renaming or reorienting surviving bits preserves their valuations. DUP occurrences of the same word keep the same bit. These operations implement the concrete image of the row under the finite word semantics.

The implementation observes ordinary operands before applying the branch test. It observes a successful jump's destination and direct producer together after selecting the taken arm. For joint external returns, the destination, producer and complete output tuple must all have a common witness. Output enumeration may itself be exponential in the number of requested words.

## Exactly when can two rows share one representation?

**Key observation.** A representable union has power-of-two cardinality. Two non-containing rows can form a larger row only if they have the same rank, are disjoint, and split the result into complementary halves. The structure of a single selector per position limits the possible halves.

**Exact union criterion.** For canonical rows A and B of equal length, a single row denotes their union if and only if at least one of the following holds.

1. A contains B or B contains A.
2. Every differing position contains constants in both rows. Link all these differences with one fresh bit. Leave the other coordinates unchanged.
3. The only differences are reversed alternatives in a subset of the positions of one shared bit. Separate that subset onto a new bit. For example, the union of `(A,C) | (B,D)` and `(A,D) | (B,C)` consists of two independent choices.

**Proof.** Each construction denotes the required union. For necessity, let H denote the union and suppose neither input contains the other. If one rank exceeds the other, the union size is strictly between the larger input size and twice that size. This contradicts the cardinality of H. If the ranks are equal, any nonempty intersection also yields a size strictly between consecutive powers of two. A and B must therefore be disjoint and each have rank one below H.

Read one representative position of H per bit. Restricted to A or B, each representative either becomes a constant or depends on one input bit up to reversal. This follows because each representative has only two possible words in H. All input bits occur among the representatives, since every other slot in H is a function of a representative. Losing one rank can thus only fix one representative or identify two representatives up to reversal. Two different such restrictions are simultaneously satisfiable unless they fix the same bit oppositely or impose opposite polarities on the same pair. Thus the halves either pin one bit, giving case 2, or enforce equality and inequality on one pair, giving case 3. Canonical ordering ensures that reversing a bit at all its positions does not create a false difference.

Containment also takes one scan. For each bit of the broader row, infer its value from the narrower row at every occurrence. The induced values must agree as a constant, the same bit or its negation. Fixed positions must match. [The executable test](model/choices.py) uses O(h) time with direct indexing of canonical bit identifiers. The Python implementation uses dictionaries for these finite maps.

## Joint closure on unknown control flow

The worklist is indexed by block, height and relative demand. Keep a batch of pending rows at each index. Combine compatible arrivals by the criterion above. If no combination is possible, retain the extra row. When processing a row, discover its enabled destinations from that row and enqueue the corresponding images. Record already processed canonical rows. The first closed iteration contains all and only the stacks of the explicit finite interpreter, represented as unions.

For one direction, the initial row is reachable, exact joins preserve the union and the transfer lemma preserves reachability. For the other direction, every arrival is either scheduled, included in a scheduled row, or covered by an already processed row. At quiescence, the union includes the initial state and is closed under every enabled edge. The finite word alphabet, bounded height and canonical bit names imply termination without an external resource bound. A work or memory limit may still prevent this fixed point from being computed in practice.

Let N be the number of processed rows, P the number of attempted pairwise joins, H the stack-height bound, and U the total number of operand reads over processed rows. The current batch scan takes O((N+P)H+U) expected time with hashing for the visited sets and fact collection, apart from reporting joint output tuples and indexing ordered results. An individual row has at most two taken destinations and one fall-through. Its row payload costs O(H). P can be quadratic in the size of an arriving batch. Merging is optional and the greedy order need not yield the fewest rows. General programs can still require exponentially many rows.

[The correlated-label family](model/families.py) makes n independent choices, each pushing two matching labels. The labels are consumed in pairs. Every individual label is possible, but exchanging partners introduces a spurious second jump. The explicit interpreter visits 8·2ⁿ−7 states. With this scheduling order the choice interpreter visits 7n+1 rows, including the final halt sites. It stores n linked bits at the widest point. These counts describe the family for n that fit the bytecode and height bounds. They do not imply linear time for the implementation, since copying a row still costs up to O(n).

## What must cross the next boundary?

For a reachable transfer s, let Rₛ contain the pairs (t,d) in which successor t can receive a surviving definition d. At the level of direct unary observations, the destination and source sets can be separated exactly when their Cartesian product equals Rₛ. An implementation can implicitly permit every destination for a definition that occurs on all destinations. For every other definition, retain its actual destination set. This gives an exact representation of this particular projection. It does not supply arbitrary joint stack tuples. An analogous test applies to caller and return-block pairs within each function.

Crucially, a position that admits both outcomes does not need to be split in the CFG just to recover different data sources. The relation passed to the data-flow consumer can carry the distinction. Unknown targets or an exhausted budget invalidate a negative certificate. The native experiments fall back to the original analysis on those programs.

## Prior work and claim boundary

[SHRNKR](https://sifislag.github.io/assets/papers/shrnkr.pdf) determines which history to forget while constructing global control flow. [Albert et al.](https://arxiv.org/abs/2004.14437) use stack-sensitive equations for EVM CFGs. [EVMLiSA](https://lucaneg.github.io/papers/BCRA25.pdf) already represents alternatives among abstract stacks. History sensitivity, stack reconstruction and keeping multiple abstract stacks are established techniques.

[Singh et al.](https://files.sri.inf.ethz.ch/website/papers/popl2018.pdf#page=16) retain shared factors across decomposed numerical joins. [Factorization of finite relations](https://arxiv.org/pdf/0705.4442#page=26), [exact join detection](https://arxiv.org/abs/0904.1783), [symbolic state merging](https://www.plai.ifi.lmu.de/publications/pldi12-statemerging.pdf) and [labeled union-find](https://binsec.github.io/assets/publications/papers/2025-pldi.pdf) are direct conceptual precedents. The claim under investigation here concerns the interaction of a restricted lossless union, transfer closure on unknown EVM edges and preservation of control and definition observations across lifting. Priority for the general algebra is unresolved.

[Superset Decompilation](https://arxiv.org/pdf/2603.28002v2) selects a consistent reading among candidate representations. This may analysis has to preserve all feasible readings. A compatible optimization objective is to reduce the cost of a cover while keeping its denotation, or a requested projection of it, unchanged. A more expensive solver cannot by itself improve precision under an unchanged exact specification.
