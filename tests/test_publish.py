"""Tests for selective publish: preview, diff, publish, retry push."""

import json

import git_state
import publish

ENV = {"GIT_SSH_COMMAND": "sentinel"}
BRANCH = "main...origin/main"


def change(status, path):
    return git_state.Change(status=status, path=path)


def snapshot(changes=None, ahead=0, behind=0):
    return git_state.StatusSnapshot(
        branch=BRANCH,
        ahead=ahead,
        behind=behind,
        changes=[] if changes is None else changes,
    )


def request_body(paths, message="update config", preview_id="preview-1"):
    return json.dumps({"paths": paths, "message": message, "preview_id": preview_id})


def set_snapshot(monkeypatch, outcome):
    monkeypatch.setattr(publish, "_fingerprinted_snapshot", lambda env: outcome)


def ready_snapshot(monkeypatch, snap, preview_id="preview-1"):
    set_snapshot(
        monkeypatch,
        publish.SnapshotWithId(snapshot=snap, preview_id=preview_id),
    )


# --- request decoding --------------------------------------------------------


def test_decode_request_rejects_invalid_json():
    assert isinstance(publish.decode_request("{"), publish.PublishRequestInvalid)


def test_decode_request_rejects_empty_paths():
    result = publish.decode_request(request_body([]))
    assert isinstance(result, publish.PublishRequestInvalid)
    assert result.reason == "no paths selected"


def test_decode_request_rejects_empty_message():
    result = publish.decode_request(request_body(["a.txt"], message="  "))
    assert isinstance(result, publish.PublishRequestInvalid)
    assert result.reason == "commit message is empty"


def test_decode_request_rejects_duplicate_paths():
    result = publish.decode_request(request_body(["a.txt", "a.txt"]))
    assert isinstance(result, publish.PublishRequestInvalid)
    assert result.reason == "duplicate selected paths"


def test_decode_request_accepts_valid_body():
    result = publish.decode_request(request_body(["a.txt"]))
    assert isinstance(result, publish.PublishRequestDecoded)
    assert result.request.paths == ["a.txt"]


# --- preview -----------------------------------------------------------------


def test_preview_lists_every_change(monkeypatch):
    ready_snapshot(
        monkeypatch,
        snapshot([change("M", "a.txt"), change("??", "b.txt")], ahead=2),
    )
    result = publish.preview(ENV)
    assert result == publish.PublishPreviewReady(
        branch=BRANCH,
        ahead=2,
        behind=0,
        files=[
            publish.PublishFile(status="M", path="a.txt"),
            publish.PublishFile(status="??", path="b.txt"),
        ],
        preview_id="preview-1",
    )


def test_preview_blocked(monkeypatch):
    set_snapshot(monkeypatch, publish.SnapshotBlocked(reason="fetch failed: x"))
    assert publish.preview(ENV) == publish.PublishPreviewBlocked(
        reason="fetch failed: x"
    )


# --- snapshot preconditions --------------------------------------------------


def test_snapshot_blocks_fetch_failure(monkeypatch):
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchFailed(reason="down")
    )
    assert publish._snapshot(ENV) == publish.SnapshotBlocked(
        reason="fetch failed: down"
    )


def test_snapshot_blocks_auth_failure(monkeypatch):
    monkeypatch.setattr(
        git_state,
        "fetch_origin",
        lambda env: git_state.AuthError(reason="Permission denied"),
    )
    assert publish._snapshot(ENV) == publish.SnapshotBlocked(
        reason="fetch failed: Permission denied"
    )


def test_snapshot_blocks_status_failure(monkeypatch):
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchSucceeded()
    )
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: git_state.StatusSnapshotFailed(reason="bad status"),
    )
    assert publish._snapshot(ENV) == publish.SnapshotBlocked(
        reason="status failed: bad status"
    )


def test_snapshot_blocks_behind(monkeypatch):
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchSucceeded()
    )
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot(behind=1),
    )
    assert publish._snapshot(ENV) == publish.SnapshotBlocked(
        reason="origin is ahead; deploy before publishing"
    )


def test_snapshot_blocks_diverged(monkeypatch):
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchSucceeded()
    )
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot(ahead=1, behind=1),
    )
    assert publish._snapshot(ENV) == publish.SnapshotBlocked(
        reason="local and origin have diverged; resolve manually"
    )


