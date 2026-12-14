# Shared stack summaries for EVM lifting

**Can we make local stack information cheap enough to feed every stage of the lifter?** A DUP can inspect a deep word, and two swaps can restore the initial order. The deepest inspected word determines the input requirement. It says little about how much of the stack must be copied to describe the result. SeaHorse separates these quantities.

The [builder](stack.py) installs a separate copy of the selected local and global components. The equivalent modes through `fused` preserve the original calling-context policy, function recovery, SSA construction, public signatures and TAC generation. These modes aim for equality at the consumer boundary with less intermediate work. The optional [relational analysis](RELATIONAL.md) changes which definitions can travel on an edge. Its cost and precision require a separate evaluation.

## Local interpretation

**Key observation.** A stack position that no instruction has changed is an input selector with a known offset. The local interpreter can represent an entire untouched suffix by its first input index.

Number slots from the top, starting at zero. For an input stack X and a block prefix with net change δ, the local state takes the form

~~~text
Y = [a₀, ..., aₚ₋₁] ++ X[k:]
δ = p − k
~~~

Each a is an input selector or a definition of the current block. The native compiler also represents a missing definition explicitly when the host cannot assign a second SWAP definition. The minimum required input height m remains available for checking and reconstruction. The suffix cut k can be smaller than m. For example, two SWAP16 instructions inspect 17 words and restore the entire stack. DUP16 keeps k at zero, although its new top word refers to input 15.

[Native composition](src/stack_summary.cpp) encodes the implicit suffix starting at k by the integer −k. A positive handle indexes an immutable node containing one word, its tail and its prefix length. Pushing the selector immediately preceding an implicit suffix folds it back into that suffix. Identical nodes share an ID, with full key equality checked after hashing. A definition uses the host's negative variable number. The slot and handle namespaces are distinct.

For an instruction that pops m words and produces a fresh result, skip m links and prepend the definition. A DUP reads and prepends one word. A SWAP reconstructs up to 17 prefix positions and shares the rest. Explicit MOV and MOV2 forms use the host-assigned new variables. These cases implement composition with a single instruction. The running stack watermark and net height remain the host's original quantities.

[The local rules](logic/stack_local.dl) propagate a handle per instruction boundary. For interior instructions they expose the operands, together with the top result needed by the implementation check. At the end of a block they expose the surviving entries required for continuation recognition and functional lifting. The two extra input positions in the host's local convention are retained. The lifter never has to enumerate the untouched suffix at every instruction.

## Bit-parallel composition

**Key observation.** In the legacy EVM, DUP16 inspects the sixteenth word and SWAP16 exchanges the top with the seventeenth. A register of 21 six-bit fields can express every one of these permutations. The bound on the register need not impose a bound on the logical stack.

The optional [packed kernel](src/stack_bits.hpp) represents a word sequence by an immutable basis B, a selector register R, a length p and a tail offset k. Lane i occupies bits 6i through 6i+5. The denotation is

~~~text
[B[R₀], ..., B[Rₚ₋₁]] ++ B[k:]
~~~

A lane stores an index into B. All EVM origins, variable numbers and input positions stay in the full-width basis. Let Uₚ place a 1 at the low bit of each of the p occupied fields. The native operator specializes composition as follows.

| Operation | Register update | Boundary effect |
|---|---|---|
| DUPn | `R' = (R << 6) OR select(n−1)` | Increase p. A read in the tail computes k+i−p |
| POP of m positions within the register | `R' = R >> (6m)` | Decrease p by m. A longer pop skips the rest in B |
| SWAPn | `z = (R XOR (R >> 6n)) AND 63`, then `R' = R XOR z XOR (z << 6n)` | Extend the register with consecutive basis positions up to n when necessary |
| PUSH of a fresh word with a pending permutation | `R' = (R + Uₚ) << 6` | Prepend the definition to B and increment both p and k |

The extension uses a precomputed ramp of consecutive lane indices. Each old selector is at most k+16. Before a step, a full register or k greater than 46 causes the current permutation to be materialized once onto the shared basis. Consequently each increment starts at a value at most 62. The update cannot carry between fields. In the absence of a permutation, ordinary stack effects use the basis directly. An explicitly lifted SWAP may create two fresh definitions and therefore uses the general basis operation.

The packed operator has the same denotation as the linked operator. A DUP copies the selected value, a SWAP exchanges exactly two fields, and prepending a basis word changes the address of every old word by one. Removing a selector which already equals the preceding basis position preserves the denotation. Materialization first selects the live suffix and then prepends the recorded values in reverse order. None of these rules discard a deeper word merely because a register is full.

The comparison between `on` and `bits` holds the Datalog program fixed. The register targets local composition only. Global control still uses the configured policy and joins instantiated facts. Hashing larger selector records, handling a rebase and reading through the basis all cost time. A single instruction microbenchmark cannot establish an end-to-end benefit.

