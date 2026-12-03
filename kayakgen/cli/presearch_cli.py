"""Public commands for pre-search decisions and replayable evidence."""

import json
from pathlib import Path
from typing import Callable

import typer

from kayakgen.eval.reference_registry import compare_references, inspect_reference
from kayakgen.search.class_brief import ClassBrief, compile_class_brief
from kayakgen.search.method_qualification import QualificationPacket, qualify_methods

presearch_app = typer.Typer(
    no_args_is_help=True, help="Compile a hull-class brief and replay comparative evidence."
)


def _emit(read: Callable[[], dict]) -> None:
    try:
        typer.echo(json.dumps(read(), indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@presearch_app.command("brief")
def brief_command(brief: Path):
    """Compile the decision sheet and any eligible search inputs."""
    _emit(
        lambda: compile_class_brief(ClassBrief.model_validate_json(brief.read_bytes())).model_dump(
            mode="json"
        )
    )


@presearch_app.command("reference")
def reference_command(registry: Path, reference_id: str, use: str = "describe"):
    """Inspect reference custody, or replay readings with --use compare."""
    _emit(lambda: inspect_reference(registry, reference_id, use=use))


@presearch_app.command("compare")
def compare_command(registry: Path, baseline: str, candidate: str, binding: str, pose: str):
    """Compare matched readings under a pinned baseline and pose."""
    _emit(
        lambda: compare_references(
            registry, baseline, candidate, expected_baseline_binding=binding, expected_pose=pose
        )
    )


@presearch_app.command("qualify")
def qualify_command(brief: Path, registry: Path, packet: Path):
    """Evaluate the control evidence for every active objective and gate."""
    _emit(
        lambda: qualify_methods(
            ClassBrief.model_validate_json(brief.read_bytes()),
            registry,
            QualificationPacket.model_validate_json(packet.read_bytes()),
        )
    )


@presearch_app.command("replay")
def replay_command(fixture: Path):
    """Recompute finalist verdicts from retained numerical evidence."""
    from kayakgen.search.finalist_replay import replay_finalists

    _emit(lambda: replay_finalists(fixture))


@presearch_app.command("historical")
def historical_command(directory: Path):
    """Replay the RFC 0092 benchmark and its historical method controls."""
    from kayakgen.search.finalist_replay import compare_fresh_pair, replay_finalists
    from kayakgen.search.geometry_controls import replay_geometry_controls
    from kayakgen.search.paired_cfd_controls import replay_paired_cfd
    from kayakgen.search.seakeeping_replay import replay_seakeeping

    def report():
        return {
            "finalists": replay_finalists(directory / "fixtures/finalists.json"),
            "fresh_pair": compare_fresh_pair(
                directory / "fixtures/finalists.json", directory / "fixtures/fresh_pair.json"
            ),
            "paired_cfd": replay_paired_cfd(directory / "paired-cfd/extract.json"),
            "seakeeping": replay_seakeeping(directory / "seakeeping/controls.json"),
            "geometry": replay_geometry_controls(directory / "geometry-controls/extract.json"),
        }

    _emit(report)


@presearch_app.command("price")
def price_command(
    brief: Path, registry: Path, qualification: Path, proposal: Path, rehearsal: Path | None = None
):
    """Price permitted trades against qualified measurements and a rehearsal."""
    from kayakgen.search.campaign_pricing import price_campaign

    _emit(lambda: price_campaign(brief, registry, qualification, proposal, rehearsal))


@presearch_app.command("rehearse")
def rehearse_command(spec: Path, profile: Path, out: Path):
    """Exercise a bounded search on the selected host and retain its checkpoints."""
    from kayakgen.search.campaign_rehearsal import rehearse

    _emit(lambda: rehearse(spec, profile, out))


@presearch_app.command("restore")
def restore_command(pull: Path, destination: Path):
    """Verify a durable rehearsal checkpoint and reconstruct it in a new directory."""
    from kayakgen.search.campaign_rehearsal import restore_checkpoint

    _emit(lambda: restore_checkpoint(pull, destination))


@presearch_app.command("stop")
def stop_command(policy: Path):
    """Apply the declared stopping rule to the expected search chains."""
    from kayakgen.search.campaign_finalists import stop_campaign

    _emit(lambda: stop_campaign(policy))


@presearch_app.command("verify-finalists")
def verify_command(contract: Path, stage: int = 2):
    """Replay a staged comparison using the contract's pinned evidence."""
    from kayakgen.search.campaign_finalists import verify_finalists

    _emit(lambda: verify_finalists(contract, stage=stage))
