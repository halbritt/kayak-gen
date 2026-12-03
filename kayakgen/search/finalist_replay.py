"""Rejudge the 10.9 finalists from paired force readings. All deltas are hull minus baseline."""

import hashlib
import json
import math
from pathlib import Path
from statistics import stdev


# The byte digest pins the immutable extraction. The extractor also verifies the hull
# identities and the independently retained source readings before emitting it.
HISTORICAL_FIXTURE_SHA256 = "b68f969345a0fedc2ebb21205399230ef95706e91cec8b84d8f55fc5e7ce8c17"
WAVE_METHODS = ("wide_box_N", "close_box_N", "wave_cut_N")


def wave_interval(primary, secondary, friction_change):
    """Difference the three wave readings before combining their spread and grid change."""
    methods = [primary[key] for key in WAVE_METHODS]
    wave = sum(methods) / len(methods)
    second_wave = sum(secondary[key] for key in WAVE_METHODS) / len(methods)
    spread = (max(methods) - min(methods)) / 2
    grid = abs(wave - second_wave)
    error = math.hypot(spread, grid)
    credit = max(0.0, friction_change)
    net = wave + credit
    return {
        "wave_N": wave,
        "second_grid_wave_N": second_wave,
        "method_half_range_N": spread,
        "grid_change_N": grid,
        "error_N": error,
        "friction_change_N": friction_change,
        "credited_friction_N": credit,
        "net_N": net,
        "lower_N": net - error,
        "upper_N": net + error,
    }


def _order(rows):
    return sorted(
        rows,
        key=lambda name: (
            not rows[name]["clears_bar"],
            rows[name]["worst_gain_N"],
            rows[name]["input_order"],
        ),
    )


def _v18(data, include_level):
    bar = data["bar"]
    grids = [bar["value_grid"], bar["second_grid"]]
    observations = data["observations_N"]
    poses = (bar["pose"], "level") if include_level else (bar["pose"],)
    gain, no_loss = [data["speeds_kn"].index(bar[k]) for k in ("gain_speed_kn", "no_loss_speed_kn")]
    rows = {}
    for name, hull in data["candidates"].items():
        results = {}
        for pose in poses:
            at_speeds = []
            for i, speed in enumerate(data["speeds_kn"]):
                readings = {
                    grid: {
                        k: observations[name][pose][grid][k][i]
                        - observations["baseline"][pose][grid][k][i]
                        for k in (*WAVE_METHODS, "pressure_N")
                    }
                    for grid in grids
                }
                interval = wave_interval(
                    readings[grids[0]], readings[grids[1]], hull["friction_change_N"][i]
                )
                at_speeds.append({"speed_kn": speed, "paired_readings_N": readings, **interval})
            results[pose] = at_speeds
        run = results[bar["pose"]]
        worst = run[gain]["upper_N"]
        rows[name] = {
            "design_hash": hull["design_hash"],
            "hull_sha256": hull["hull_sha256"],
            "ledger_speed_gain_kn": hull["ledger_speed_gain_kn"],
            "input_order": hull["input_order"],
            "poses": results,
            "running_pose": hull["running_pose"],
            "worst_gain_N": worst,
            "margin_to_gain_bar_N": -bar["drag_bar_N"] - worst,
            "clears_bar": worst < -bar["drag_bar_N"] and run[no_loss]["upper_N"] <= 0.0,
        }
    return rows


def _v16(data):
    bar = data["bar"]
    raw = data["observations_N"]
    gain, no_loss = [data["speeds_kn"].index(bar[k]) for k in ("gain_speed_kn", "no_loss_speed_kn")]
    rows = {}
    for name, hull in data["candidates"].items():
        families = {}
        for family, grids in data["families"].items():
            by_pose = {}
            for pose in bar["poses"]:
                values = []
                for i, speed in enumerate(data["speeds_kn"]):
                    paired = {g: raw[name][pose][g][i] - raw["baseline"][pose][g][i] for g in grids}
                    mean = sum(paired.values()) / len(grids)
                    friction = hull["friction_change_N"][i]
                    values.append(
                        {
                            "speed_kn": speed,
                            "paired_pressure_N": paired,
                            "wave_N": mean,
                            "sample_sd_N": stdev(paired.values()),
                            "friction_change_N": friction,
                            "historical_net_N": mean + friction,
                            "debit_only_net_N": mean + max(0.0, friction),
                        }
                    )
                by_pose[pose] = values
            families[family] = by_pose
        rows[name] = {
            "design_hash": hull["design_hash"],
            "hull_sha256": hull["hull_sha256"],
            "input_order": hull["input_order"],
            "families": families,
        }
        gates = [families[f][pose] for f in bar["families"] for pose in bar["poses"]]
        for mode in ("historical", "debit_only"):
            net = f"{mode}_net_N"
            worst = max(readings[gain][net] for readings in gates)
            clears = worst < -bar["drag_bar_N"] and all(
                readings[no_loss][net]
                <= bar["no_loss_scatter_factor"] * readings[no_loss]["sample_sd_N"]
                for readings in gates
            )
            rows[name][mode] = {
                "input_order": hull["input_order"],
                "worst_gain_N": worst,
                "clears_bar": clears,
            }
    return rows


