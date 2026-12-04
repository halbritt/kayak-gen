"""Digital construction and staged hull release commands."""

import json
from pathlib import Path

import typer

from kayakgen.io.json import load_hull

hull_release = typer.Typer(
    no_args_is_help=True, help="Stage and verify a local hull design release."
)


def emit(action):
    try:
        typer.echo(json.dumps(action(), indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


def female_tool(hull: Path, profile: Path, out: Path):
    """Build and independently inspect a female tool from a finished design."""
    from kayakgen.services.female_tool import build_female_tool

    emit(lambda: build_female_tool(load_hull(hull), profile, out))


def laminate(hull: Path, profile: Path, out: Path, tool_manifest: Path | None = None):
    """Compute installed laminate, fit, loading and manufacturing evidence."""
    from kayakgen.services.laminate import build_laminate

    emit(lambda: build_laminate(load_hull(hull), profile, out, tool_manifest=tool_manifest))


@hull_release.command("stage")
def stage(spec: Path, out: Path):
    """Generate the selected profile and stage a checked immutable hull release."""
    from kayakgen.services.hull_release import stage_hull_release

    emit(lambda: stage_hull_release(spec, out))


@hull_release.command("verify")
def verify(out: Path):
    """Verify the selected release and its payload against the manifest."""
    from kayakgen.services.hull_release import verify_hull_release

    emit(lambda: verify_hull_release(out))


@hull_release.command("compare")
def compare(reference: Path, candidate: Path):
    """Compare directory, ZIP or tar payloads, including CAD writer differences."""
    from kayakgen.services.release_comparison import compare_release_payloads

    emit(lambda: compare_release_payloads(reference, candidate))
