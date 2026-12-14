# Isolating the SIMD effect in SeaHorse

**What changes when the same analysis uses SIMD?** The baseline for this question is the scalar producer-change detector in SeaHorse. The stack representation, signed choices, proof outputs, reduction rules, functional stack logic and decompiler are identical for all arms. The [comparison with SHRNKR](ASSESSMENT.md) estimates a different effect.

## What is vectorized?

A transfer at p selects a target t. Each surviving slot has a pair of columns in the outgoing row. One column contains a direct word or an interned pair of alternatives. The next contains truth information. The client is collecting a set of definitions for this specific transfer. It needs to inspect the word column only. In particular, an unchanged pair can be recognized independently of the current choice anchor. The high tag bit and the low 32 bits suffice to recognize repeated column payloads within a solve. Equal signatures imply identical contributions to this unary projection. Different signatures may still denote the same contribution and are processed conservatively.

The [scalar detector](src/slot_delta.hpp) compares these signatures individually. AVX2 extracts four word columns, compares them and forms four update bits. AVX-512 extracts eight and produces an eight-bit comparison mask. Each implementation handles the remaining positions with scalar operations. The [projection](src/slot_delivery.cpp) visits only the set bits and keeps all prior witnesses when a subsequent arrival is shorter. It never skips the forward control transition. Two arrivals with identical delivered producers can still enable different later control transfers.

The [slot representation](src/slot_masks.hpp) has two orientations for each definition. A destination mask records which successors carry it. Every present (destination, definition) pair has a position mask. Let T denote the set of valid targets, Vᵈ the targets carrying d, and Pᵈₜ the positions holding d on t. Compute the following differences.

~~~
Excluded destinations for d   = T AND NOT Vᵈ
Possible positions for d      = OR over t of Pᵈₜ
Excluded positions for (t,d)  = possible positions for d AND NOT Pᵈₜ
                                 for each t in Vᵈ
~~~

An edge-wide exclusion therefore subsumes every position on that edge. An implicit terminal contributes only to the source union. The lowest 64 positions fit in an inline machine word. Higher positions allocate additional words as needed. A complete EVM position set can require sixteen 64-bit words. A dense numbering of targets is local to one jump. The physical target count does not inherit the 1,024-position stack bound. The default implementation keeps the logical work budget of the original explicit projection for comparison.

In the [local binding rules](logic/stack_reads.dl), a nonterminal DUPn reads position n−1. A SWAPn reads positions 0 and n. An ordinary pop reads a contiguous prefix. The entire boundary observation is retained at a block tail. In the [global rules](logic/stack_matrix.dl), a slot i selects the mask for word ⌊i/64⌋ and tests bit i mod 64. These operations and the packed selector register are common to all SIMD arms.

## What is held fixed in the resident comparison?

The test uses one Linux process, a single pinned hardware thread and the same embedded Soufflé engine. Both shared objects are loaded before measurement. The native functor library is resolved with the host. The experiment checks the loaded code mappings, PID, CPU dispatch, every emitted proof file and the content of all 101 native output tables. A new Soufflé database is constructed on every invocation. Each program has one untimed warm-up followed by a permutation of the three arms and its reverse. Pairing by program prevents a fast or frequently repeated input from dominating the estimate.

The clock starts before fact generation from runtime bytes and stops after native lifting and TAC export. The interval includes proof construction, serialization, function recovery, SSA and output. Loading libraries, starting a process and validating output are outside the clock. The experiment checks both CPU time and elapsed time. The scalar arm performs exactly the same change-detection algorithm as its SIMD counterparts. A separate option, `plain`, disables this detection and changes the work performed.

The [results](evidence/simd-resident.json) contain both measurements and enough metadata to interpret their scope. The first 64 runtimes come from the fixed EtherVal RQ1.1 ordering in [the assessment](ASSESSMENT.md). The 256-program replication includes those first 64. A separate sensitivity check excludes them. Within a panel, compute the arithmetic mean of the two repetitions per program and arm. Report sums of those means, plus the geometric mean of the per-program vector/scalar ratios. The 95% interval resamples programs with replacement 10,000 times. A ratio below one favors SIMD. This is a within-machine experiment.

