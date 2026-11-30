"""Selective publish: preview, diff, commit selected paths, push, retry push.

The flow is deliberately manual: no watcher and no auto-push policy. Every
outcome is a pydantic sum type consumed with `match`; decode errors and git
failures are variants, not exceptions.
"""

import hashlib
from typing import Annotated, Literal

import git_state
from pydantic import BaseModel, Field, ValidationError
from typing_extensions import assert_never

MAX_DIFF_CHARS = 1_000_000


class PublishFile(BaseModel):
    """One selectable change from the publish status snapshot."""

    status: str
    path: str


class PublishPreviewReady(BaseModel):
    """The repo is publishable; files lists every current status entry."""

    kind: Literal["publish-preview-ready"] = "publish-preview-ready"
    branch: str
    ahead: int
    behind: int
    files: list[PublishFile]
    preview_id: str


class PublishPreviewBlocked(BaseModel):
    """The repo cannot be published right now."""

    kind: Literal["publish-preview-blocked"] = "publish-preview-blocked"
    reason: str


PublishPreview = Annotated[
    PublishPreviewReady | PublishPreviewBlocked,
    Field(discriminator="kind"),
]


class PublishDiffText(BaseModel):
    """One file's textual diff; empty when the file has no textual change."""

    kind: Literal["publish-diff-text"] = "publish-diff-text"
    path: str
    diff: str


class PublishDiffBinary(BaseModel):
    """One file's diff is binary and is not rendered."""

    kind: Literal["publish-diff-binary"] = "publish-diff-binary"
    path: str


class PublishDiffFailed(BaseModel):
    """The diff could not be produced, or is too large to render."""

    kind: Literal["publish-diff-failed"] = "publish-diff-failed"
    reason: str


PublishDiff = Annotated[
    PublishDiffText | PublishDiffBinary | PublishDiffFailed,
    Field(discriminator="kind"),
]


class PublishRequest(BaseModel):
    """POST /publish body, decoded at the boundary."""

    paths: list[str]
    message: str
    preview_id: str


class PublishRequestDecoded(BaseModel):
    """The request passed decoding and basic validation."""

    kind: Literal["publish-request-decoded"] = "publish-request-decoded"
    request: PublishRequest


class PublishRequestInvalid(BaseModel):
    """The request body or its selected paths/message are invalid."""

    kind: Literal["publish-request-invalid"] = "publish-request-invalid"
    reason: str


PublishRequestOutcome = Annotated[
    PublishRequestDecoded | PublishRequestInvalid,
    Field(discriminator="kind"),
]


def decode_request(raw: str) -> PublishRequestOutcome:
    """Decode and validate the publish body; never raises."""
    try:
        request = PublishRequest.model_validate_json(raw)
    except ValidationError as exc:
        return PublishRequestInvalid(reason=str(exc))
    if not request.paths:
        return PublishRequestInvalid(reason="no paths selected")
    if not request.message.strip():
        return PublishRequestInvalid(reason="commit message is empty")
    if len(set(request.paths)) != len(request.paths):
        return PublishRequestInvalid(reason="duplicate selected paths")
    return PublishRequestDecoded(request=request)


class PublishBlocked(BaseModel):
    """Publish cannot start: fetch/status/behind/diverged/upstream failure."""

    kind: Literal["publish-blocked"] = "publish-blocked"
    reason: str


class PublishStale(BaseModel):
    """The repo changed after the preview; the user must refresh."""

    kind: Literal["publish-stale"] = "publish-stale"
    reason: str


class PublishStageFailed(BaseModel):
    """`git add` failed; no commit was attempted."""

    kind: Literal["publish-stage-failed"] = "publish-stage-failed"
    reason: str


class PublishCommitFailed(BaseModel):
    """`git commit` failed; selected paths may remain staged."""

    kind: Literal["publish-commit-failed"] = "publish-commit-failed"
    reason: str


class PublishCommitReadFailed(BaseModel):
    """The commit succeeded but HEAD could not be read; push was not attempted."""

    kind: Literal["publish-commit-read-failed"] = "publish-commit-read-failed"
    reason: str


class PublishPushFailed(BaseModel):
    """The commit exists locally but push failed; Retry push can try again."""

    kind: Literal["publish-push-failed"] = "publish-push-failed"
    commit: str
    reason: str


