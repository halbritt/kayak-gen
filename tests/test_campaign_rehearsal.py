import hashlib
import json
import shutil
from unittest import mock

import pytest

from kayakgen.search.active.runner import run_search
from kayakgen.search.campaign_rehearsal import (
    Profile,
    chain_health,
    device_holds,
    rehearse,
    restore_checkpoint,
)
from kayakgen.search.campaign_rehearsal_checkpoint import pull_checkpoint


def _inputs(directory, **changes):
    spec = {
        "name": "short local CPU benchmark",
        "base_hull": {"length_m": 4.5, "beam_oa_m": 0.55, "draft_m": 0.12},
        "search_space": {"beam_wl_m": {"kind": "uniform", "min": 0.46, "max": 0.53}},
        "algorithm": {"kind": "nsga2", "population_size": 2, "generations": 2, "seed": 23},
        "objectives": [{"metric": "displaced_mass_kg", "direction": "min"}],
        "evaluators": {"hydrostatic_stations": 21},
        "budget": {"max_evaluations": 4},
    }
    profile = {
        "backend": "cpu",
        "devices": ["cpu"],
        "seeds": [None],
        "evaluations_per_chain": 4,
        "baseline_timeout_seconds": 30,
        "progress_timeout_seconds": 15,
        "wall_seconds": 90,
        "reduced_hydrostatic_stations": 11,
    } | changes
    spec_path, profile_path = directory / "spec.json", directory / "profile.json"
    spec_path.write_text(json.dumps(spec))
    profile_path.write_text(json.dumps(profile))
    return spec_path, profile_path


def test_real_rehearsal_interrupted_pull_recovery_and_resume(tmp_path):
    spec_path, profile_path = _inputs(tmp_path)
    out = tmp_path / "rehearsal"
    report = rehearse(spec_path, profile_path, out)
    assert report["holds"] == []
    assert report["status"] == "go"
    assert report["completed_hulls"] == report["feasible_hulls"] == 4
    assert report["completed_hulls_per_hour"] == pytest.approx(4 * 3600 / report["elapsed_seconds"])
    chain = report["chains"][0]
    assert chain["chain_spec_sha256"] == report["search_spec_sha256"]
    assert (
        chain["baseline"]["hull_design_hash"]
        == chain["reduced_resolution_baseline"]["hull_design_hash"]
    )
    assert chain["baseline"]["values"]["displaced_mass_kg"] > 0
    assert [c["evaluations"] for c in chain["checkpoints"]] == [2, 4, 4]

    root = out / "chain-0"
    # Reconstruct the first accepted pull and interrupt a later transfer with two more evaluations.
    early = chain["checkpoints"][0]["snapshot_sha256"]
    interrupted = tmp_path / "interrupted-pull"
    restored_first = tmp_path / "first-state"
    receipt = restore_checkpoint(root / "pull", restored_first, snapshot_sha256=early)
    assert receipt["run_id"] == chain["run_id"]
    assert pull_checkpoint(restored_first, interrupted)["snapshot_sha256"] == early

    # A self-consistent receipt must still describe the restored native run.
    imported = root / "pull" / early
    wrong = json.loads((imported / "receipt.json").read_bytes())
    wrong["run_id"] = "another-run"
    altered = json.dumps(wrong).encode()
    digest = hashlib.sha256(altered).hexdigest()
    supplied = root / "pull" / digest
    shutil.copytree(imported, supplied)
    (supplied / "receipt.json").write_bytes(altered)
    with pytest.raises(ValueError, match="native run identity"):
        restore_checkpoint(root / "pull", tmp_path / "wrong", snapshot_sha256=digest)

    def interrupt_partial_copy(source, destination, **_):
        destination.mkdir()
        shutil.copyfile(source / "state.json", destination / "state.json")
        raise InterruptedError("transfer stopped after copying state")

    with mock.patch(
        "kayakgen.search.campaign_rehearsal_checkpoint.shutil.copytree",
        side_effect=interrupt_partial_copy,
    ):
        with pytest.raises(InterruptedError):
            pull_checkpoint(root / "run", interrupted)
    assert json.loads((interrupted / "latest.json").read_text()) == {"snapshot_sha256": early}
    recovered = tmp_path / "recovered"
    restore_checkpoint(interrupted, recovered)
    assert len(list((recovered / "candidates").glob("*.record.json"))) == 2
    # Historical directory still exists, so its native ownership protection must hold.
    with pytest.raises(ValueError, match="live or ambiguous location"):
        run_search(spec_path, recovered, resume=True)
    (root / "run").rename(root / "retired-original")
    resumed = run_search(spec_path, recovered, resume=True)
    assert resumed.completed_count == 4
    assert len(list((recovered / "candidates").glob("*.record.json"))) == 4
    expected = json.loads((root / "retired-original/run.json").read_text())
    assert set(resumed.final_frontier_keys) == set(expected["final_frontier_keys"])

    latest = chain["checkpoints"][-1]["snapshot_sha256"]
    (root / "pull" / latest / "run/state.json").write_text("{}")
    destination = tmp_path / "tampered"
    with pytest.raises(ValueError, match="inventory"):
        restore_checkpoint(root / "pull", destination)
    assert not destination.exists()