## Resident end-to-end results

The replication completed all 256 inputs in one PID. There were 1,536 timed invocations and one untimed warm-up per input. The 101 native tables and all input facts were identical across the three execution paths. The tables also matched the corresponding standalone matrix build for all inputs. Negative changes in the following table indicate less time. Sums are normalized to one pass by averaging the two repeated measurements per program. The reported change and its interval use paired geometric means. These measures need not agree in their direction for very small effects.

| Detector | CPU seconds | Elapsed seconds | CPU seconds in proof stage | CPU change | 95% bootstrap interval | Faster / slower programs |
|---|---:|---:|---:|---:|---:|---:|
| Scalar | 204.996 | 205.401 | 1.705 | Reference | — | — |
| AVX2 | 204.837 | 205.195 | 1.685 | -0.095% | [-0.333%, +0.136%] | 132 / 124 |
| AVX-512 | 204.659 | 205.013 | 1.693 | -0.159% | [-0.377%, +0.050%] | 135 / 121 |

| Panel | AVX2 CPU | AVX2 elapsed | AVX-512 CPU | AVX-512 elapsed |
|---|---:|---:|---:|---:|
| First 64 | -0.065% | -0.100% | -0.184% | -0.007% |
| Replication 256 | -0.095% | -0.027% | -0.159% | -0.160% |
| Additional 192 | -0.060% | +0.029% | -0.172% | -0.161% |

The proof producer accounted for 0.832% of scalar CPU in the 256-code replication. Of 10,906,461 candidate slot comparisons, 2,640,872 required insertion checks. AVX2 processed 94.18% of the lanes in full groups. AVX-512 processed 87.23%. The scalar and SIMD implementations differ only in their comparison operation. Bit sets, lookup, stack propagation and the rest of the pipeline remain common.

## Attribution

For the 64-code panel, a separate hardware sample attributed approximately 0.88% of user-mode proof-stage cycles to the scalar detector and 0.44% to the AVX-512 detector. This profile used 18 invocations of the full panel per mode, with the same library resident, independent of the primary timer. There were 83 scalar-detector samples in 9,519 user-mode samples for the scalar arm. This is an estimate of scale. Combining samples from one run with CPU time from another does not give an exact timing of the inner loop.

The proof stage consumed 0.293 of 38.153 scalar CPU seconds on that panel. The approximate fraction of all CPU attributable to the detector is therefore 0.007%. Even a perfect optimization of the whole proof stage would save at most its measured share with unchanged downstream costs. A faster detector cannot be used to explain the large speed difference between the host and the compressed stack implementation.

## Reproduce

Build a matrix solver as described in [the analysis setup](STACK.md). The resident benchmark can build its embedded library once from the same generated C++ source. It requires a Linux CPU supporting the selected instruction set. Choose a CPU allowed by the current process affinity. The executable-default dispatch uses AVX-512F when supported, then AVX2, then the portable scalar code. An explicitly unavailable kernel raises an error.

~~~bash
make -C seahorse check
make -C seahorse simd-demo
make -C seahorse simd-demo INPUT=/path/to/program.hex

builds="$PWD/seahorse/build/stack"
python3 -BI seahorse/stack.py "$builds/shrnkr-matrix" --policy shrnkr --seahorse matrix
cpu=$(python3 -c 'import os; print(min(os.sched_getaffinity(0)))')
python3 -BI seahorse/compare_simd.py "$builds" /path/to/panel/*.hex \
    --cpu "$cpu" --simd both --out work/resident.json
~~~

The demo replays only the change detector. The resident benchmark times the full analysis and fails if the proof inputs or native tables differ. It is intended for panels known to complete within available memory. It has no subprocess timeout, so it cannot establish the general completion rate. Use the ordinary [paired driver](ablate_stack.py) for that question.