class PublishSucceeded(BaseModel):
    """The selected paths were committed and the branch was pushed."""

    kind: Literal["publish-succeeded"] = "publish-succeeded"
    branch: str
    commit: str
    pushed: int


PublishOutcome = Annotated[
    PublishRequestInvalid
    | PublishBlocked
    | PublishStale
    | PublishStageFailed
    | PublishCommitFailed
    | PublishCommitReadFailed
    | PublishPushFailed
    | PublishSucceeded,
    Field(discriminator="kind"),
]


class PushSucceeded(BaseModel):
    """The branch was pushed."""

    kind: Literal["push-succeeded"] = "push-succeeded"
    branch: str
    pushed: int


class PushBlocked(BaseModel):
    """Push cannot start: fetch/status/behind/diverged/upstream failure."""

    kind: Literal["push-blocked"] = "push-blocked"
    reason: str


class PushFailed(BaseModel):
    """The push command failed."""

    kind: Literal["push-failed"] = "push-failed"
    reason: str


class PushNothing(BaseModel):
    """There are no unpushed commits."""

    kind: Literal["push-nothing"] = "push-nothing"
    branch: str


PushOutcome = Annotated[
    PushSucceeded | PushBlocked | PushFailed | PushNothing,
    Field(discriminator="kind"),
]


class PublishRouteCrash(BaseModel):
    """The last-resort route catch's answer for an unexpected publish bug."""

    kind: Literal["publish-route-crash"] = "publish-route-crash"
    reason: str


class SnapshotReady(BaseModel):
    """A status snapshot that passed fetch/behind/diverged/upstream checks."""

    kind: Literal["snapshot-ready"] = "snapshot-ready"
    snapshot: git_state.StatusSnapshot


class SnapshotBlocked(BaseModel):
    """The status snapshot could not be used for publish."""

    kind: Literal["snapshot-blocked"] = "snapshot-blocked"
    reason: str


SnapshotOutcome = Annotated[
    SnapshotReady | SnapshotBlocked,
    Field(discriminator="kind"),
]


class SnapshotWithId(BaseModel):
    """A publishable snapshot plus its content fingerprint."""

    kind: Literal["snapshot-with-id"] = "snapshot-with-id"
    snapshot: git_state.StatusSnapshot
    preview_id: str


FingerprintedSnapshotOutcome = Annotated[
    SnapshotWithId | SnapshotBlocked,
    Field(discriminator="kind"),
]


class FingerprintReady(BaseModel):
    """Fingerprint computation succeeded."""

    kind: Literal["fingerprint-ready"] = "fingerprint-ready"
    preview_id: str


class FingerprintFailed(BaseModel):
    """Fingerprint computation failed."""

    kind: Literal["fingerprint-failed"] = "fingerprint-failed"
    reason: str


FingerprintOutcome = Annotated[
    FingerprintReady | FingerprintFailed,
    Field(discriminator="kind"),
]


def _git_reason(stdout: str, stderr: str) -> str:
    if stderr:
        return stderr
    if stdout:
        return stdout
    return "git command failed without output"


def _snapshot(env: dict[str, str]) -> SnapshotOutcome:
    """Fetch, read expanded status, and apply the publish preconditions."""
    match git_state.fetch_origin(env):
        case git_state.FetchSucceeded():
            pass
        case git_state.FetchFailed(reason=reason) | git_state.AuthError(reason=reason):
            return SnapshotBlocked(reason=f"fetch failed: {reason}")
        case never:
            assert_never(never)

    match git_state.read_status_snapshot(env):
        case git_state.StatusSnapshotFailed(reason=reason):
            return SnapshotBlocked(reason=f"status failed: {reason}")
        case git_state.StatusSnapshot() as snapshot:
            if snapshot.ahead > 0 and snapshot.behind > 0:
                return SnapshotBlocked(
                    reason="local and origin have diverged; resolve manually"
                )
            if snapshot.behind > 0:
                return SnapshotBlocked(
                    reason="origin is ahead; deploy before publishing"
                )
            match git_state.upstream_branch(env):
                case git_state.RunGitSuccess():
                    pass
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    reason = _git_reason(stdout, stderr)
                    return SnapshotBlocked(
                        reason=f"no upstream branch configured: {reason}"
                    )
                case git_state.RunGitException(reason=reason):
                    return SnapshotBlocked(reason=f"upstream check failed: {reason}")
                case never:
                    assert_never(never)
            return SnapshotReady(snapshot=snapshot)
        case never:
            assert_never(never)


