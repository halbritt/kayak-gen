# RFC 0092 Milestone 2 results

The local touring rehearsal produced a costed proposal for one of four synthetic design trades. A separate replay of the historical 10.9 campaign retained three of six finalists. One chain had a legitimate plateau with no eligible finalist. Across all six chains the stopping rule said to continue.

## Same-scope measurements

Each column uses the same search spec, software fingerprint, CPU affinity and fixture inputs. The four touring evaluations used one chain on two CPU threads. CLI times include starting a fresh process. The admission time sums the brief, rehearsal and pricing commands. Finalist time covers reading retained two-grid observations and checking the full original gate contract.

| Quantity | First run | Repeat |
| --- | ---: | ---: |
| Touring rehearsal, four feasible hulls | 8.47 s | 8.50 s |
| End-to-end rehearsal rate | 1,701 hulls/h | 1,695 hulls/h |
| Time to touring admission decision | 10.06 s | 9.89 s |
| Time to verify all six historical finalists | 0.456 s | 0.497 s |
| Replay wall time per eligible historical finalist | 0.152 s | 0.166 s |
| Recomputed evaluations after interrupted pull, separate two-generation control | 2 of 4 | 2 of 4 |
| Restore and resume that control | 5.79 ms + 200 ms | 7.67 ms + 207 ms |

The worked pricing proposal assumes zero incremental local rental charge and 60 seconds of additional verification. Under that price the local replay cost was $0 per eligible historical finalist. Historical search and solver costs, electricity and operator time are unknown. The four touring evaluations establish host throughput. They belong to a different workload from the historical finalists. These runs establish a baseline for comparing future implementations. Machine-readable results include both workload identities and the recovered frontier. [Measurements](measurements.json)

## What changed the verdict

- **Pricing.** The synthetic beam trade clears five seconds over 5 km at both 100 W and 160 W. The remaining opportunities hit a fixed width limit, fall below measurement resolution, or depend on relaxing a historical limit. A requested two-GPU profile holds on this CPU evaluator. Measured rates apply only to the execution that produced them. [Pricing example](../../../examples/campaign-pricing/README.md)
- **Recovery.** The four-evaluation touring run stopped on its declared budget. In the separate recovery control, the next pull stopped after copying the state file. Both repeats restored the preceding two-evaluation checkpoint. Recomputing the remaining two gave the same four candidate identities and final frontier as the uninterrupted run. [Local rehearsal](../../../examples/campaign-rehearsal/README.md)
- **Historical finalist verification.** Stage one alone selected zero. Full verification retained three after the original 75 stage-two checks per survivor. The six-chain roster contained 55,760 recorded stage evaluations after reconciling migrated copies. Chain `arm_strict_r5` was still improving. In the separately scoped chain-three plateau control its sole finalist missed the drag bar. A replay from an interrupted historical checkpoint generated eight proposals, seven of which passed the cheap waterline screen. The scope is the historical load, pose and numerical decision. [Finalist evidence and extraction](../../../examples/campaign-finalists/README.md)
- **Concurrent construction work.** Both split lower-shell cavity parts generated and passed digital readback on the v0.2.6 geometry. Detailed tooling, alignment, fit, complete mass accounting and physical trials remain open. [10.9 construction control](../../../examples/construction/README.md)

## Reproduce

Run the following twice with different fresh output directories. Select a CPU pair available on the host. The script exercises the public commands, writes the reports and restores the native run into the selected directory. The [checkpoint regression](../../../../tests/test_campaign_rehearsal.py) exercises the interrupted transfer and deterministic restart.

```sh
export PYTHONPATH="$PWD"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
taskset -c 0,1 "$(scripts/test-python.sh)" docs/research/rfc0092/milestone2/measure.py "$HOME/.cache/kayak-m2-first"
```

The measured backend is local CPU. Remote storage transfer, GPU execution, a newly commissioned class, an hours-long search and physical speed measurements each require separate evidence. The full repaired historical bow-dip violation remains an open Milestone 1 control.
