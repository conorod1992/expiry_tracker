"""Verify the candidate tree, then publish it or resume a metadata-only bump.

Only the publish command writes remote state. Release automation always calls
plan first and validates that tree with read-only permissions.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from set_release_version import ROOT, SEMVER, SPECS, current_version, set_release_version

FILES = tuple(spec.path for spec in SPECS)


def run(*args: str) -> str:
    """Let network and command errors stop the release instead of inferring absence."""
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE, text=True, cwd=ROOT
    ).stdout.strip()


def version_parts(version: str) -> tuple[int, ...]:
    if not SEMVER.fullmatch(version) or any(part != str(int(part)) for part in version.split(".")):
        raise ValueError("Use a canonical X.Y.Z release version")
    return tuple(map(int, version.split(".")))


def remote_state(target: str) -> tuple[str, str | None]:
    """Get main and the dereferenced tag, including annotated tags, in one read."""
    tag = f"refs/tags/v{target}"
    listing = run("git", "ls-remote", "origin", "refs/heads/main", tag, tag + "^{}")
    refs = {ref: sha for sha, ref in (line.split() for line in listing.splitlines())}
    return refs["refs/heads/main"], refs.get(tag + "^{}", refs.get(tag))


def verify_bump(target: str, latest: str) -> None:
    """Only resume the exact output produced by the version helper on the parent."""
    parents = run("git", "show", "-s", "--format=%P", "HEAD").split()
    if (
        len(parents) != 1
        or run("git", "show", "-s", "--format=%s", "HEAD") != f"chore: bump version to {target}"
    ):
        raise RuntimeError("The checked-out commit is not the expected version bump")
    parent = parents[0]
    changed = run("git", "diff", "--name-only", parent, "HEAD").splitlines()
    if set(changed) != set(FILES) or run("git", "diff", "--summary", parent, "HEAD"):
        raise RuntimeError("The release commit changed files or modes beyond version metadata")
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        for file in FILES:
            dest = directory / file
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = subprocess.check_output(["git", "show", f"{parent}:{file}"], cwd=ROOT)
            dest.write_bytes(data)
        if current_version(directory) != latest:
            raise RuntimeError("The release parent does not match the published version")
        set_release_version(target, directory)
        if any((directory / file).read_bytes() != (ROOT / file).read_bytes() for file in FILES):
            raise RuntimeError("The release commit contains additional changes")


def stage(target: str) -> str:
    """Compute a deterministic tree using the same metadata in every validation job."""
    version_parts(target)
    if current_version(ROOT) != target:
        set_release_version(target, ROOT)
    run("git", "add", "--", *FILES)
    run("git", "diff", "--cached", "--check")
    run("git", "diff", "--exit-code")
    return run("git", "write-tree")


def release_notes(target: str) -> tuple[str, ...]:
    """Use reviewed notes from the candidate when present, otherwise GitHub's summary."""
    path = f".github/releases/v{target}.md"
    file = ROOT / path
    if not file.exists() and not file.is_symlink():
        return ("--generate-notes",)
    # Do not publish a local file or a link outside the validated tree.
    run("git", "ls-files", "--error-unmatch", "--", path)
    if file.is_symlink() or not file.is_file() or not file.read_text(encoding="utf-8").strip():
        raise RuntimeError(f"Expected non-empty release notes in {path}")
    return ("--notes-file", path)


@dataclass(frozen=True)
class Plan:
    source: str
    tree: str
    resume: bool
    tagged: bool
    notes: tuple[str, ...]


def plan(target: str) -> Plan:
    requested = version_parts(target)
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("Release requires a clean checkout")
    head = run("git", "rev-parse", "HEAD")
    main, tag = remote_state(target)
    if main != head:
        raise RuntimeError("Main moved. Start a fresh release run.")
    current = current_version(ROOT)
    releases = f"repos/{os.environ['GITHUB_REPOSITORY']}/releases"
    latest = run("gh", "api", releases + "/latest", "--jq", ".tag_name")
    if not latest.startswith("v") or requested <= version_parts(latest[1:]):
        raise RuntimeError("Release must be newer than the latest published version")
    published = run("gh", "api", releases, "--paginate", "--jq", ".[].tag_name").splitlines()
    if f"v{target}" in published:
        raise RuntimeError("A release or draft for that version already exists")
    resume = current == target
    if tag and (not resume or tag != head):
        raise RuntimeError("Conflicting release tag")
    if resume:
        verify_bump(target, latest[1:])
    elif latest != f"v{current}" or requested <= version_parts(current):
        raise RuntimeError("Main must match the latest published version before a new bump")
    run("git", "merge-base", "--is-ancestor", latest, head)
    notes = release_notes(target)
    return Plan(head, stage(target), resume, tag is not None, notes)


def publish(target: str, expected_tree: str, expected_source: str) -> None:
    candidate = plan(target)
    if candidate.source != expected_source:
        raise RuntimeError("The main commit changed since validation. Run the release again.")
    if candidate.tree != expected_tree:
        raise RuntimeError("The candidate differs from the validated tree")
    if not candidate.resume:
        run("git", "commit", "-m", f"chore: bump version to {target}")
    head = run("git", "rev-parse", "HEAD")
    if run("git", "rev-parse", "HEAD^{tree}") != expected_tree:
        raise RuntimeError("The release commit does not match the validated tree")
    if remote_state(target) != (candidate.source, head if candidate.tagged else None):
        raise RuntimeError("Main or the release tag moved during publication")
    tag = f"v{target}"
    if not candidate.tagged:
        # Publish main and the exact tag together. Never force or rewrite a ref.
        run("git", "push", "--atomic", "origin", "HEAD:refs/heads/main", f"HEAD:refs/tags/{tag}")
    if remote_state(target) != (head, head):
        raise RuntimeError("Remote main and tag must both point at the validated release")
    run(
        "gh",
        "release",
        "create",
        tag,
        "--verify-tag",
        "--target",
        head,
        "--title",
        tag,
        *candidate.notes,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "check", "publish"])
    parser.add_argument("version")
    args = parser.parse_args()
    if args.command == "plan":
        candidate = plan(args.version)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"source={candidate.source}\ntree={candidate.tree}\n")
    elif args.command == "check":
        if stage(args.version) != os.environ["EXPECTED_TREE"]:
            raise RuntimeError("Refusing to validate a different release tree")
    else:
        publish(args.version, os.environ["EXPECTED_TREE"], os.environ["EXPECTED_SOURCE"])


if __name__ == "__main__":
    main()