def _twin(data):
    obs = data["filled_twin"]
    hulls = obs["hulls"]
    rows = []
    for name, reference in (
        ("winner", "baseline"),
        ("Wfill100", "baseline"),
        ("Wfill100", "winner"),
    ):
        hull, base = hulls[name], hulls[reference]
        for i, speed in enumerate(data["speeds_kn"]):
            pressure = [hull["pressure_N"][g][i] - base["pressure_N"][g][i] for g in obs["family"]]
            friction = hull["friction_by_position_N"][i] - base["friction_by_position_N"][i]
            split = {
                k: hull["friction_split_N"][str(speed)][k] - base["friction_split_N"][str(speed)][k]
                for k in ("area", "length", "position")
            }
            if not math.isclose(sum(split.values()), friction, abs_tol=1e-12):
                raise ValueError("friction decomposition does not sum to the paired friction force")
            wave = sum(pressure) / len(pressure)
            rows.append(
                {
                    "candidate": name,
                    "reference": reference,
                    "speed_kn": speed,
                    "wave_N": wave,
                    "sample_sd_N": stdev(pressure),
                    "friction_change_N": friction,
                    "friction_components_N": split,
                    "historical_net_N": wave + friction,
                    "debit_only_net_N": wave + max(0.0, friction),
                }
            )
    return {
        "pose": "level",
        "grids": obs["family"],
        "hulls": {k: v["file_sha256"] for k, v in hulls.items()},
        "comparisons": rows,
    }


def _floors(hydro):
    rows = {}
    for metric in ("GM_cm", "GZ20_mm"):
        value, floor, tolerance = hydro[metric]
        margin = value - floor
        rows[metric] = {
            "value": value,
            "floor": floor,
            "signed_margin": margin,
            "tolerance": tolerance,
            "strict_floor_met": margin >= 0,
            "historical_tolerance_met": margin >= -tolerance,
            "measurement_uncertainty": None,
        }
    return {
        "candidate": hydro["candidate"],
        "reference": hydro["reference"],
        "load_lb": hydro["load_lb"],
        "metrics": rows,
    }


def _context(data):
    return {
        k: data[k]
        for k in (
            "load_lb",
            "speeds_kn",
            "baseline_hash",
            "baseline_hull_sha256",
            "baseline_running_pose",
            "bar",
            "grids",
            "versions",
            "backends_by_grid",
        )
    }


def _read(path, expected_sha256):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError("historical observation fixture digest mismatch")
    data = json.loads(raw)
    if data["schema"] != 1:
        raise ValueError("unsupported historical observation schema")
    for stage in ("v16", "v18"):
        group = data[stage]
        if set(group["observations_N"]) != set(group["candidates"]) | {"baseline"}:
            raise ValueError(f"{stage} force observations and candidate identities differ")
    return digest, data


