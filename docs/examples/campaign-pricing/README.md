# Price the touring fixture

The example asks whether a change gains at least five seconds over 5 km at both 100 W and 160 W. Its search variables and hard width limit come from the touring brief. The paired speed and requirement observations are synthetic. A narrower or wider beam in this example does not establish the response of a real hull.

Use the parent directory's `class_brief.json` and `method-qualification/{registry,packet}.json`. The output names each rejected opportunity, gives the travel time of each design at each power, and bounds the difference by pairing the faster reference with the slower candidate and vice versa. The speed controls use their stated numerical settings and error allowance. A proposal can proceed only if the lower return meets the worthwhile gain at every requested power, the speed difference clears the declared resolution, the submitted measurements satisfy every qualified hard gate, and the measured execution capacity supports the minimum trials within the specified cost and time.

The worked proposal includes the profile and workload identities selected for a local rehearsal. For a new execution, inspect the target profile, runtime, completed evaluations, elapsed time and holds in the actual rehearsal report. To price that execution on this fixture, run these commands at the repository root, with `report` set to its saved report path.

```bash
jq '{status, holds, profile, runtime, elapsed_seconds, completed_hulls, completed_hulls_per_hour}' "$report"

proposal_dir=$(mktemp -d "$HOME/.cache/kayakgen-pricing.XXXXXXXX")
cp docs/examples/campaign-pricing/paired-speeds.json "$proposal_dir/"
jq --slurpfile measured "$report" \
  '.profile_sha256 = $measured[0].profile_sha256 | .workload_sha256 = $measured[0].workload_sha256' \
  docs/examples/campaign-pricing/proposal.json > "$proposal_dir/proposal.json"

kayakgen presearch price docs/examples/class_brief.json \
  docs/examples/method-qualification/registry.json docs/examples/method-qualification/packet.json \
  "$proposal_dir/proposal.json" --rehearsal "$report"
```

Withholding the rehearsal gives a `hold` and an unknown trial count. A priced search that misses its worthwhile gain or cannot afford its minimum trials gives `stop`. `propose` identifies an opportunity for owner review. The output's `scope` is `fixture_only` whenever a synthetic study or qualification supplied part of its evidence.

The proposal pins the comparison file bytes. The comparison carries the brief and qualification identities, design hash of each hull, paired readings, named source and common operating pose. The tool reconstructs the physical design and replays method and envelope checks. The source supplies the observation values, matched conditions and control readings. Designer inputs supply the distance, gain and budget. The example assumes 60 seconds of incremental verification and a local marginal compute price of zero. The rehearsal measures throughput on the selected host. A different execution scope requires a matching rehearsal.