def _fingerprint(
    snapshot: git_state.StatusSnapshot, env: dict[str, str]
) -> FingerprintOutcome:
    """Hash the snapshot, HEAD, tracked diff, and untracked file contents."""
    match git_state.head_commit(env):
        case git_state.RunGitSuccess(stdout=commit):
            pass
        case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
            return FingerprintFailed(reason=_git_reason(stdout, stderr))
        case git_state.RunGitException(reason=reason):
            return FingerprintFailed(reason=reason)
        case never:
            assert_never(never)

    match git_state.diff_head_binary(env):
        case git_state.RunGitSuccess(stdout=tracked_diff):
            pass
        case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
            return FingerprintFailed(reason=_git_reason(stdout, stderr))
        case git_state.RunGitException(reason=reason):
            return FingerprintFailed(reason=reason)
        case never:
            assert_never(never)

    untracked_hashes: list[str] = []
    for change in snapshot.changes:
        if change.status != "??":
            continue
        match git_state.hash_object(change.path, env):
            case git_state.RunGitSuccess(stdout=blob_hash):
                untracked_hashes.append(f"{change.path}\0{blob_hash}")
            case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                return FingerprintFailed(reason=_git_reason(stdout, stderr))
            case git_state.RunGitException(reason=reason):
                return FingerprintFailed(reason=reason)
            case never:
                assert_never(never)

    payload = "\0".join(
        [
            snapshot.model_dump_json(),
            commit,
            tracked_diff,
            *untracked_hashes,
        ]
    )
    return FingerprintReady(preview_id=hashlib.sha256(payload.encode()).hexdigest())


def _fingerprinted_snapshot(env: dict[str, str]) -> FingerprintedSnapshotOutcome:
    """Snapshot plus preview fingerprint, or the first blocking reason."""
    match _snapshot(env):
        case SnapshotBlocked() as blocked:
            return blocked
        case SnapshotReady(snapshot=snapshot):
            match _fingerprint(snapshot, env):
                case FingerprintReady(preview_id=preview_id):
                    return SnapshotWithId(snapshot=snapshot, preview_id=preview_id)
                case FingerprintFailed(reason=reason):
                    return SnapshotBlocked(
                        reason=f"preview fingerprint failed: {reason}"
                    )
                case never:
                    assert_never(never)
        case never:
            assert_never(never)


def preview(env: dict[str, str]) -> PublishPreview:
    """Fetch and return every selectable file plus the stale-preview token."""
    match _fingerprinted_snapshot(env):
        case SnapshotBlocked(reason=reason):
            return PublishPreviewBlocked(reason=reason)
        case SnapshotWithId(snapshot=snapshot, preview_id=preview_id):
            files = [
                PublishFile(status=change.status, path=change.path)
                for change in snapshot.changes
            ]
            return PublishPreviewReady(
                branch=snapshot.branch,
                ahead=snapshot.ahead,
                behind=snapshot.behind,
                files=files,
                preview_id=preview_id,
            )
        case never:
            assert_never(never)


def _is_binary_diff(diff: str) -> bool:
    return diff.startswith("Binary files ") or "\nBinary files " in diff


def _diff_text(path: str, diff: str) -> PublishDiff:
    if _is_binary_diff(diff):
        return PublishDiffBinary(path=path)
    if len(diff) > MAX_DIFF_CHARS:
        return PublishDiffFailed(reason="diff too large")
    return PublishDiffText(path=path, diff=diff)


def _diff_for_change(change: git_state.Change, env: dict[str, str]) -> PublishDiff:
    if change.status == "??":
        match git_state.diff_untracked_path(change.path, env):
            case git_state.RunGitSuccess(stdout=diff):
                return _diff_text(change.path, diff)
            case git_state.RunGitFailure(code=1, stdout=diff, stderr=""):
                return _diff_text(change.path, diff)
            case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                return PublishDiffFailed(reason=_git_reason(stdout, stderr))
            case git_state.RunGitException(reason=reason):
                return PublishDiffFailed(reason=reason)
            case never:
                assert_never(never)

    match git_state.diff_head_path(change.path, env):
        case git_state.RunGitSuccess(stdout=diff):
            return _diff_text(change.path, diff)
        case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
            return PublishDiffFailed(reason=_git_reason(stdout, stderr))
        case git_state.RunGitException(reason=reason):
            return PublishDiffFailed(reason=reason)
        case never:
            assert_never(never)


