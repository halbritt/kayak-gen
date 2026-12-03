import hashlib
import json
from pathlib import Path

import pytest

from kayakgen.search.campaign_finalists import stop_campaign, verify_finalists

EXAMPLES = Path(__file__).resolve().parents[1] / "docs/examples"
REPLAY = EXAMPLES / "campaign-finalists"


def save(path, data):
    path.write_text(json.dumps(data, allow_nan=False))
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def stop_control(root, *stages, budget=100):
    rows = [
        dict(index=i, best=b, evaluated=n, feasible=int(b is not None), complete=done)
        for i, (b, n, done) in enumerate(stages, 1)
    ]
    scope = dict(campaign="control", unit="s", metric="time", direction="min")
    record = save(root / "progress.json", dict(scope, chain="a", stages=rows))
    plan = dict(
        scope,
        schema_version="1",
        resolution=0.2,
        window=2,
        minimum_stages=3,
        evaluation_budget=budget,
        at_budget="hold_missing",
        chains={"a": dict(owner="current", copies=[dict(owner="current", record=record)])},
    )
    save(root / "policy.json", plan)
    return plan


def test_archive_stop_counts_migrations_once_and_retains_improving_chain():
    status = stop_campaign(REPLAY / "stop.json")
    assert status["decision"] == "continue"
    assert status["evaluated"] == 55760
    assert status["chains"]["arm_strict"]["copies"] == 2
    assert status["chains"]["arm_strict_r5"]["movement"] > status["resolution"]
    assert stop_campaign(REPLAY / "plateau.json")["decision"] == "stop_plateau"


@pytest.mark.parametrize(
    "stages, budget, expected",
    [
        ([(1, 3, True), (1, 2, True), (1.04, 3, True)], 99, "stop_plateau"),
        ([(None, 0, True), (1, 2, True), (1, 2, True)], 99, "hold_missing"),
        ([(1, 2, True), (None, 2, True), (1, 2, True)], 99, "continue"),
        ([(1, 2, True), (1, 2, True), (None, 0, True)], 99, "continue"),
        ([(1, 2, True), (1, 2, True), (1, 1, False)], 99, "resume_or_reconcile"),
        ([(1, 2, True), (1, 2, True), (1, 1, False)], 5, "stop_budget_partial"),
    ],
)
def test_coverage_or_budget(tmp_path, stages, budget, expected):
    stop_control(tmp_path, *stages, budget=budget)
    assert stop_campaign(tmp_path / "policy.json")["decision"] == expected


def test_owner_must_agree_and_missing_chain_needs_declared_policy(tmp_path):
    path = tmp_path / "policy.json"
    p = stop_control(tmp_path, (1, 3, True), (1, 2, True), (1, 2, True))
    copy = p["chains"]["a"]["copies"][0]
    obs = json.loads((tmp_path / "progress.json").read_bytes())
    obs["stages"][0]["best"] -= 0.1
    p["chains"]["a"]["copies"].append(dict(owner="old", record=save(tmp_path / "old.json", obs)))
    save(path, p)
    assert stop_campaign(path)["decision"] == "hold_ownership"
    p["chains"]["a"]["copies"] = [copy]
    p["chains"]["b"] = {"owner": "second", "copies": []}
    p["evaluation_budget"] = 7
    save(path, p)
    assert stop_campaign(path)["decision"] == "hold_missing"
    p["at_budget"] = "finish_partial"
    save(path, p)
    assert stop_campaign(path)["decision"] == "stop_budget_partial"


def test_historical_finalists_exact_stage_is_required_and_all_losses_retained(tmp_path):
    stage_one = verify_finalists(REPLAY / "verify.json", stage=1)
    assert stage_one["eligible"] == []
    full = verify_finalists(REPLAY / "verify.json")
    scoped = verify_finalists(REPLAY / "r3-frontier.json")
    assert list(scoped["candidates"]) == ["iter003_cand018"]
    assert scoped["eligible"] == []
    assert (
        "interval misses limit"
        in scoped["candidates"]["iter003_cand018"]["stages"][0]["reasons"][0]
    )
    assert len(full["candidates"]) == 6
    assert set(full["eligible"]) == {"iter036_cand018", "iter032_cand014", "iter021_cand010"}
    winner = full["candidates"]["iter036_cand018"]["stages"]
    assert len(winner[1]["readings"]) == 75
    assert winner[0]["readings"]["gain"]["upper"] == pytest.approx(-0.05364356454)
    assert full["candidates"]["iter003_cand018"]["stages"][1]["status"] == "skipped"
    p = json.loads((REPLAY / "verify.json").read_bytes())
    p["stage2_gates"].pop("seakeeping_gm_t_cm")
    save(tmp_path / "weaker.json", p)
    with pytest.raises(ValueError, match="changed historical"):
        verify_finalists(tmp_path / "weaker.json")