def replay_finalists(path: Path, *, expected_sha256: str = HISTORICAL_FIXTURE_SHA256) -> dict:
    """Calculate historical and debit-only results without fitting parameters or running a solver."""
    try:
        digest, data = _read(Path(path), expected_sha256)
        older, newer = data["v16"], data["v18"]
        v16 = _v16(older)
        v18 = _v18(newer, include_level=True)
        with_level = _order(v18)
        without_level = _order(_v18(newer, include_level=False))
        elapsed = newer["elapsed_solver_seconds"]
        level_seconds = sum(elapsed["level"])
        result = {
            "input_sha256": digest,
            "source_sha256": data["sources_sha256"],
            "v16": {
                **_context(older),
                "candidates": v16,
                "rankings": {
                    mode: _order({n: r[mode] for n, r in v16.items()})
                    for mode in ("historical", "debit_only")
                },
                "filled_twin": _twin(older),
            },
            "v18": {
                **_context(newer),
                "candidates": v18,
                "ranking": with_level,
                "ledger_ranking": sorted(v18, key=lambda n: (-v18[n]["ledger_speed_gain_kn"], n)),
                "cleared": [name for name in with_level if v18[name]["clears_bar"]],
                "level_diagnostic": {
                    "without_level_ranking": without_level,
                    "changed_positions": [
                        name for i, name in enumerate(with_level) if without_level[i] != name
                    ],
                    "level_solves": len(elapsed["level"]),
                    "recorded_level_solver_seconds": level_seconds,
                    "recorded_all_solver_seconds": sum(sum(v) for v in elapsed.values()),
                },
                "hydrostatics": _floors(newer["hydrostatics"]),
            },
        }
        json.dumps(result, allow_nan=False)
        return result
    except (KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
        raise ValueError(f"incomplete finalist evidence: {exc}") from exc


def compare_fresh_pair(path: Path, fresh_path: Path) -> dict:
    """Compare new raw solves at the archived running pose to the same GPU cases."""
    _, source = _read(Path(path), HISTORICAL_FIXTURE_SHA256)
    fresh_bytes = Path(fresh_path).read_bytes()
    record = json.loads(fresh_bytes)
    data = source["v18"]
    if (
        record["solver_sha256"] != data["versions"]["panel_solver_sha256"]
        or record["load_lb"] != data["load_lb"]
    ):
        raise ValueError("fresh solver or load differs from the archived pair")
    source_key = f"kayak-10-9@{record['boat_commit']}/rsi/gates.py"
    if source_key not in source["sources_sha256"]:
        raise ValueError("fresh solver checkout differs from the historical replay checkout")
    speed = record["speed_kn"]
    if speed != data["bar"]["gain_speed_kn"]:
        raise ValueError("fresh pair is outside the recorded gain-speed comparison")
    idx = data["speeds_kn"].index(speed)
    names = set(record["rows"])
    if len(names) != 2 or "baseline" not in names:
        raise ValueError("fresh pair requires baseline and one candidate")
    (other,) = names - {"baseline"}
    if other not in data["candidates"]:
        raise ValueError("fresh candidate is absent from the source campaign")
    differences = {}
    pairs = {}
    max_error = 0.0
    for name in ("baseline", other):
        row = record["rows"][name]
        if name == "baseline":
            sha, pose = data["baseline_hull_sha256"], data["baseline_running_pose"][idx]
        else:
            candidate = data["candidates"][name]
            sha, pose = candidate["hull_sha256"], candidate["running_pose"][idx]
        if row["hull_sha256"] != sha or any(row[k] != pose[k] for k in ("trim_rad", "sinkage_m")):
            raise ValueError(f"fresh {name} hull or running pose differs from the source")
        differences[name] = {}
        if set(row["grids"]) != set(data["grids"]):
            raise ValueError("incomplete fresh grid pair")
        for grid, readings in row["grids"].items():
            if set(readings) != set((*WAVE_METHODS, "pressure_N")):
                raise ValueError("incomplete fresh pressure or wave-field readings")
            archived = data["observations_N"][name]["running"][grid]
            diff = {k: v - archived[k][idx] for k, v in readings.items()}
            if not all(math.isfinite(x) for x in diff.values()):
                raise ValueError("non-finite fresh force")
            differences[name][grid] = diff
            max_error = max(max_error, *(abs(v) for v in diff.values()))
    for grid in data["grids"]:
        base = record["rows"]["baseline"]["grids"][grid]
        hull = record["rows"][other]["grids"][grid]
        pairs[grid] = {k: hull[k] - v for k, v in base.items()}
    bar = data["bar"]
    interval = wave_interval(
        pairs[bar["value_grid"]],
        pairs[bar["second_grid"]],
        data["candidates"][other]["friction_change_N"][idx],
    )
    archive = _v18(data, include_level=False)[other]["poses"]["running"][idx]
    return {
        "fresh_sha256": hashlib.sha256(fresh_bytes).hexdigest(),
        "backend": record["backend"],
        "archived_backends": data["backends_by_grid"],
        "solver_sha256": record["solver_sha256"],
        "boat_commit": record["boat_commit"],
        "candidate": other,
        "speed_kn": speed,
        "load_lb": record["load_lb"],
        "pose": record["pose"],
        "force_differences_N": differences,
        "max_abs_force_difference_N": max_error,
        "fresh": interval,
        "archived": archive,
        "upper_difference_N": interval["upper_N"] - archive["upper_N"],
    }
