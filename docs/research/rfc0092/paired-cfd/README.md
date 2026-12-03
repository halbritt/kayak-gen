# Paired free-surface CFD controls

Run the historical command in the user guide to replay both controls. Each comparison uses the stored paired baseline and the full-hull force and pitch moment. These archived data cover two different campaigns.

* The v16 nulls used the same design through both code paths with a 5 or 10 µm mesh-skin offset. The diagnostic table supplies a series of 600-step windows, advanced by 300 steps. Across both speeds, 11 of 26 windows trip at least one check. All three null runs pass in the original 4301–4900 window. The histories share timesteps and some runs ended early. The count describes these records only.
* The v13 near twins use the same 5.5 kn reference. For each hull the extract records the six 100-step means of full-hull drag, vertical force and pitch moment over steps 4301–4900. The stage 5 hull passes all five diagnostic checks. Stage 6 looks 0.58534 N better than baseline. The contemporary record failed its settling check. The later detector, developed using this incident, flags vertical drift, pitch drift and block jump on replay. The window changes state while the apparent advantage develops.

The original thresholds are 0.25 N for a drag increase, 0.15 N for absolute drag drift, 4 N for absolute vertical drift, 2.5 N m for absolute pitch drift, and 0.30 N for the largest difference between adjacent drag blocks. Drift compares the second half-window with the first. The paired CFD reading remains report-only. A discriminating comparison would need a stable reference history and repeated pairs resolving the proposed change.

The [extract](extract.json) records SHA-256 for the input table and the six underlying near-twin histories. To reproduce it with the retained boat archive, run `python3 extract.py /path/to/cache > reproduced.json` and compare the result with the checked-in extract. Extraction doubles the pressure and viscous components of the half hull. The stored v16 table already uses the full-hull convention.