def test_new_contract_replays_bound_controls_and_cannot_borrow_another_hull(tmp_path):
    from kayakgen.eval.reference_registry import inspect_reference
    from kayakgen.model.hull import Hull

    upstream = EXAMPLES / "method-qualification"
    class_brief = json.loads((EXAMPLES / "class_brief.json").read_bytes())
    brief = save(tmp_path / "brief.json", class_brief)
    source = json.loads((upstream / "registry.json").read_bytes())
    packet = json.loads((upstream / "packet.json").read_bytes())
    base = Hull(**class_brief["search"]["base_hull"])
    candidate = Hull(**(class_brief["search"]["base_hull"] | {"beam_oa_m": 0.57}))
    hulls = {}
    for label, hull in (("base", base), ("candidate", candidate)):
        hulls[label] = save(tmp_path / f"{label}.json", hull.model_dump(mode="json"))
    refs = []
    for ref in source["references"]:
        key = ref["reference_id"]
        reading = json.loads((upstream / ref["source"]["path"]).read_bytes())
        for label in ("base", "candidate"):
            raw = json.loads(json.dumps(reading))
            if label == "candidate":
                raw["readings"][0]["value"] -= 0.01
            artifact = save(tmp_path / f"{label}-{key}.json", raw)
            refs.append(
                dict(ref, reference_id=f"{label}-{key}", source=artifact, hull=hulls[label])
            )
    registry = save(tmp_path / "registry.json", dict(source, references=refs))
    values = {}
    for s in packet["studies"]:
        key = s["requirement_id"]
        s["reference_id"] = f"base-{key}"
        b = inspect_reference(tmp_path / "registry.json", f"base-{key}", use="compare")
        s["binding_sha256"] = b["binding_sha256"]
        value = s["candidate_value"] = b["readings"][0]["value"] - 0.01
        values[key] = dict(
            unit=s["unit"], lower=value - s["max_error"], upper=value + s["max_error"]
        )
    candidate_study = dict(
        packet=save(tmp_path / "studies.json", packet),
        candidate_references={k: f"candidate-{k}" for k in values},
    )
    method = "analytic_scalar_control"
    evidence = dict(
        design=candidate.design_hash(),
        baseline=base.design_hash(),
        method=method,
        conditions=packet["studies"][0]["conditions"],
    )
    c = {"design": candidate.design_hash(), "qualification": candidate_study}
    gates = []
    for i, (key, limit) in enumerate([("wetted-area", 2.499), ("overall-beam", 0.618)], 1):
        gates.append({key: dict(unit=values[key]["unit"], limit=limit, comparison="le")})
        c[f"stage{i}"] = save(
            tmp_path / f"stage{i}.json", dict(evidence, readings={key: values[key]})
        )
    p = dict(
        schema_version="1",
        campaign="fixture",
        baseline=base.design_hash(),
        conditions=evidence["conditions"],
        stage1_method=method,
        stage2_method=method,
        stage1_gates=gates[0],
        stage2_gates=gates[1],
        candidates={"test": c},
        method_inputs=dict(brief=brief, registry=registry),
    )
    path = tmp_path / "verify.json"
    save(path, p)
    result = verify_finalists(path)
    assert result["eligible"] == ["test"]
    assert result["candidates"]["test"]["qualification"] == "fixture_only"
    p["candidates"]["test"].pop("qualification")
    save(path, p)
    assert not verify_finalists(path)["eligible"]
    c["qualification"] = candidate_study
    candidate_study["candidate_references"]["wetted-area"] = "base-wetted-area"
    save(path, p)
    with pytest.raises(ValueError, match="selected baseline and finalist"):
        verify_finalists(path)