## Compute shape together with selectors

**Key observation.** A running height difference can be negative. The number of required inputs m and the number of live outputs p at that minimum are both nonnegative. An instruction that would underflow the current prefix asks for exactly the missing inputs.

For an instruction inspecting a words with net change δ, let c = max(a − p, 0). The updated pair is (m+c, p+c+δ). Encode the pair in one machine word W = 2³²m+p. A single step gives

~~~
W' = W + (2³² + 1)c + δ
~~~

[The native operator](src/stack_frame.hpp) checks the representable range of each field. [The fused rules](logic/stack_frame.dl) propagate this word next to the selector handle. This removes two separate recursive scans for per-instruction frame information. A missing opcode effect takes a separate path that retains known local writes and suppresses invented formal inputs. The emitted block still has exactly the original minimum and net change. In particular, this design retains the watermark.

## Join, compose and instantiate

**Key observation.** Tracking one definition through positions gives a sparse Boolean relation. In a straight-line EVM block most positions share one displacement. Only permutations, copies and fresh results require additional information.

[The reference algebra](model/bands.py) represents a transfer by a table of output masks D indexed by displacement d and a table K indexed by local definition. For a modeled definition v let Xᵥ be the mask of its input positions. With all shifts clipped to the configured width, instantiation is

~~~text
out[v] = K[v] ∪ ⋃d ((X[v] << d) ∩ D[d])
~~~

Here a negative shift means a shift toward the top. Include K[v] only for an active definition. A transfer contributes no writes until its edge is enabled. To pull a requested output mask U back to the input, take the union of (U ∩ D[d]) shifted by −d.

**Join.** Combine equal keys by bitwise union if both effects are enabled on the same input and refer to the same observation. When two edges carry different actual arguments, instantiate their respective effects first. Otherwise the analysis could apply the first effect to the second input. At a global join the host's relation insertion takes the union of instantiated facts.

**Composition.** For a displacement a from A followed by b from B, add the following mask to displacement a+b.

~~~text
D[B ∘ A][a+b] ∪= (D[A][a] << b) ∩ D[B][b]
K[B ∘ A][v]   =  K[B][v] ∪ image(B, K[A][v])
~~~

The intersection accounts for intermediate truncation. Reversing a shift cannot restore a discarded word. If B has a single displacement, different displacements of A remain distinct or vanish. The result has at most as many movement terms as A, and at most the sum of the original write terms. The conservative fusion rule admits this case when all intermediate observations have been preserved. In general a composition can require the product of the term counts. The implementation does not automatically bypass control decisions, intermediate reads or context changes.

**Instantiation in the native global analyses.** A basic block has a deterministic selector map. [The native specialization](logic/stack_global.dl) uses indexed prefix copies and one guarded shift on the suffix. An incoming fact for slot j needs no search over the other suffix positions. Its output is j+δ if that position is beyond the explicit prefix and inside the original output range. The normal and preliminary recursive analyses both see the same output table boundary and the same native relation limits. No recovered private function is required to start.

The bit-mask algebra and the [incremental shared-stack model](model/spine.py) are executable reference implementations. The equivalent native modes use the straight-line specialization described above and the existing global set union. They require no additional solve per contract.

## Why answers should be preserved

For an entry of a well-formed block, handle 0 denotes the identity substitution. Induct over its instructions. Every local producer is the original variable assigned at that instruction. Each copy or swap selects the same input word as the original local rule. Other live words move by the fixed net stack change. Folding a restored prefix into an implicit suffix preserves every index. Hence the local observations available to upstream consumers and the complete logical block transfer coincide.

For any global input relation, each output position is either a fresh definition, an explicit prefix copy or an implicit suffix copy. These cases partition the original local map on supported blocks. Their relational union is therefore the same transfer on every input. Keeping the same edge and context rules then preserves the simultaneous least fixed point under complete positive iteration. The argument assumes the supported opcode metadata, variable assignment and finite index bounds. It does not guarantee identical partial answers under timeouts, resource caps, order-sensitive choices or different front-end transformations. The implementation checks those conditions empirically.

Let L be the instruction count and H the largest represented local height. Retaining a full local stack per instruction can require order LH slot facts. With fixed-depth EVM DUP and SWAP, each instruction creates at most a constant number of immutable nodes. Composition takes expected constant time with hashed interning. Observing a deep position can take O(H) link traversals. Reporting a complete tail by independent lookups can be quadratic in its materialized length. The number of global contexts, the size of the requested relation and the downstream phases remain separate costs. A lower local bound alone does not guarantee end-to-end speed or RSS improvements.