def test_detects_idle_device_and_explicit_smaller_allocation():
    assert device_holds(["gpu:0", "gpu:1"], ["gpu:1", "gpu:1"]) == ["idle requested device gpu:0"]
    assert device_holds(["gpu:1"], ["gpu:1"]) == []


def test_requested_gpu_profile_holds_before_cpu_fallback(tmp_path):
    spec_path, profile_path = _inputs(tmp_path, backend="gpu", devices=["gpu:0", "gpu:1"])
    report = rehearse(spec_path, profile_path, tmp_path / "held")
    assert report["status"] == "hold"
    assert "idle requested device gpu:1" in report["holds"]
    assert report["completed_hulls_per_hour"] is None
    assert not report["chains"]


def test_slow_baseline_health_and_real_stopped_worker(tmp_path):
    import subprocess
    from kayakgen.search import campaign_rehearsal

    spec_path, profile_path = _inputs(tmp_path)
    profile = Profile.model_validate_json(profile_path.read_bytes())
    assert chain_health(profile, phase="baseline", seconds_since_update=20, returncode=None) is None
    assert "exceeded" in chain_health(
        profile, phase="search", seconds_since_update=20, returncode=None
    )
    launch = subprocess.Popen

    def stop_our_worker(*args, **kwargs):
        proc = launch(*args, **kwargs)
        if "--worker" in args[0] and "kayakgen.search.campaign_rehearsal" in args[0]:
            proc.terminate()
        return proc

    with mock.patch.object(campaign_rehearsal.subprocess, "Popen", side_effect=stop_our_worker):
        result = rehearse(spec_path, profile_path, tmp_path / "stopped")
    assert result["status"] == "hold"
    assert any("chain stopped" in reason for reason in result["holds"])
    assert result["completed_hulls"] == 0
    assert result["completed_hulls_per_hour"] is None


@pytest.mark.parametrize(
    "profile",
    [{"seeds": [None, 23]}, {"wall_seconds": float("nan")}, {"reduced_hydrostatic_stations": 21}],
)
def test_invalid_or_duplicated_workload_is_rejected(tmp_path, profile):
    spec_path, profile_path = _inputs(tmp_path, **profile)
    with pytest.raises(ValueError):
        rehearse(spec_path, profile_path, tmp_path / "invalid")


def test_missing_baseline_measurement_holds_the_search(tmp_path):
    spec_path, profile_path = _inputs(tmp_path)
    spec = json.loads(spec_path.read_text())
    spec["constraints"] = [{"metric": "missing.floor", "min": 2}]
    spec_path.write_text(json.dumps(spec))
    report = rehearse(spec_path, profile_path, tmp_path / "unmeasured")
    assert report["status"] == "hold"
    assert any("missing.floor" in error and "baseline" in error for error in report["holds"])
    assert not report["chains"]
    assert report["completed_hulls_per_hour"] is None


def test_concurrent_seed_roster_measures_both_chains(tmp_path):
    spec_path, profile_path = _inputs(tmp_path, seeds=[23, 24], evaluations_per_chain=2)
    report = rehearse(spec_path, profile_path, tmp_path / "both")
    assert report["holds"] == []
    assert report["concurrency"] == 2
    assert [chain["seed"] for chain in report["chains"]] == [23, 24]
    assert report["completed_hulls"] == 4
    assert len({chain["run_id"] for chain in report["chains"]}) == 2