def test_snapshot_blocks_missing_upstream(monkeypatch):
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchSucceeded()
    )
    monkeypatch.setattr(git_state, "read_status_snapshot", lambda env: snapshot())
    monkeypatch.setattr(
        git_state,
        "upstream_branch",
        lambda env: git_state.RunGitFailure(
            code=128, stdout="", stderr="fatal: no upstream configured"
        ),
    )
    result = publish._snapshot(ENV)
    assert result == publish.SnapshotBlocked(
        reason="no upstream branch configured: fatal: no upstream configured"
    )


def test_snapshot_ready(monkeypatch):
    snap = snapshot([change("M", "a.txt")], ahead=1)
    monkeypatch.setattr(
        git_state, "fetch_origin", lambda env: git_state.FetchSucceeded()
    )
    monkeypatch.setattr(git_state, "read_status_snapshot", lambda env: snap)
    monkeypatch.setattr(
        git_state,
        "upstream_branch",
        lambda env: git_state.RunGitSuccess(stdout="origin/main", stderr=""),
    )
    assert publish._snapshot(ENV) == publish.SnapshotReady(snapshot=snap)


# --- fingerprint -------------------------------------------------------------


def test_fingerprint_changes_with_untracked_content(monkeypatch):
    snap = snapshot([change("M", "a.txt"), change("??", "b.txt")])
    hashes = iter(["blob-1", "blob-2"])

    monkeypatch.setattr(
        git_state,
        "head_commit",
        lambda env: git_state.RunGitSuccess(stdout="head", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "diff_head_binary",
        lambda env: git_state.RunGitSuccess(stdout="tracked", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "hash_object",
        lambda path, env: git_state.RunGitSuccess(stdout=next(hashes), stderr=""),
    )

    first = publish._fingerprint(snap, ENV)
    second = publish._fingerprint(snap, ENV)
    assert isinstance(first, publish.FingerprintReady)
    assert isinstance(second, publish.FingerprintReady)
    assert first.preview_id != second.preview_id


# --- diff --------------------------------------------------------------------


def test_diff_rejects_path_not_in_status(monkeypatch):
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot([change("M", "a.txt")]),
    )
    assert publish.diff("other.txt", ENV) == publish.PublishDiffFailed(
        reason="path is not a current change: other.txt"
    )


def test_diff_tracked_text(monkeypatch):
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot([change("M", "a.txt")]),
    )
    monkeypatch.setattr(
        git_state,
        "diff_head_path",
        lambda path, env: git_state.RunGitSuccess(
            stdout="diff --git a/a.txt b/a.txt", stderr=""
        ),
    )
    assert publish.diff("a.txt", ENV) == publish.PublishDiffText(
        path="a.txt", diff="diff --git a/a.txt b/a.txt"
    )


def test_diff_untracked_exit_one_is_success(monkeypatch):
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot([change("??", "new.txt")]),
    )
    monkeypatch.setattr(
        git_state,
        "diff_untracked_path",
        lambda path, env: git_state.RunGitFailure(
            code=1, stdout="+new line", stderr=""
        ),
    )
    assert publish.diff("new.txt", ENV) == publish.PublishDiffText(
        path="new.txt", diff="+new line"
    )


def test_diff_binary(monkeypatch):
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot([change("M", "image.png")]),
    )
    monkeypatch.setattr(
        git_state,
        "diff_head_path",
        lambda path, env: git_state.RunGitSuccess(
            stdout="Binary files a/image.png and b/image.png differ", stderr=""
        ),
    )
    assert publish.diff("image.png", ENV) == publish.PublishDiffBinary(path="image.png")


def test_diff_too_large(monkeypatch):
    monkeypatch.setattr(publish, "MAX_DIFF_CHARS", 3)
    monkeypatch.setattr(
        git_state,
        "read_status_snapshot",
        lambda env: snapshot([change("M", "a.txt")]),
    )
    monkeypatch.setattr(
        git_state,
        "diff_head_path",
        lambda path, env: git_state.RunGitSuccess(stdout="too long", stderr=""),
    )
    result = publish.diff("a.txt", ENV)
    assert result == publish.PublishDiffFailed(reason="diff too large")


# --- publish -----------------------------------------------------------------