def diff(path: str, env: dict[str, str]) -> PublishDiff:
    """Return one current file's diff; the path must be in the status snapshot."""
    match git_state.read_status_snapshot(env):
        case git_state.StatusSnapshotFailed(reason=reason):
            return PublishDiffFailed(reason=f"status failed: {reason}")
        case git_state.StatusSnapshot(changes=changes):
            for change in changes:
                if change.path == path:
                    return _diff_for_change(change, env)
            return PublishDiffFailed(reason=f"path is not a current change: {path}")
        case never:
            assert_never(never)


def _publish_request(request: PublishRequest, env: dict[str, str]) -> PublishOutcome:
    match _fingerprinted_snapshot(env):
        case SnapshotBlocked(reason=reason):
            return PublishBlocked(reason=reason)
        case SnapshotWithId(snapshot=snapshot, preview_id=preview_id):
            if preview_id != request.preview_id:
                return PublishStale(
                    reason="repository changed since preview; refresh and review"
                )
            current_paths = {change.path for change in snapshot.changes}
            for path in request.paths:
                if path not in current_paths:
                    return PublishStale(
                        reason=f"selected path is no longer changed: {path}"
                    )

            match git_state.stage_paths(request.paths, env):
                case git_state.RunGitSuccess():
                    pass
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    return PublishStageFailed(reason=_git_reason(stdout, stderr))
                case git_state.RunGitException(reason=reason):
                    return PublishStageFailed(reason=reason)
                case never:
                    assert_never(never)

            match git_state.commit_paths(request.paths, request.message.strip(), env):
                case git_state.RunGitSuccess():
                    pass
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    return PublishCommitFailed(reason=_git_reason(stdout, stderr))
                case git_state.RunGitException(reason=reason):
                    return PublishCommitFailed(reason=reason)
                case never:
                    assert_never(never)

            match git_state.head_commit(env):
                case git_state.RunGitSuccess(stdout=commit):
                    pass
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    return PublishCommitReadFailed(reason=_git_reason(stdout, stderr))
                case git_state.RunGitException(reason=reason):
                    return PublishCommitReadFailed(reason=reason)
                case never:
                    assert_never(never)

            match git_state.push_branch(env):
                case git_state.RunGitSuccess():
                    return PublishSucceeded(
                        branch=snapshot.branch,
                        commit=commit,
                        pushed=snapshot.ahead + 1,
                    )
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    return PublishPushFailed(
                        commit=commit,
                        reason=_git_reason(stdout, stderr),
                    )
                case git_state.RunGitException(reason=reason):
                    return PublishPushFailed(commit=commit, reason=reason)
                case never:
                    assert_never(never)
        case never:
            assert_never(never)


def publish(raw: str, env: dict[str, str]) -> PublishOutcome:
    """Decode and run one selective publish request."""
    match decode_request(raw):
        case PublishRequestInvalid() as invalid:
            return invalid
        case PublishRequestDecoded(request=request):
            return _publish_request(request, env)
        case never:
            assert_never(never)


def retry_push(env: dict[str, str]) -> PushOutcome:
    """Push existing unpushed commits, or report that there is nothing to push."""
    match _snapshot(env):
        case SnapshotBlocked(reason=reason):
            return PushBlocked(reason=reason)
        case SnapshotReady(snapshot=snapshot):
            if snapshot.ahead == 0:
                return PushNothing(branch=snapshot.branch)
            match git_state.push_branch(env):
                case git_state.RunGitSuccess():
                    return PushSucceeded(branch=snapshot.branch, pushed=snapshot.ahead)
                case git_state.RunGitFailure(stdout=stdout, stderr=stderr):
                    return PushFailed(reason=_git_reason(stdout, stderr))
                case git_state.RunGitException(reason=reason):
                    return PushFailed(reason=reason)
                case never:
                    assert_never(never)
        case never:
            assert_never(never)
