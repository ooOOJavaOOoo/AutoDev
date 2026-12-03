"""Git helpers: checkpoint, scope inspection, reset, commit."""

from __future__ import annotations

import subprocess
from pathlib import Path

from autodev.tasks import STATE_DIR

# Files agents and test runners create that never count as a change.
NOISE = ("__pycache__/", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", f"{STATE_DIR}/")
NOISE_SUFFIX = (".pyc", ".pyo")


class GitError(RuntimeError):
    pass


def git(root: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def is_repo(root: Path) -> bool:
    return git(root, "rev-parse", "--is-inside-work-tree", check=False).strip() == "true"


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def current_branch(root: Path) -> str:
    return git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()


def create_branch(root: Path, name: str) -> None:
    git(root, "switch", "-c", name)


def _is_noise(path: str) -> bool:
    p = path.replace("\\", "/")
    return any(n in p or p.startswith(n) for n in NOISE) or p.endswith(NOISE_SUFFIX)


def changed_files(root: Path) -> list[str]:
    """Paths changed in the working tree vs HEAD (tracked and untracked), minus noise."""
    out = git(root, "status", "--porcelain", "-uall", "--no-renames")
    paths = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        if not _is_noise(path):
            paths.append(path.replace("\\", "/"))
    return sorted(set(paths))


def is_clean(root: Path) -> bool:
    return not changed_files(root)


def restore_paths(root: Path, checkpoint: str, paths: list[str]) -> None:
    """Undo changes to specific paths: restore tracked ones, delete new ones."""
    tracked = set(git(root, "ls-tree", "-r", "--name-only", checkpoint).splitlines())
    for p in paths:
        if p in tracked:
            git(root, "checkout", checkpoint, "--", p)
        else:
            f = root / p
            if f.is_file():
                f.unlink()


def reset_to(root: Path, checkpoint: str) -> None:
    """Discard everything since the checkpoint. Ignored files (incl. state) survive."""
    git(root, "reset", "--hard", checkpoint)
    git(root, "clean", "-fd", "-e", f"{STATE_DIR}/")


_ADD_EXCLUDES = (
    ":(exclude,glob)**/__pycache__/**",
    ":(exclude,glob)**/*.pyc",
    ":(exclude,glob)**/.pytest_cache/**",
    ":(exclude,glob)**/.mypy_cache/**",
    ":(exclude,glob)**/.ruff_cache/**",
)


def commit_all(root: Path, message: str) -> str:
    """Commit all non-noise changes. Hooks run; retried once for auto-fixing hooks."""
    for attempt in range(2):
        git(root, "add", "-A", "--", ".", *_ADD_EXCLUDES)
        try:
            git(root, "commit", "-q", "-m", message)
            return head(root)
        except GitError:
            if attempt == 1:
                raise
    raise AssertionError("unreachable")
