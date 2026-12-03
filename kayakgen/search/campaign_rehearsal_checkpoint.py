"""Publish and recover a quiescent active-search ledger as one checked snapshot."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from kayakgen.io.json import write_text_atomic
from kayakgen.search.active.runner import _RunnerState, _candidate_key, spec_hash
from kayakgen.search.active.spec import load_search_spec
from kayakgen.services.artifact_store import RunManifest, load_run_manifest


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(root: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"unsupported checkpoint member {path.relative_to(root)}")
        if path.is_file():
            hashes[path.relative_to(root).as_posix()] = _hash(path)
    return hashes


def _check_ledger(root: Path, hashes: dict[str, str]) -> RunManifest:
    manifest = load_run_manifest(root)
    if manifest is None or manifest.kind != "search" or not manifest.provenance_complete:
        raise ValueError("missing complete native search manifest")
    spec = load_search_spec(root / "spec.json")
    if spec_hash(spec) != manifest.spec_hash:
        raise ValueError("checkpoint spec differs from runner manifest")
    if "state.json" not in hashes:
        raise ValueError("checkpoint has no runner state")
    state = _RunnerState.model_validate_json((root / "state.json").read_bytes())
    if state.seed != spec.algorithm.seed:
        raise ValueError("checkpoint seed differs from its search spec")
    if any(
        _candidate_key(manifest.spec_hash, entry.genome) != entry.candidate_key
        for entry in state.pending_queue
    ):
        raise ValueError("checkpoint pending candidate differs from its search spec")
    for member, ref in manifest.artifacts.items():
        if hashes.get(member) != ref.artifact_hash:
            raise ValueError(f"checkpoint member differs from runner manifest: {member}")

    return manifest


def _separate(source: Path, destination: Path) -> None:
    source, destination = source.resolve(), destination.resolve()
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("source and destination must be separate trees")


def pull_checkpoint(run_dir: Path, pull_dir: Path) -> dict:
    """Call with a paused writer. The previous pointer survives an interrupted copy."""
    _separate(run_dir, pull_dir)
    pull_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=pull_dir, prefix=".pull-") as temporary:
        stage = Path(temporary)
        before = _inventory(run_dir)
        _check_ledger(run_dir, before)
        # Preserve symlinks as symlinks until the inventory check rejects them.
        shutil.copytree(run_dir, stage / "run", symlinks=True)
        if _inventory(stage / "run") != before:
            raise ValueError("ledger changed during pull")
        run_manifest = _check_ledger(stage / "run", before)
        receipt = {
            "schema": "kayakgen.campaign-pull/1",
            "run_id": run_manifest.run_id,
            "spec_sha256": run_manifest.spec_hash,
            "files": before,
        }
        receipt_path = stage / "receipt.json"
        receipt_path.write_text(json.dumps(receipt, sort_keys=True, allow_nan=False))
        digest = _hash(receipt_path)
        final = pull_dir / digest
        if final.exists():
            verified_snapshot(pull_dir, digest)
        else:
            # TemporaryDirectory only removes its original name after rename.
            os.rename(stage, final)
        pointer = {"snapshot_sha256": digest}
        write_text_atomic(pull_dir / "latest.json", json.dumps(pointer, sort_keys=True))
    return pointer


def verified_snapshot(pull_dir: Path, digest: str) -> tuple[Path, dict]:
    """Read a specific immutable snapshot, verifying its complete file inventory and native ledger."""
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("invalid checkpoint digest")
    snapshot = pull_dir / digest
    receipt_path = snapshot / "receipt.json"
    if snapshot.is_symlink() or receipt_path.is_symlink() or _hash(receipt_path) != digest:
        raise ValueError("checkpoint receipt digest mismatch")
    receipt = json.loads(receipt_path.read_text())
    run_dir = snapshot / "run"
    if (
        not isinstance(receipt, dict)
        or run_dir.is_symlink()
        or receipt.get("schema") != "kayakgen.campaign-pull/1"
        or _inventory(run_dir) != receipt.get("files")
    ):
        raise ValueError("checkpoint file inventory differs")
    manifest = _check_ledger(run_dir, receipt["files"])
    if (manifest.run_id, manifest.spec_hash) != (receipt.get("run_id"), receipt.get("spec_sha256")):
        raise ValueError("checkpoint receipt differs from native run identity")
    return run_dir, receipt


def restore_checkpoint(
    pull_dir: Path, destination: Path, *, snapshot_sha256: str | None = None
) -> dict:
    """Restore to a fresh tree. The native runner retains ownership checks on resume."""
    _separate(pull_dir, destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError("restore destination already exists")
    digest = snapshot_sha256
    if digest is None:
        pointer = json.loads((pull_dir / "latest.json").read_text())
        digest = pointer.get("snapshot_sha256") if isinstance(pointer, dict) else None
    run_dir, receipt = verified_snapshot(pull_dir, digest)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".restore-") as temporary:
        stage = Path(temporary) / "run"
        shutil.copytree(run_dir, stage, symlinks=True)
        if _inventory(stage) != receipt["files"]:
            raise ValueError("restored files failed verification")
        stage.rename(destination)
    return {
        "snapshot_sha256": digest,
        "run_id": receipt["run_id"],
        "spec_sha256": receipt["spec_sha256"],
        "file_count": len(receipt["files"]),
    }
