"""Verify release recovery with a throwaway Git history and simulated remote CLI results."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def repo(tmp_path, monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.setenv("GITHUB_REPOSITORY", "test/example")
    import release
    from set_release_version import set_release_version

    for file in release.FILES:
        dest = tmp_path / file
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((release.ROOT / file).read_bytes())
    monkeypatch.setattr(release, "ROOT", tmp_path)
    local = release.run
    local("git", "init", "-b", "main")
    local("git", "config", "user.name", "Test")
    local("git", "config", "user.email", "fixture@example.invalid")
    set_release_version("1.0.0", tmp_path)
    local("git", "add", ".")
    local("git", "commit", "-m", "Previous release")
    local("git", "tag", "v1.0.0")
    (tmp_path / "feature").write_text("feature", encoding="utf-8")
    local("git", "add", "feature")
    local("git", "commit", "-m", "New feature")
    state = SimpleNamespace(
        module=release,
        head=local("git", "rev-parse", "HEAD"),
        tag=None,
        published="",
        pushes=0,
        releases=0,
        fail=False,
    )

    def run(*cmd):
        if cmd[:2] == ("git", "ls-remote"):
            return f"{state.head}\trefs/heads/main" + (
                f"\n{state.tag}\trefs/tags/v1.1.0" if state.tag else ""
            )
        if cmd[:2] == ("gh", "api"):
            return "v1.0.0" if cmd[2].endswith("/latest") else state.published
        if cmd[:2] == ("git", "push"):
            assert cmd == (
                "git",
                "push",
                "--atomic",
                "origin",
                "HEAD:refs/heads/main",
                "HEAD:refs/tags/v1.1.0",
            )
            state.pushes += 1
            state.head = state.tag = local("git", "rev-parse", "HEAD")
            return ""
        if cmd[:3] == ("gh", "release", "create"):
            assert (
                "--verify-tag" in cmd and state.tag == state.head == cmd[cmd.index("--target") + 1]
            )
            state.notes = cmd[cmd.index("--title") + 2 :]
            state.releases += 1
            if state.fail:
                raise subprocess.CalledProcessError(1, cmd)
            return ""
        assert cmd[0] == "git" and cmd[1] not in {"push", "fetch", "pull"}
        return local(*cmd)

    monkeypatch.setattr(release, "run", run)
    return state


def bump(repo, message="chore: bump version to 1.1.0"):
    module = repo.module
    module.stage("1.1.0")
    module.run("git", "commit", "-m", message)
    repo.head = module.run("git", "rev-parse", "HEAD")
    return module.run("git", "rev-parse", "HEAD^{tree}")


def test_failed_publication_resumes_without_another_bump_or_tag(repo):
    module = repo.module
    # Stage in the same fixture, then reproduce a fresh checkout for publication.
    tree = module.plan("1.1.0").tree
    module.run("git", "restore", "--staged", "--worktree", "--", *module.FILES)
    repo.fail = True
    with pytest.raises(subprocess.CalledProcessError):
        module.publish("1.1.0", tree, repo.head)
    head = repo.head
    assert repo.tag == head
    repo.fail = False
    module.publish("1.1.0", tree, repo.head)
    assert repo.head == head and repo.pushes == 1 and repo.releases == 2
    assert repo.notes == ("--generate-notes",)


def test_publishes_reviewed_notes_for_the_requested_version(repo):
    module = repo.module
    path = ".github/releases/v1.1.0.md"
    file = module.ROOT / path
    file.parent.mkdir(parents=True)
    file.write_text("## Upgrade and setup\n", encoding="utf-8")
    module.run("git", "add", path)
    module.run("git", "commit", "-m", "Review the release notes")
    repo.head = module.run("git", "rev-parse", "HEAD")
    tree = module.plan("1.1.0").tree
    module.run("git", "restore", "--staged", "--worktree", "--", *module.FILES)
    repo.fail = True
    with pytest.raises(subprocess.CalledProcessError):
        module.publish("1.1.0", tree, repo.head)
    assert repo.notes == ("--notes-file", path)
    repo.fail = False
    module.publish("1.1.0", tree, repo.head)
    assert repo.notes == ("--notes-file", path)
    assert repo.pushes == 1 and repo.releases == 2


@pytest.mark.parametrize("reason", ["empty", "untracked", "link"])
def test_unreviewed_or_unusable_notes_stop_before_push(repo, reason):
    module = repo.module
    file = module.ROOT / ".github/releases/v1.1.0.md"
    file.parent.mkdir(parents=True)
    if reason == "link":
        file.symlink_to("../../feature")
    else:
        file.write_text(" " if reason == "empty" else "Local text", encoding="utf-8")
    if reason != "untracked":
        module.run("git", "add", str(file))
        module.run("git", "commit", "-m", "Invalid notes")
        repo.head = module.run("git", "rev-parse", "HEAD")
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        module.plan("1.1.0")
    assert repo.pushes == repo.releases == 0
    assert module.current_version(module.ROOT) == "1.0.0"


def test_resume_old_workflow_bump_with_no_tag(repo):
    tree = bump(repo)
    repo.module.publish("1.1.0", tree, repo.head)
    assert repo.tag == repo.head and repo.releases == 1


@pytest.mark.parametrize(
    "reason",
    [
        "tag",
        "published",
        "source",
        "new-base-same-tree",
        "tree",
        "message",
        "unrelated",
        "metadata",
        "downgrade",
        "input",
    ],
)
def test_conflicting_state_fails_closed(repo, reason):
    module = repo.module
    if reason in ("metadata", "unrelated"):
        file = module.ROOT / ("feature" if reason == "unrelated" else module.FILES[0])
        content = file.read_text(encoding="utf-8")
        modified = (
            content.replace("Expiry Tracker", "Extra change")
            if reason == "metadata"
            else "new feature"
        )
        assert modified != content
        file.write_text(modified, encoding="utf-8")
        module.run("git", "add", str(file))
    tree = bump(repo, "Not a release" if reason == "message" else "chore: bump version to 1.1.0")
    if reason == "tag":
        repo.tag = "another-commit"
    elif reason == "source":
        repo.head = "new-main"
    elif reason == "published":
        repo.published = "v1.1.0"
    elif reason == "tree":
        tree = "other-tree"
    version = {"input": "v1.1.0", "downgrade": "1.0.0"}.get(reason, "1.1.0")
    with pytest.raises((RuntimeError, ValueError)):
        module.publish(version, tree, "old-source" if reason == "new-base-same-tree" else repo.head)
    assert repo.pushes == 0 and repo.releases == 0