**An exact separation in materialized local facts.** Execute n copies of PUSH1 1, n copies of the instruction pair ISZERO and POP, then STOP, with n between 1 and 1,024. At the peak every pushed word is still needed by a later ISZERO. Eliminating dead words alone cannot avoid representing this live prefix. Sum the heights before the pushes, before the two operations of each pair and at STOP. Include the two extra formal inputs at every boundary. Each of the original before and after tables has (3n² + 13n + 4)/2 entries. Each projected table has 2n+2 entries. There are 3n+1 input handles and at most a linear number of auxiliary facts and native nodes. Every operand read on this family inspects the top, and the final prefix is empty.

The [measured counts](evidence/stack-width.json) agree at all eleven powers of two from 1 to 1,024. At the upper endpoint, either original table contains 1,579,522 facts, while either projected table contains 2,050. The local use and output relations agree on all 1,024 operand uses and 71 output entries. This is a parametric result for two materialization strategies within the EVM height limit. Neither count measures process memory. An imperative stack interpreter could also avoid a full snapshot at every instruction.

## Run the native comparison

Use the repository's normal Python dependencies, a C++17 compiler, Soufflé with 64-bit domains and the matching Gigahorse functors. The measurements use Soufflé 2.4.1. Place the compiler and its preprocessor on PATH. From the repository root, choose a new directory for the builds.

~~~bash
make -C seahorse check
builds="$PWD/seahorse/build/stack"
for policy in gigahorse elipmoc shrnkr; do
    for mode in off on bits fused; do
        python3 -BI seahorse/stack.py "$builds/$policy-$mode" \
            --policy "$policy" --seahorse "$mode"
    done
done
python3 -BI seahorse/stack.py "$builds/shrnkr-local" --policy shrnkr --seahorse local
~~~

Pass `--addon /path/to/souffle-addon` to the builder if the compiled native functors are installed outside the checkout. The builder uses a fresh directory for each combination. The Gigahorse, Elipmoc and SHRNKR presets select the same upstream code with CallSiteContext at depth 1, TransactionalContext at depth 8 and TransactionalWithShrinkingContext at depth 20, respectively.

~~~bash
python3 -BI seahorse/run_stack.py "$builds" input.hex --policy shrnkr \
    --without-seahorse --out work/off
python3 -BI seahorse/run_stack.py "$builds" input.hex --policy shrnkr \
    --with-seahorse --out work/on
python3 -BI seahorse/ablate_stack.py "$builds" input.hex --policy shrnkr \
    --local-only --bit-packed --packed-frame --all-tables --rounds 2 --out work/paired.json
~~~

The driver uses separate caches and the original `gigahorse.py` with fallback, inlining and signature lookup disabled to keep the selected configuration fixed. The paired runner starts from runtime bytecode and times fact generation and native lifting through TAC export. It charges one solver process per arm and rotates the order by input digest. Reverse-order repeats exchange the first and last positions. It reports failed and capped runs separately. CPU excludes compilation, offline projection and output comparison. RSS is the reported child high-water mark. `--all-tables` additionally records order-independent content hashes of all emitted CSV files. Check the paired report for differences before interpreting the timing.

Use `--bit-packed` on the driver to select the packed implementation, `--packed-frame` for one-pass shape and selector composition, or `--local-only` to replace local stack propagation alone. On the paired runner these flags add the corresponding arms. Each additional arm requires a matching build for that policy. The packed kernel uses a compiler supporting unsigned 128-bit integers. The optional `native_rss` field comes from GNU time and measures the isolated native solver. The `rss` field can include a high-water mark inherited from the Python launcher. Neither field measures peak memory of a separate relational prepass.

## Interpreting changed answers

`--labels truth.json` is optional and is read only by the evaluator. The top-level keys are lowercase SHA-256 digests of decoded runtime bytes. Under each digest, `jumps` uses arrays of [use PC, target PC] and `du` uses [use PC, operand, definition PC]. For each query type, supply an `observed` array of proved positive facts and optionally a `possible` array containing every feasible fact. Absence from an execution trace alone cannot establish an error. Only pass a complete may bound as `possible`. Equal bounds describe complete ground truth.

A removed positive or an added fact outside a supplied upper bound is a regression. Adding proved facts or excluding impossible facts with no unknown changes is a gain in the query relation. Unknown changes are retained individually. Other changes to emitted artifacts and coverage failures are separate categories. A changed answer needs independent causal evidence before it can be attributed to a more precise abstraction.

## CPU attribution

Pass `--profile` to the builder for a separate timed executable. The generated single-threaded Soufflé strata are timed with the process CPU clock. Each reader or writer is charged once and subtracted from its enclosing stratum. The reported phase percentages include fact generation and residual process costs. The instrumentation depends on the generated layout in Soufflé 2.4.1. Always pair a profiled executable with an uninstrumented build and compare answers. Memory growth is a change in the process high-water mark. A zero change need not mean zero allocation.
