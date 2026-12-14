# SeaHorse · Shared stack summaries for EVM lifting

[Upstream Gigahorse](https://github.com/nevillegrech/gigahorse-toolchain/commit/96a8bb7a419851396835f0f568bc8070c1dd18b7) is the parent of this research branch. The host remains unchanged. All code for this experiment lives in this directory.

[Research assessment](ASSESSMENT.md) · [Resident SIMD comparison](SIMD.md) · [Transfer precision](INDEXED.md) · [Prior work](RELATED.md)

**Current experiment.** [Shared stack summaries](STACK.md) replace local statement-by-statement stack propagation and instantiate the resulting prefix and suffix directly in the global analyses. Build private engines with [stack.py](stack.py), select the same upstream strategy [with or without SeaHorse](run_stack.py), or run a [paired comparison](ablate_stack.py). All experiments leave the original checkout intact.

The [signed choice solver](RELATIONAL.md) also represents the dependence of a branch and a surviving word on the same dynamic input. A negative relation computed from bytecode is consumed during global stack propagation and before PHI construction. These variants may change the result. The older native overlay below applies after global CFG reconstruction. Its results belong to that experiment.

[Earlier joint fixed point](LOCAL-GLOBAL.md) · [Procedure recovery](RESEARCH.md) · [Earlier results](EVALUATION.md) · [Reproduction](REPRODUCE.md)

## Reproduce the matrix experiment

The [stack substitution](STACK.md), [conditional solver](RELATIONAL.md) and [matrix client](SIMD.md) are separate parts of one experiment. The current combined build requires Python 3.11 or later, a C++17 compiler and the host dependencies. Run the following from the repository root. The demo checks every change mask before timing. Its synthetic default uses 64 slots.

~~~bash
make -C seahorse check
make -C seahorse simd-demo
builds="$PWD/seahorse/build/stack"
python3 -BI seahorse/stack.py "$builds/shrnkr-matrix" --policy shrnkr --seahorse matrix
python3 -BI seahorse/run_stack.py "$builds" input.hex --policy shrnkr --matrix --out work/matrix
~~~

For a full scalar/AVX2/AVX-512 comparison with the same binary and no library loading inside the timed region, use [compare_simd.py](compare_simd.py) and the [measurement protocol](SIMD.md#reproduce). The complete driver and the resident experiment use different timing boundaries.

## Earlier experiment on recovering return roles

**Research question.** When execution enters a block repeatedly with different pending continuations, what information must survive a join to recover both the reachable returns and the definitions passed through them?

**Challenge.** A local cycle can represent progress through a sequence of distinct return addresses. Recording a loop header once can suppress a necessary revisit. Relaxing that bound may expose several candidate stack effects. Independently minimizing the input and output counts can then create a pair no path produced. Even correct counts alone do not identify the returned words.

**Current hypothesis.** Retain the incoming word consumed at a return and the simultaneous result vector, indexed by the entry and the particular exit. Derive them by following known control labels while tracking definition identity separately. Export an entry-slot substitution only when it holds for every modeled return at that exit. The overlay uses the substitution before the native functional stack join. When different alternatives disagree, this prototype leaves the corresponding native transfer unchanged. It does not alter global context selection.

**Upstream control.** Upstream already uses dominance to reduce which loop entries must be recorded. This optimization motivates a fresh comparison. It does not establish whether the remaining revisits carry distinguishable stack states. Results from older toolchain forks are excluded here.

## Run

Use Python 3.10+ and a C++17 compiler on Linux. Run these commands from the repository root.

~~~bash
make -C seahorse check
demo=$(mktemp -d)
printf '%s\n' 6003565b60096011565b600f6011565b565b56 > "$demo/bytecode.hex"
python3 -BI seahorse/facts.py "$demo" --stage all
cat "$demo/FrameExit.facts" "$demo/ExitOrigin.facts" "$demo/ReturnTuples.tsv"
~~~

The candidate at 0x3 returns at 0x10. After two visits to the shared jump at 0x12, the exit consumes the original input at slot 0. This toy program checks the conditional fragment transfer only.

For a native run, build the upstream functor as usual. Set FACTS to a fresh copy of a complete Gigahorse input directory with bytecode.hex. Use paths without spaces for the macros. Keep outputs separate by arm.

~~~bash
run=$(mktemp -d)
engine="$run/engine"
python3 -BI seahorse/overlay.py "$engine"
python3 -BI seahorse/facts.py "$FACTS" --stage all
mkdir "$run/out"
macros="GIGAHORSE_DIR=$engine CONTEXT_SENSITIVITY=TransactionalWithShrinkingContext PRE_CONTEXT_SENSITIVITY=TransactionalWithShrinkingContext BLOCK_CLONING=HeuristicBlockCloner BULK_ANALYSIS= ENABLE_LIMITSIZE="
souffle -j 1 -M "$macros" -L "$engine/souffle-addon" -o "$run/native" "$engine/logic/main.dl"
LD_LIBRARY_PATH="$engine/souffle-addon" "$run/native" --facts="$FACTS" --output="$run/out"
~~~

| Stage | Evidence consumed by the solver |
|---|---|
| off | None |
| width | Uniform stack effects for closed, re-entered fragments |
| target | Width and the invariant source of the consumed destination |
| all | Width and all unanimous incoming-slot bindings, including results |\n| support | Also exclude incompatible formal inputs in shared blocks. Requires the --support overlay |

FrameExit.facts contains the entry, exit instruction, consumed count and produced count. ExitOrigin.facts contains the entry, exit instruction, port and input slot. Port 0 is the destination. Port n+1 is result n. The separate ReturnTuples.tsv audit file gives the entry, exit and producer vector, destination first. Negative values encode input slot i as −(i+1), positive values encode a local definition at p as p+1. The tuple file is not a solver input.

The interpreter treats unknown control and budget exhaustion as reasons to decline the corresponding proof. It may overapproximate conditional branches. The substitution assumes the mapping from the native private return and incoming slot to the raw fragment is valid. It does not establish path feasibility or full program correctness. The two passes use bounded exploration. No general speedup is assumed.