def test_native_budget_replays_pending_keys_and_refuses_duplicate_chain(tmp_path):
    from kayakgen.search.active.runner import run_search
    from kayakgen.search.campaign_rehearsal_checkpoint import pull_checkpoint
    from kayakgen.services.artifact_store import load_run_manifest

    spec = json.loads((EXAMPLES / "class_brief.json").read_bytes())["search"]
    spec.update(
        algorithm=dict(kind="nsga2", population_size=4, generations=2, seed=17),
        objectives=[dict(metric="wetted_surface_m2", direction="min")],
        budget=dict(max_evaluations=2),
    )
    save(tmp_path / "spec.json", spec)
    run = tmp_path / "run"
    run_search(tmp_path / "spec.json", run)
    manifest = load_run_manifest(run)
    receipt = pull_checkpoint(run, tmp_path / "pull")
    native = dict(receipt, pull_dir="pull", spec_sha256=manifest.spec_hash, run_id=manifest.run_id)
    policy = dict(
        schema_version="1",
        campaign="native",
        metric="wetted_surface_m2",
        unit="m^2",
        direction="min",
        resolution=0.001,
        minimum_stages=2,
        window=1,
        evaluation_budget=2,
        at_budget="hold_missing",
        chains={"one": dict(owner="host", copies=[dict(owner="host", record=native)])},
    )
    path = tmp_path / "policy.json"
    save(path, policy)
    first = stop_campaign(path)
    assert first["decision"] == "stop_budget_partial"
    assert first["evaluated"] == 2
    assert len(first["chains"]["one"]["pending_keys"]) == 2
    assert first == stop_campaign(path)
    policy["chains"]["two"] = policy["chains"]["one"]
    save(path, policy)
    with pytest.raises(ValueError, match="two chain identities"):
        stop_campaign(path)


def test_interrupted_checkpoint_resumes_identical_pending_candidates(tmp_path):
    from kayakgen.search.active.runner import run_search
    from kayakgen.search.campaign_rehearsal_checkpoint import pull_checkpoint, restore_checkpoint
    from kayakgen.services.artifact_store import load_run_manifest

    class Interrupt:
        def candidate_completed(self, *, realized_evaluations, **kwargs):
            self.seen = realized_evaluations

        def checkpoint(self, **kwargs):
            pass

        def should_cancel(self):
            return self.seen >= 2

    spec = json.loads((EXAMPLES / "class_brief.json").read_bytes())["search"]
    spec.update(
        algorithm=dict(kind="nsga2", population_size=4, generations=2, seed=42),
        objectives=[dict(metric="wetted_surface_m2", direction="min")],
        budget=dict(max_evaluations=8),
    )
    path = tmp_path / "spec.json"
    save(path, spec)
    run = tmp_path / "run"
    run_search(path, run, progress_sink=Interrupt())
    manifest = load_run_manifest(run)
    receipt = pull_checkpoint(run, tmp_path / "pull")
    native = dict(receipt, pull_dir="pull", spec_sha256=manifest.spec_hash, run_id=manifest.run_id)
    old = dict(owner="first", record=native)
    policy = dict(
        schema_version="1",
        campaign="native",
        metric="wetted_surface_m2",
        unit="m^2",
        direction="min",
        resolution=0.001,
        minimum_stages=2,
        window=1,
        evaluation_budget=8,
        at_budget="hold_missing",
        chains={"one": dict(owner="first", copies=[old])},
    )
    policy_path = tmp_path / "policy.json"
    save(policy_path, policy)
    before = stop_campaign(policy_path)
    assert before["decision"] == "resume_or_reconcile"
    pending = before["chains"]["one"]["pending_keys"]
    run.rename(tmp_path / "interrupted")
    restore_checkpoint(tmp_path / "pull", run)
    resumed = run_search(path, run, resume=True)
    assert pending and all((run / "candidates" / f"{key}.record.json").exists() for key in pending)
    latest = dict(native)
    latest.update(pull_checkpoint(run, tmp_path / "pull"))
    policy["chains"]["one"].update(
        owner="restored", copies=[old, dict(owner="restored", record=latest)]
    )
    save(policy_path, policy)
    after = stop_campaign(policy_path)
    assert after["evaluated"] == resumed.search_metadata.realized_evaluations
    assert after["evaluated"] > before["evaluated"]
    assert after["decision"] not in {"resume_or_reconcile", "hold_ownership"}
