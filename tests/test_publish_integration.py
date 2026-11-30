"""Integration tests for publish against a real temporary git repository."""

import json
import subprocess

import git_state
import publish


def git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def make_repo(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    git(tmp_path, "init", "--bare", str(remote))
    git(tmp_path, "clone", str(remote), str(work))
    git(work, "config", "user.name", "Tester")
    git(work, "config", "user.email", "tester@example.com")
    (work / "a.txt").write_text("a\n")
    (work / "b.txt").write_text("b\n")
    git(work, "add", "a.txt", "b.txt")
    git(work, "commit", "-m", "init")
    git(work, "push", "-u", "origin", "HEAD")
    monkeypatch.setattr(git_state, "GIT_DIR", str(work))
    return work


def test_publish_commits_only_selected_paths(tmp_path, monkeypatch):
    work = make_repo(tmp_path, monkeypatch)
    (work / "a.txt").write_text("a changed\n")
    (work / "b.txt").write_text("b changed\n")
    (work / "new.txt").write_text("new\n")
    git(work, "add", "b.txt")

    preview = publish.preview({})
    assert isinstance(preview, publish.PublishPreviewReady)
    result = publish.publish(
        json.dumps(
            {
                "paths": ["a.txt", "new.txt"],
                "message": "selected only",
                "preview_id": preview.preview_id,
            }
        ),
        {},
    )
    assert isinstance(result, publish.PublishSucceeded)

    committed = git(work, "show", "--name-only", "--format=", "HEAD").stdout
    assert committed.splitlines() == ["a.txt", "new.txt"]
    remaining = git(work, "status", "--porcelain").stdout
    assert remaining.strip() == "M  b.txt"


def test_publish_rejects_stale_preview_before_commit(tmp_path, monkeypatch):
    work = make_repo(tmp_path, monkeypatch)
    (work / "a.txt").write_text("a changed\n")
    preview = publish.preview({})
    assert isinstance(preview, publish.PublishPreviewReady)
    head_before = git(work, "rev-parse", "HEAD").stdout.strip()

    (work / "a.txt").write_text("a changed again\n")
    result = publish.publish(
        json.dumps(
            {
                "paths": ["a.txt"],
                "message": "stale",
                "preview_id": preview.preview_id,
            }
        ),
        {},
    )
    assert isinstance(result, publish.PublishStale)
    assert git(work, "rev-parse", "HEAD").stdout.strip() == head_before