def test_publish_success_uses_selected_paths_and_trimmed_message(monkeypatch):
    snap = snapshot([change("M", "a.txt"), change("??", "b.txt")], ahead=2)
    ready_snapshot(monkeypatch, snap)
    calls = {}

    def stage(paths, env):
        calls["stage"] = list(paths)
        return git_state.RunGitSuccess(stdout="", stderr="")

    def commit(paths, message, env):
        calls["commit"] = (list(paths), message)
        return git_state.RunGitSuccess(stdout="", stderr="")

    monkeypatch.setattr(git_state, "stage_paths", stage)
    monkeypatch.setattr(git_state, "commit_paths", commit)
    monkeypatch.setattr(
        git_state,
        "head_commit",
        lambda env: git_state.RunGitSuccess(stdout="abc123", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "push_branch",
        lambda env: git_state.RunGitSuccess(stdout="", stderr=""),
    )

    result = publish.publish(
        request_body(["a.txt", "b.txt"], message="  update config  "),
        ENV,
    )
    assert result == publish.PublishSucceeded(branch=BRANCH, commit="abc123", pushed=3)
    assert calls["stage"] == ["a.txt", "b.txt"]
    assert calls["commit"] == (["a.txt", "b.txt"], "update config")


def test_publish_rejects_stale_preview(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]), preview_id="new")
    result = publish.publish(
        request_body(["a.txt"], preview_id="old"),
        ENV,
    )
    assert result == publish.PublishStale(
        reason="repository changed since preview; refresh and review"
    )


def test_publish_rejects_selected_path_no_longer_changed(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]))
    result = publish.publish(request_body(["gone.txt"]), ENV)
    assert result == publish.PublishStale(
        reason="selected path is no longer changed: gone.txt"
    )


def test_publish_stage_failure(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]))
    monkeypatch.setattr(
        git_state,
        "stage_paths",
        lambda paths, env: git_state.RunGitFailure(
            code=1, stdout="", stderr="add failed"
        ),
    )
    result = publish.publish(request_body(["a.txt"]), ENV)
    assert result == publish.PublishStageFailed(reason="add failed")


def test_publish_commit_failure(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]))
    monkeypatch.setattr(
        git_state,
        "stage_paths",
        lambda paths, env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "commit_paths",
        lambda paths, message, env: git_state.RunGitFailure(
            code=1, stdout="", stderr="commit failed"
        ),
    )
    result = publish.publish(request_body(["a.txt"]), ENV)
    assert result == publish.PublishCommitFailed(reason="commit failed")


def test_publish_head_read_failure(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]))
    monkeypatch.setattr(
        git_state,
        "stage_paths",
        lambda paths, env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "commit_paths",
        lambda paths, message, env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "head_commit",
        lambda env: git_state.RunGitFailure(code=128, stdout="", stderr="head failed"),
    )
    result = publish.publish(request_body(["a.txt"]), ENV)
    assert result == publish.PublishCommitReadFailed(reason="head failed")


def test_publish_push_failure_keeps_commit(monkeypatch):
    ready_snapshot(monkeypatch, snapshot([change("M", "a.txt")]))
    monkeypatch.setattr(
        git_state,
        "stage_paths",
        lambda paths, env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "commit_paths",
        lambda paths, message, env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "head_commit",
        lambda env: git_state.RunGitSuccess(stdout="abc123", stderr=""),
    )
    monkeypatch.setattr(
        git_state,
        "push_branch",
        lambda env: git_state.RunGitFailure(code=1, stdout="", stderr="push failed"),
    )
    result = publish.publish(request_body(["a.txt"]), ENV)
    assert result == publish.PublishPushFailed(commit="abc123", reason="push failed")


# --- retry push --------------------------------------------------------------


def test_retry_push_success(monkeypatch):
    monkeypatch.setattr(
        publish,
        "_snapshot",
        lambda env: publish.SnapshotReady(snapshot=snapshot(ahead=2)),
    )
    monkeypatch.setattr(
        git_state,
        "push_branch",
        lambda env: git_state.RunGitSuccess(stdout="", stderr=""),
    )
    assert publish.retry_push(ENV) == publish.PushSucceeded(branch=BRANCH, pushed=2)


def test_retry_push_nothing(monkeypatch):
    monkeypatch.setattr(
        publish, "_snapshot", lambda env: publish.SnapshotReady(snapshot=snapshot())
    )
    assert publish.retry_push(ENV) == publish.PushNothing(branch=BRANCH)


def test_retry_push_blocked(monkeypatch):
    monkeypatch.setattr(
        publish,
        "_snapshot",
        lambda env: publish.SnapshotBlocked(reason="behind"),
    )
    assert publish.retry_push(ENV) == publish.PushBlocked(reason="behind")


def test_retry_push_failure(monkeypatch):
    monkeypatch.setattr(
        publish,
        "_snapshot",
        lambda env: publish.SnapshotReady(snapshot=snapshot(ahead=1)),
    )
    monkeypatch.setattr(
        git_state,
        "push_branch",
        lambda env: git_state.RunGitFailure(code=1, stdout="", stderr="push failed"),
    )
    assert publish.retry_push(ENV) == publish.PushFailed(reason="push failed")
