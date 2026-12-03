"""Exercise the installed hook on the ref being pushed, including non-HEAD refs."""
from pathlib import Path
import subprocess


def test_pre_push_checks_branch_diff_without_an_application_install(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    remote = tmp_path / "remote.git"

    def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(checkout), *args],
            capture_output=True, text=True, check=check,
        )

    subprocess.run(["git", "init", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-b", "main", str(checkout)], check=True)
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.invalid")
    git("config", "commit.gpgSign", "false")
    git("config", "core.hooksPath", ".git/hooks")
    git("remote", "add", "origin", str(remote))
    installer = Path(__file__).resolve().parents[1] / "scripts" / "install-hooks.sh"
    subprocess.run([str(installer)], cwd=checkout, check=True)

    document = checkout / "README.md"
    document.write_text("Accepted plan\n")
    git("add", "README.md")
    git("commit", "-m", "Document the plan")
    git("push", "origin", "main")  # new remote, no tracking base
    git("switch", "-c", "review")
    document.write_text("Accepted plan   \n")
    git("commit", "-am", "Whitespace defect")
    git("switch", "main")

    for destination in ("review", "main"):
        result = git("push", "origin", f"review:{destination}", check=False)
        assert result.returncode != 0
        assert "trailing whitespace" in result.stdout + result.stderr

    git("push", "origin", "main:review")
    git("push", "origin", "--delete", "review")
