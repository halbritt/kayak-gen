"""Bounded target-host rehearsal using the native active search and its artifact ledger."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kayakgen.io.json import write_text_atomic
from kayakgen.model.hull import Hull
from kayakgen.search.active.constraints import evaluate_constraints
from kayakgen.search.active.runner import (
    SearchRunRecord,
    _make_sweep_spec_shim,
    _objective_value,
    _record_has_numerical_evidence,
    resolve_objectives,
    run_search,
    spec_hash,
)
from kayakgen.search.active.spec import SearchSpec, load_search_spec
from kayakgen.search.campaign_rehearsal_checkpoint import pull_checkpoint, restore_checkpoint
from kayakgen.search.sweep import _evaluate_candidate


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    backend: Literal["cpu", "gpu", "openfoam"]
    devices: list[str] = Field(min_length=1)
    # Null uses the source search's seed. Each chain is a separate live process.
    seeds: list[int | None] = Field(min_length=1)
    threads_per_chain: int = Field(default=1, ge=1)
    evaluations_per_chain: int = Field(ge=1)
    wall_seconds: float = Field(gt=0)
    baseline_timeout_seconds: float = Field(gt=0)
    progress_timeout_seconds: float = Field(gt=0)
    reduced_hydrostatic_stations: int | None = Field(default=None, ge=3)
    allocation_memory_bytes: int | None = Field(default=None, gt=0)
    lease_id: str | None = None
    lease_expires_at: datetime | None = None

    @model_validator(mode="after")
    def valid_allocation(self):
        if len(set(self.devices)) != len(self.devices) or any(not s.strip() for s in self.devices):
            raise ValueError("devices must be distinct nonblank names")
        if (self.lease_id is None) != (self.lease_expires_at is None):
            raise ValueError("lease ID and expiry must be supplied together")
        if self.lease_expires_at is not None and self.lease_expires_at.utcoffset() is None:
            raise ValueError("lease expiry needs a UTC offset")
        return self


def _save(path: Path, payload: dict) -> None:
    write_text_atomic(path, json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n")


def _digest(payload) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def workload_hash(spec_id: str, profile_id: str, runtime: dict, worker_sources: list[str]) -> str:
    """Identity used by the rehearsal producer and its pricing consumer."""
    return _digest(
        {
            "spec": spec_id,
            "profile": profile_id,
            "runtime": runtime,
            "worker_sources": worker_sources,
        }
    )


def chain_health(
    profile: Profile, *, phase: str, seconds_since_update: float, returncode: int | None
) -> str | None:
    if returncode is not None:
        if returncode != 0 or phase != "completed":
            return f"chain stopped in {phase} (exit {returncode})"
        return None
    limit = (
        profile.baseline_timeout_seconds
        if phase in ("startup", "baseline")
        else profile.progress_timeout_seconds
    )
    if seconds_since_update > limit:
        return f"{phase} exceeded progress allowance of {limit:g} s"
    return None


def device_holds(requested: list[str], observed_by_chain: list[str]) -> list[str]:
    holds = [
        f"idle requested device {device}" for device in requested if device not in observed_by_chain
    ]
    holds.extend(
        f"unexpected execution device {device}"
        for device in sorted(set(observed_by_chain) - set(requested))
    )
    return holds


class _Progress:
    def __init__(self, root: Path, limit: int):
        self.root = root
        self.limit = limit
        self.evaluations = 0
        self.last_pulled = 0
        self.pull_history = []
        self.pull_seconds = 0.0
        self.checkpoint_time = time.monotonic()
        self.update("baseline")

    def update(self, phase: str):
        _save(
            self.root / "health.json",
            {
                "phase": phase,
                "updated_monotonic": time.monotonic(),
                "evaluations": self.evaluations,
                "durable_evaluations": self.last_pulled,
                "observed_device": "cpu",
            },
        )

    def candidate_completed(self, *, realized_evaluations: int, **_):
        self.evaluations = realized_evaluations
        self.update("search")

    def checkpoint(self, *, realized_evaluations: int, **_):
        self.evaluations = realized_evaluations
        self.update("pull")
        started = time.monotonic()
        pointer = pull_checkpoint(self.root / "run", self.root / "pull")
        finished = time.monotonic()
        self.pull_seconds += finished - started
        self.pull_history.append(
            {
                **pointer,
                "evaluations": self.evaluations,
                "evaluations_since_previous": self.evaluations - self.last_pulled,
                "seconds_since_previous": finished - self.checkpoint_time,
                "pull_seconds": finished - started,
            }
        )
        self.checkpoint_time = finished
        self.last_pulled = self.evaluations
        self.update("search")

    def should_cancel(self) -> bool:
        return self.evaluations >= self.limit


def _baseline(spec: SearchSpec, out: Path) -> dict:
    """Use the very same evaluator and options the runner passes to each candidate."""
    hull = Hull.model_validate(spec.base_hull)
    (out / "candidates").mkdir(parents=True)
    started = time.monotonic()
    parameters = {}
    for name in spec.search_space:
        value = hull.model_dump(mode="json")
        for part in name.split("."):
            if not isinstance(value, dict) or part not in value:
                break
            value = value[part]
        else:
            parameters[name] = value
    result = _evaluate_candidate(
        hull=hull,
        spec=_make_sweep_spec_shim(spec),
        index=0,
        candidate_key="baseline",
        params=parameters,
        attempted=spec.base_hull,
        out=out,
    )
    values = {o.metric: _objective_value(result, o.metric) for o in resolve_objectives(spec)}
    violations = evaluate_constraints(result.summary, spec.constraints)
    missing = [key for key, value in values.items() if value is None]
    missing.extend(item.metric for item in violations if item.actual is None)
    if result.status != "complete" or missing:
        raise ValueError(f"baseline {result.status}; missing admissible measurements {missing}")
    return {
        "seconds": time.monotonic() - started,
        "hull_design_hash": hull.design_hash(),
        "values": values,
        "constraint_violations": [v.model_dump() for v in violations],
        "evaluator_versions": result.evaluator_versions,
        "evaluator_settings": result.evaluator_settings,
    }


def _run_chain(root: Path) -> None:
    profile = Profile.model_validate_json((root.parent / "profile.json").read_bytes())
    spec_path = root / "input.json"
    spec = load_search_spec(spec_path)
    progress = _Progress(root, profile.evaluations_per_chain)
    baseline = _baseline(spec, root / "baseline")
    reduced = None
    if profile.reduced_hydrostatic_stations is not None:
        options = spec.evaluators.model_copy(
            update={"hydrostatic_stations": profile.reduced_hydrostatic_stations}
        )
        reduced = _baseline(
            spec.model_copy(update={"evaluators": options}), root / "reduced-baseline"
        )
    comparison = None
    if reduced is not None:
        comparison = {
            "scope": "same baseline hull and load; reduced hydrostatic resolution",
            "reduced_minus_search_seconds": reduced["seconds"] - baseline["seconds"],
            "reduced_minus_search_values": {
                key: reduced["values"][key] - value for key, value in baseline["values"].items()
            },
        }
    progress.update("search")
    started = time.monotonic()
    progress.checkpoint_time = started
    run_search(spec_path, root / "run", progress_sink=progress)
    # The terminal callback includes the complete run.json and final candidate bindings.
    ledger = SearchRunRecord.model_validate_json((root / "run/run.json").read_bytes())
    search_seconds = time.monotonic() - started - progress.pull_seconds
    objectives = resolve_objectives(spec)
    feasible = [
        row.candidate_key
        for row in ledger.candidates
        if row.status == "complete"
        and _record_has_numerical_evidence(row, objectives)
        and all(_objective_value(row, o.metric) is not None for o in objectives)
    ]
    _save(
        root / "result.json",
        {
            "baseline": baseline,
            "reduced_resolution_baseline": reduced,
            "approximation_comparison": comparison,
            "executed_package_source_sha256": _loaded_source_digest(),
            "seed": spec.algorithm.seed,
            "chain_spec_sha256": spec_hash(spec),
            "run_id": json.loads((root / "run/_store/manifest.json").read_text())["run_id"],
            "method": spec.algorithm.kind,
            "observed_device": "cpu",
            "search_seconds_excluding_pull": search_seconds,
            "pull_seconds": progress.pull_seconds,
            "checkpoints": progress.pull_history,
            "termination_reason": ledger.search_metadata.termination_reason,
            "completed_hulls": ledger.completed_count + ledger.constraint_failed_count,
            "failed_hulls": ledger.failed_count,
            "feasible_hulls": len(feasible),
            "feasible_candidate_keys": feasible,
        },
    )
    progress.update("completed")


def _loaded_source_digest() -> str:
    """Bind the actual worker package modules, including lazy evaluator and algorithm imports."""
    package = Path(__file__).resolve().parents[1]
    sources = {}
    for module in tuple(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if name and name.endswith(".py"):
            path = Path(name).resolve()
            if path.is_relative_to(package):
                sources[path.relative_to(package).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return _digest(sources)


def _runtime() -> dict:
    from kayakgen import __version__

    dependencies = {
        name: importlib.metadata.version(name) for name in ("numpy", "numpy-stl", "pydantic")
    }
    memory_limit = Path("/sys/fs/cgroup/memory.max")
    memory = memory_limit.read_text().strip() if memory_limit.is_file() else ""
    return {
        "host": platform.node(),
        "machine": platform.machine(),
        "system": platform.platform(),
        "python": platform.python_version(),
        "kayakgen": __version__,
        "dependencies": dependencies,
        "cgroup_memory_limit_bytes": int(memory) if memory.isdigit() else None,
        "cpu_affinity": sorted(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity")
        else None,
    }


def _resident_bytes(pid: int) -> int | None:
    """Read one process RSS in bytes when Linux procfs exposes it."""
    try:
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    for line in lines:
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return None


def _watch(
    profile: Profile, chain_dirs: list[Path], deadline: float
) -> tuple[list[str], list[dict], int | None]:
    """Observe a real worker per seed; an exit or elapsed allowance yields a diagnosable hold."""
    running = []
    peak_rss = None
    holds = []
    states = []
    try:
        for root in chain_dirs:
            env = os.environ.copy()
            # Console scripts and callers in other directories must launch this same package.
            package_parent = str(Path(__file__).resolve().parents[2])
            env["PYTHONPATH"] = os.pathsep.join(
                filter(None, (package_parent, env.get("PYTHONPATH")))
            )
            # The rehearsal has its own index. Restored data retains native run location checks.
            env["KAYAKGEN_INDEX_DB"] = str(root / "index.sqlite")
            for key in (
                "OPENBLAS_NUM_THREADS",
                "MKL_NUM_THREADS",
                "OMP_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS",
                "NUMEXPR_NUM_THREADS",
                "BLIS_NUM_THREADS",
            ):
                env[key] = str(profile.threads_per_chain)
            with (root / "worker.log").open("w") as log:
                try:
                    process = subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "kayakgen.search.campaign_rehearsal",
                            "--worker",
                            str(root),
                        ],
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                except OSError as exc:
                    holds.append(f"{root.name}: cannot launch worker ({exc})")
                    break
            running.append((root, process, time.monotonic()))
        while True:
            states = []
            rss_samples = []
            finished = True
            for root, process, started in running:
                code = process.poll()
                finished &= code is not None
                if code is None:
                    rss = _resident_bytes(process.pid)
                    if rss is not None:
                        rss_samples.append(rss)
                path = root / "health.json"
                state = (
                    json.loads(path.read_text())
                    if path.exists()
                    else {
                        "phase": "startup",
                        "updated_monotonic": started,
                        "evaluations": 0,
                        "durable_evaluations": 0,
                    }
                )
                error = chain_health(
                    profile,
                    phase=state["phase"],
                    returncode=code,
                    seconds_since_update=time.monotonic() - state["updated_monotonic"],
                )
                if error:
                    failure = root / "failure.json"
                    reason = (
                        json.loads(failure.read_text())["error"]
                        if failure.exists()
                        else "see worker.log"
                    )
                    holds.append(f"{root.name}: {error} ({reason})")
                states.append(state)
            if rss_samples:
                peak_rss = max(peak_rss or 0, sum(rss_samples))
                if profile.allocation_memory_bytes and peak_rss > profile.allocation_memory_bytes:
                    holds.append("worker RSS exceeded declared allocation")
            if time.monotonic() >= deadline:
                holds.append("rehearsal wall or lease deadline expired")
            if finished or holds:
                break
            time.sleep(0.05)
    finally:
        for _, process, _ in running:
            if process.poll() is None:
                process.terminate()
        for _, process, _ in running:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    return holds, states, peak_rss


def rehearse(spec_path: Path, profile_path: Path, out: Path) -> dict:
    spec = load_search_spec(spec_path)
    profile = Profile.model_validate_json(profile_path.read_bytes())
    seeds = [spec.algorithm.seed if seed is None else seed for seed in profile.seeds]
    if len(set(seeds)) != len(seeds):
        raise ValueError("each chain must have a distinct effective seed")
    if (
        profile.reduced_hydrostatic_stations is not None
        and profile.reduced_hydrostatic_stations >= spec.evaluators.hydrostatic_stations
    ):
        raise ValueError(
            "reduced hydrostatic station count must be smaller than the search setting"
        )
    out.mkdir(parents=True, exist_ok=False)
    profile_data = profile.model_dump(mode="json")
    _save(out / "profile.json", profile_data)
    spec_id = spec_hash(spec)
    runtime = _runtime()
    profile_id = _digest(profile_data)
    holds = []
    if profile.backend != "cpu":
        holds.append(
            f"active search uses the CPU evaluator; requested {profile.backend} has no runner adapter"
        )
    if profile.devices != ["cpu"]:
        holds.extend(device_holds(profile.devices, []))
    deadline_seconds = profile.wall_seconds
    if profile.lease_expires_at is not None:
        lease_seconds = (profile.lease_expires_at - datetime.now(timezone.utc)).total_seconds()
        deadline_seconds = min(deadline_seconds, lease_seconds)
        if deadline_seconds <= 0:
            holds.append("lease expired")
    started = time.monotonic()
    states = []
    peak_rss = None
    chain_dirs = []
    if not holds:
        for index, seed in enumerate(seeds):
            root = out / f"chain-{index}"
            root.mkdir()
            algorithm = spec.algorithm.model_copy(update={"seed": seed})
            _save(
                root / "input.json",
                spec.model_copy(update={"algorithm": algorithm}).model_dump(mode="json"),
            )
            chain_dirs.append(root)
        errors, states, peak_rss = _watch(profile, chain_dirs, started + deadline_seconds)
        holds.extend(errors)
    elapsed = time.monotonic() - started
    chains = []
    for root in chain_dirs:
        if (root / "result.json").exists():
            item = json.loads((root / "result.json").read_text())
            chains.append(item)
            if item["failed_hulls"]:
                holds.append(f"{root.name}: {item['failed_hulls']} evaluator failures")
            if item["completed_hulls"] < profile.evaluations_per_chain:
                holds.append(
                    f"{root.name}: completed {item['completed_hulls']} of "
                    f"{profile.evaluations_per_chain} requested trials"
                )
    if chain_dirs:
        holds.extend(device_holds(profile.devices, [c["observed_device"] for c in chains]))
    completed = sum(c["completed_hulls"] for c in chains)
    feasible = sum(c["feasible_hulls"] for c in chains)
    report = {
        "schema": "kayakgen.campaign-rehearsal/1",
        "status": "hold" if holds else "go",
        "holds": holds,
        "search_spec_sha256": spec_id,
        "profile_sha256": profile_id,
        "workload_sha256": workload_hash(
            spec_id, profile_id, runtime, [c["executed_package_source_sha256"] for c in chains]
        ),
        "profile": profile_data,
        "runtime": runtime,
        "backend": profile.backend,
        "concurrency": len(seeds),
        "elapsed_seconds": elapsed,
        "completed_hulls": completed,
        "feasible_hulls": feasible,
        "completed_hulls_per_hour": 3600 * completed / elapsed if not holds else None,
        "feasible_hulls_per_hour": 3600 * feasible / elapsed if not holds else None,
        "chains": chains,
        "last_worker_observations": states,
        "peak_concurrent_worker_rss_bytes": peak_rss,
        "last_observed_evaluations_since_pull": [
            state["evaluations"] - state["durable_evaluations"] for state in states
        ],
    }
    _save(out / "campaign_rehearsal.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    report = rehearse(args.spec, args.profile, args.out)
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["status"] == "go" else 1


__all__ = ["rehearse", "restore_checkpoint"]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        work = Path(sys.argv[2])
        try:
            _run_chain(work)
        except (OSError, ValueError, RuntimeError) as exc:
            _save(work / "failure.json", {"error": str(exc)})
            raise
    else:
        sys.exit(main())
