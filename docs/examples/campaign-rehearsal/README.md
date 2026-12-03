# Local active-search rehearsal

From the repository root, compile the touring example and time a short run on the intended host.

```sh
kayakgen presearch brief docs/examples/class_brief.json | jq -e '.search_spec' > example-spec.json
taskset -c 0,1 kayakgen presearch rehearse example-spec.json docs/examples/campaign-rehearsal/local-cpu.json trial
jq '{status, holds, elapsed_seconds, completed_hulls_per_hour, feasible_hulls_per_hour}' trial/campaign_rehearsal.json
```

Select two CPUs available on the target machine. The example runs one seed at two threads, builds its baseline and evaluates up to four proposals through the active-search runner. A second invocation with a fresh output directory repeats the workload. Compare the report's workload identity and trial counts before comparing rates. Wall time includes worker startup, both baseline evaluations, the search and verified local ledger copies. The reduced-resolution baseline changes only hydrostatic station count. Its paired objective differences and timing apply to that baseline. The measurement grants no ranking or promotion credit.

Each seed has a native run directory, a worker log, a health record and a pull directory. An unset lease denotes an unleased run. The memory fields distinguish an explicit allocation, the cgroup limit when exposed, and sampled worker RSS on Linux. A missing memory value is unknown. The CPU runner reports a hold for requested GPU or OpenFOAM execution. A stopped chain and a missed progress deadline also hold the rehearsal. Inspect the recorded reason and worker log.

The pull contains checksummed, immutable snapshots and an atomically published latest pointer. Each pull captures a quiescent native runner checkpoint. The interval depends on when that algorithm emits checkpoints. An unfinished transfer leaves the previous pointer intact. Restore into a fresh directory with `kayakgen presearch restore trial/chain-0/pull recovered`. The active-search runner enforces its existing ownership checks on resume. The local copy measures recovery on this filesystem. A remote or interruptible host needs a pull measurement on its actual storage route.
