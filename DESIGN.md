# HA Deploy — deploy flow design

Status: deploy flow implemented and validated on `main` (at `bd94cb9`). The
v2c publish backend and Elm frontend are implemented. A standalone config-check
panel and clearer section names were added on top. v2d remains future work.

## Implementation context

### Repo state

- Branch: `main`; the deploy baseline is `bd94cb9`.
- The scratch commit `f4d8c6b` was reverted. The app files are `deploy.py`,
  `git_state.py`, `ha_core.py`, `publish.py`, `server.py`, `supervisor.py`, and
  `index.html`.
- The draft modules `deploy_scratch.py`, `types.py`, and `ha_core_utils.py` are
  gone. `supervisor.py` and `git_state.py` were reintroduced as the extracted
  modules, not drafts. Their old history remains available if needed.
- v2c adds `publish.py`, `frontend/` (Elm source), and `rootfs/app/web/`
  (compiled frontend assets). The backend and frontend are implemented.
- Existing plans:
  - `~/.opencode/plan/plan.md` — deploy-flow behavior spec.
  - `~/.opencode/plan/plan-typing.md` — typing round and addendum.
- `AGENTS.md` still applies: never SSH; Adrian runs server inspection and
  pushes; one decision at a time; commit after each step; keep the suite green.

### Baseline and gate

Run from the project root:

```bash
.venv/bin/basedpyright
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest tests/ -q
```

Current baseline:

- `pytest`: 164 passed.
- `basedpyright`: 0 errors; `--level error` exits `0`.
- `ruff check`: passes.
- `ruff format --check`: passes after `DESIGN.md` is formatted.
- Dev venv: Python 3.10. App image: Alpine 3.22, Python 3.12.

### Implementation order

Stop after each step and wait for go-ahead before the next.

1. Baseline check. Complete.
2. Extract `supervisor.py`; update imports and tests. Behavior-preserving. Commit.
3. Extract `git_state.py`; update imports and tests. Behavior-preserving. Commit.
4. Extract `ha_core.py`; update imports and tests. Behavior-preserving. Commit.
5. Rewrite the deploy core: `WindowOutcome`, new `DeployOutcome` fields,
   phase functions, `_start_with_retry`, `_finish_success`, `_finish_blocked`,
   and the single-restart/final-retry behavior. Update the orchestrator tests.
   Complete; commit.
6. Confirm server/route serialization for the new payload fields; add route
   tests. No `server.py` change was needed, and the UI already prints the full
   JSON object. Complete; commit.
7. Cleanup and final verification: remove stale names and dead code, run the
   full gate, commit. Complete.
8. Report test count, basedpyright result, and ruff status. No push.

Steps 2–4 are pure refactors. Step 5 is the behavior-changing commit.

### Behavior change (implemented)

| Path | Before `start_core()` calls | After |
| --- | --- | --- |
| Happy path | 1 | 1 |
| Gate2 / pull / verify blocked | 2 | 1 |
| Final start failure | 2 | 2 (first + one explicit retry) |
| Exception after stop | 1 | 1 |
| Stop failure | 0 | 0 |
| Before stop | 0 | 0 |

The old double start on blocked paths came from an explicit `_restart_core()`
plus the `finally` safety net. The new flow calls `start_core()` exactly once
for a `GateBlocked`, `PullFailed`, or `VerifyFailed` body outcome. The old tests
`*_restarts_twice` and `test_final_start_failure_returns_but_finally_restarts`
were replaced.

### Server and retest

- HAOS 18.4 amd64 at `192.168.0.30`; Core 2026.11.0; Supervisor 2026.10.5.
- App source version is 2026.4.1 (config check + clearer section names);
  2026.4.0 is installed and was used to edit, commit, and push from the app UI.
- Deploy happy path validated end-to-end (on the earlier 2026.3.3 build).
- Not yet exercised on the server: publish failure paths (stale preview
  rejection, push failure + Retry push), the deploy failure/recovery paths, and
  the new config check.
- Next: install 2026.4.1, retest those paths, then v2d. No server access from
  the agent.

### Prior decisions that must not be re-litigated

- Typing round is complete: pydantic sum types at runtime, `match` with
  `assert_never`, basedpyright `recommended` with
  `reportMatchNotExhaustive = "error"`, no `T | None`, no boolean state.
- `GitState` variants carry `branch`; `GitReport` is deleted; status is
  `StatusView(state, gate)`.
- `RunGitSuccess` keeps `stderr` because git writes progress there on rc=0;
  `pull` folds stdout and stderr into its `output`. Stop/start fail on a 2xx
  response with a non-JSON body; `UP035` is ignored because the dev venv is
  Python 3.10.
- `pydantic` is a runtime dependency installed in the Dockerfile.
- Shared `CoreChangeFailed` and a generic `Result` wrapper were rejected in
  favour of flat, per-operation unions.

### Operational facts

- Core stop/start control calls are synchronous. Measured: stop ~0.02 s, start
  ~10.3 s.
- `/backups/new/full` blocks until the backup completes.
- `/core/info` has no `state` field; do not derive core state from it.
- SSH git environment falls back silently to `{}` if the key is missing.
- `git status` failure must fail the gate.
- `pydantic-core` has musl wheels for amd64 and aarch64; no source build in the
  image.

### Reference pattern

`~/development/python/kl-spec-queue` remains the reference for the Elm-style
sum-type and `match` style described in `AGENTS.md`.

## Goals

- No mutable state flags (`core_stopped`, `ok: bool`, etc.).
- No `CoreState` threaded through step functions.
- No `<something> | None`; absence is represented by a variant.
- No generic `Result` wrapper. Results are flat, operation-specific sum types.
- Each function does one thing and returns its result.
- IO stays at the boundary; composition and presentation are pure and easy to test.
- Exhaustive `match` with `assert_never` everywhere.

The central rule:

> "Core is stopped" is a phase, not a stored state. "Restart succeeded" is an
> outcome, not a boolean.

Runtime behavior stays unchanged except for the behavior deltas listed below;
each delta is explicitly decided.

## Module layout

```text
supervisor.py  ->  no app-specific imports
git_state.py   ->  subprocess only
ha_core.py     ->  supervisor
deploy.py      ->  git_state + ha_core + supervisor
publish.py     ->  git_state
server.py      ->  deploy + publish + git_state
frontend/      ->  compiled into rootfs/app/web/main.js
```

### `supervisor.py`

Owns the Supervisor HTTP boundary and its outcomes:

- `SupervisorOk`
- `SupervisorError`
- `SupervisorBodyMismatch`
- `SupervisorUnreachable`
- `SupervisorOutcome`
- `supervisor_request()`

No deploy, git, or core knowledge.

### `git_state.py`

Owns git execution, status parsing, and gate rules:

- `RunGitSuccess`, `RunGitFailure`, `RunGitException`
- `GitState` variants (`Clean`, `UntrackedOnly`, `BehindOrigin`, etc.)
- `gate_verdict()`, `gate_check()`
- `status_view()`
- `run_git()`, `git_status_summary()`

### `ha_core.py`

Owns core start/stop and config check:

- `CoreStopped`, `CoreStopFailed`, `CoreStopResult`
- `CoreStarted`, `CoreStartFailed`, `CoreStartResult`
- `CoreCheckPassed`, `CoreCheckFailed`, `CoreCheckResult`
- `stop_core()`, `start_core()`, `check_core()`

`check_core()` calls the Supervisor's `POST /core/check` and maps a 2xx to
`CoreCheckPassed`; a non-2xx body's `message` (the check log) becomes the
failure `reason`. It never restarts the core.

There is no `CoreState` type. `CoreStartResult` is the result of a recovery
action, not a state field.

### `deploy.py`

Owns the deploy vocabulary, phases, and presentation:

- `BackupCreated`, `BackupFailed`
- `Pulled`, `PullFailed`
- `VerifiedClean`, `VerifyFailed`
- `WindowSucceeded`, `WindowOutcome`
- `DeploySucceeded` and the `Blocked*` variants, `DeployOutcome`
- `create_backup()`, `pull()`, `verify()`
- `_window_steps()`, `_stop_phase()`, `_after_stop()`
- `_start_with_retry()`, `_finish_success()`, `_finish_blocked()`
- `deploy()`, `describe()`

### `publish.py`

Owns selective publish vocabulary and orchestration:

- `PublishFile`
- `PublishPreviewReady`, `PublishPreviewBlocked`, `PublishPreview`
- `PublishDiffText`, `PublishDiffBinary`, `PublishDiffFailed`, `PublishDiff`
- `PublishRequest`, `PublishRequestInvalid`
- `PublishSucceeded`, `PublishBlocked`, `PublishStale`,
  `PublishCommitFailed`, `PublishPushFailed`, `PublishOutcome`
- `PushSucceeded`, `PushBlocked`, `PushFailed`, `PushNothing`, `PushOutcome`
- `preview()`, `diff()`, `publish()`, `retry_push()`

`git_state.py` supplies the raw status snapshot and git primitives;
`publish.py` owns the selective flow. There is no auto-push policy enum and no
background watcher.

### `frontend/`

Elm source, compiled ahead of time:

- `elm.json`
- `src/Main.elm` — `Browser.element` wiring, `init`, and `update`
- `src/Types.elm` — Elm mirrors of the server sum types
- `src/Api.elm` — JSON decoders and `Http` calls
- `src/View.elm` — UI model, messages, and status/publish/deploy views

The compiled artifact is committed at `rootfs/app/web/main.js`; CSS lives at
`rootfs/app/web/styles.css`. The runtime image contains neither Elm nor Node.

### `server.py`

Routes and serialization only. It calls `deploy.deploy()`,
`publish.preview()`, `publish.diff()`, `publish.publish()`,
`publish.retry_push()`, and `ha_core.check_core()`; it does not sequence
phases.

Current and planned routes:

- `GET /status` serves `StatusView`.
- `POST /deploy` runs the deploy and serializes `DeployOutcome`.
- `POST /core/check` serves `CoreCheckResult` without restarting the core.
- `GET /publish/preview` serves `PublishPreview`.
- `GET /publish/diff?path=...` serves `PublishDiff`.
- `POST /publish` decodes `PublishRequest` and serves `PublishOutcome`.
- `POST /publish/push` serves `PushOutcome`.
- `GET /web/main.js` and `GET /web/styles.css` serve the compiled Elm assets.
- `GET /health`, `GET /debug`, `GET /`, and `POST /create` also exist. The new
  Elm UI does not call `POST /create`.

The Elm frontend uses `Http.expectJson`, so every expected domain outcome
returns `200` with its typed JSON payload, including blocked and failed
variants. `500` is reserved for the route's last-resort crash response. This
changes `/deploy`: blocked deploy outcomes return `200` too, so Elm can decode
them instead of seeing only `BadStatus`. The UI does not decide behavior from
HTTP status.

Static assets are served from a fixed mapping, not a generic filesystem
handler. `index.html` remains the shell; the Elm app decodes `StatusView` and
renders the gate from `gate.kind`.

### Tests

Mirror the modules:

- `test_supervisor.py`
- `test_git_state.py`
- `test_run_git.py`
- `test_ha_core.py`
- `test_deploy.py`
- `test_steps.py`
- `test_publish.py`
- `test_routes.py`

Do not add `types.py`, `models.py`, or `errors.py` dumping grounds. Each module
owns its own types. The old `deploy_scratch.py` and `types.py` sketches are not
part of the design.

## Import rule

The app runs as `/app/server.py`, with `/app` on `sys.path`; there are no
package `__init__.py` files in `rootfs/app`. Use sibling imports:

```python
import git_state
import ha_core
import supervisor
```

Not:

```python
from ha_deploy.rootfs.app import git_state  # wrong in the app runtime
```

Tests patch the module where the function is defined, e.g.
`git_state.gate_check`, `ha_core.stop_core`, `deploy.pull`.

## Core results

Flat unions; no generic `Result`.

```python
class CoreStopped(BaseModel):
    kind: Literal["core-stopped"] = "core-stopped"


class CoreStopFailed(BaseModel):
    kind: Literal["core-stop-failed"] = "core-stop-failed"
    reason: str


CoreStopResult = Annotated[
    CoreStopped | CoreStopFailed,
    Field(discriminator="kind"),
]


class CoreStarted(BaseModel):
    kind: Literal["core-started"] = "core-started"


class CoreStartFailed(BaseModel):
    kind: Literal["core-start-failed"] = "core-start-failed"
    reason: str


CoreStartResult = Annotated[
    CoreStarted | CoreStartFailed,
    Field(discriminator="kind"),
]
```

`stop_core() -> CoreStopResult`

`start_core() -> CoreStartResult`

`start_core()` is used for both the final start and recovery. There is no
separate `_restart_core()` wrapper and no state flag.

## Step results

```python
class GatePass(BaseModel):
    kind: Literal["gate-pass"] = "gate-pass"


class GateBlocked(BaseModel):
    kind: Literal["gate-blocked"] = "gate-blocked"
    reason: str
    state: GitState


GateVerdict = Annotated[
    GatePass | GateBlocked,
    Field(discriminator="kind"),
]
```

```python
class BackupCreated(BaseModel):
    kind: Literal["backup-created"] = "backup-created"
    slug: str


class BackupFailed(BaseModel):
    kind: Literal["backup-failed"] = "backup-failed"
    reason: str


BackupOutcome = Annotated[
    BackupCreated | BackupFailed,
    Field(discriminator="kind"),
]
```

```python
class Pulled(BaseModel):
    kind: Literal["pulled"] = "pulled"
    output: str


class PullFailed(BaseModel):
    kind: Literal["pull-failed"] = "pull-failed"
    output: str
    reason: str


PullOutcome = Annotated[
    Pulled | PullFailed,
    Field(discriminator="kind"),
]
```

```python
class VerifiedClean(BaseModel):
    kind: Literal["verified-clean"] = "verified-clean"


class VerifyFailed(BaseModel):
    kind: Literal["verify-failed"] = "verify-failed"
    output: str
    modified: list[str]
    reason: str


VerifyOutcome = Annotated[
    VerifiedClean | VerifyFailed,
    Field(discriminator="kind"),
]
```

## The stopped window

After `stop_core()` succeeds, the body answers only "did gate2/pull/verify
succeed, and with what error?" It does not start the core.

```python
class WindowSucceeded(BaseModel):
    kind: Literal["window-succeeded"] = "window-succeeded"
    output: str


WindowOutcome = Annotated[
    WindowSucceeded | GateBlocked | PullFailed | VerifyFailed,
    Field(discriminator="kind"),
]
```

`WindowOutcome` reuses the step failure types, so no parallel set of
`WindowGateBlocked`/`WindowPullFailed`/etc. is needed.

```python
def _window_steps(env: dict[str, str]) -> WindowOutcome:
    match gate_check(env):
        case GatePass():
            match pull(env):
                case PullFailed():
                    return PullFailed(...)
                case Pulled(output=output):
                    match verify(env):
                        case VerifiedClean():
                            return WindowSucceeded(output=output)
                        case VerifyFailed():
                            return VerifyFailed(...)
        case GateBlocked():
            return GateBlocked(...)
```

No core logic here at all.

## Top-level outcome

The recovery result lives in the outcome variants that need it. No `CoreState`.

```python
class DeploySucceeded(BaseModel):
    kind: Literal["deploy-succeeded"] = "deploy-succeeded"
    output: str
    backup: str


class BlockedBeforeBackup(BaseModel):
    kind: Literal["blocked-before-backup"] = "blocked-before-backup"
    reason: str
    state: GitState


class BlockedByBackup(BaseModel):
    kind: Literal["blocked-by-backup"] = "blocked-by-backup"
    reason: str


class BlockedByStop(BaseModel):
    kind: Literal["blocked-by-stop"] = "blocked-by-stop"
    reason: str
    backup: str


class BlockedAfterStop(BaseModel):
    kind: Literal["blocked-after-stop"] = "blocked-after-stop"
    reason: str
    state: GitState
    backup: str
    restart: CoreStartResult


class BlockedByPull(BaseModel):
    kind: Literal["blocked-by-pull"] = "blocked-by-pull"
    reason: str
    output: str
    backup: str
    restart: CoreStartResult


class BlockedByVerify(BaseModel):
    kind: Literal["blocked-by-verify"] = "blocked-by-verify"
    reason: str
    output: str
    modified: list[str]
    backup: str
    restart: CoreStartResult


class BlockedByStart(BaseModel):
    kind: Literal["blocked-by-start"] = "blocked-by-start"
    reason: str
    output: str
    backup: str
```

Core status is read from the variant and the `restart` result:

- `BlockedBeforeBackup` / `BlockedByBackup` — core was never stopped.
- `BlockedByStop` — stop failed; no restart attempted; core state not confirmed.
- `BlockedAfterStop` / `BlockedByPull` / `BlockedByVerify` with
  `restart=CoreStarted` — error, core is running again.
- Same variants with `restart=CoreStartFailed` — error, core is not running.
- `BlockedByStart` — final start failed, including one explicit retry; core is
  not running.
- `DeploySucceeded` — success; core is running.

There is no boolean and no `CoreState` field.

## Orchestration

```python
def deploy() -> DeployOutcome:
    env = derive_git_env()
    match gate_check(env):
        case GateBlocked(reason=reason, state=state):
            return BlockedBeforeBackup(reason=reason, state=state)
        case GatePass():
            return _backup_phase(env)


def _backup_phase(env: dict[str, str]) -> DeployOutcome:
    match create_backup():
        case BackupFailed(reason=reason):
            return BlockedByBackup(reason=reason)
        case BackupCreated(slug=slug):
            return _stop_phase(slug, env)


def _stop_phase(backup: str, env: dict[str, str]) -> DeployOutcome:
    match stop_core():
        case CoreStopFailed(reason=reason):
            return BlockedByStop(reason=reason, backup=backup)
        case CoreStopped():
            return _after_stop(backup, env)
```

`_after_stop` is the bracket. It runs the body, then either performs the final
start (with one retry) or one recovery start. The combination functions are
pure:

```python
def _after_stop(backup: str, env: dict[str, str]) -> DeployOutcome:
    try:
        body = _window_steps(env)
    except BaseException:
        start_core()
        raise

    match body:
        case WindowSucceeded(output=output):
            return _finish_success(backup, output, _start_with_retry())

        case GateBlocked() | PullFailed() | VerifyFailed():
            return _finish_blocked(backup, body, start_core())

        case never:
            assert_never(never)
```

`_start_with_retry` is the only place that retries a failed final start:

```python
def _start_with_retry() -> CoreStartResult:
    match start_core():
        case CoreStarted():
            return CoreStarted()

        case CoreStartFailed(reason=reason):
            _LOGGER.warning("DEPLOY: final start failed, retrying once: %s", reason)
            return start_core()

        case never:
            assert_never(never)
```

If the first final start fails and the retry succeeds, the caller sees
`CoreStarted`. If both fail, it sees `CoreStartFailed` carrying the retry's
reason; the first reason is logged.

```python
def _finish_success(
    backup: str,
    output: str,
    start: CoreStartResult,
) -> DeployOutcome:
    match start:
        case CoreStarted():
            return DeploySucceeded(output=output, backup=backup)

        case CoreStartFailed(reason=reason):
            return BlockedByStart(reason=reason, output=output, backup=backup)

        case never:
            assert_never(never)
```

```python
def _finish_blocked(
    backup: str,
    body: GateBlocked | PullFailed | VerifyFailed,
    restart: CoreStartResult,
) -> DeployOutcome:
    match body:
        case GateBlocked(reason=reason, state=state):
            return BlockedAfterStop(
                reason=reason, state=state, backup=backup, restart=restart
            )

        case PullFailed(reason=reason, output=output):
            return BlockedByPull(
                reason=reason, output=output, backup=backup, restart=restart
            )

        case VerifyFailed(reason=reason, output=output, modified=modified):
            return BlockedByVerify(
                reason=reason,
                output=output,
                modified=modified,
                backup=backup,
                restart=restart,
            )

        case never:
            assert_never(never)
```

`_finish_success` and `_finish_blocked` have no IO, no logging, and no state.
They are covered by small matrices: success/failure × start/restart outcome.

## Printing

Presentation is a pure projection, not part of the outcome:

```python
def describe(outcome: DeployOutcome) -> str:
    match outcome:
        case DeploySucceeded():
            return "ok"
        case BlockedBeforeBackup(reason=reason):
            return f"blocked before backup: {reason}"
        case BlockedByBackup(reason=reason):
            return f"backup failed: {reason}"
        case BlockedByStop(reason=reason):
            return f"core stop failed: {reason}; no restart attempted"
        case BlockedAfterStop(reason=reason, restart=restart):
            return f"{reason}; {_describe_restart(restart)}"
        case BlockedByPull(reason=reason, restart=restart):
            return f"pull failed: {reason}; {_describe_restart(restart)}"
        case BlockedByVerify(reason=reason, restart=restart):
            return f"verify failed: {reason}; {_describe_restart(restart)}"
        case BlockedByStart(reason=reason):
            return f"core start failed: {reason}"
        case never:
            assert_never(never)
```

`_describe_restart` matches `CoreStarted` / `CoreStartFailed`. The route prints
or serializes the result; `describe` stays side-effect free and unit-testable.

## Behavior deltas

This design changed behavior that the old tests pinned. Decisions 1 and 2 are
settled and implemented as described.

1. **One start on blocked exits, not two (decided).** The old code restarted
   explicitly on blocked paths and then restarted again from `finally`. The new
   flow calls `start_core()` exactly once for a `GateBlocked`, `PullFailed`, or
   `VerifyFailed` body outcome. The corresponding tests assert `count == 1`.

2. **One explicit retry after a failed final start (decided, R).** When
   `_window_steps` succeeds, `_start_with_retry()` calls `start_core()`; if that
   fails, it calls `start_core()` once more. A successful retry returns
   `DeploySucceeded`; a second failure returns `BlockedByStart` with the retry's
   reason. The first failure is logged. Blocked-exit recovery still starts only
   once; the retry applies only to the final start.

3. **Exception path.** An unexpected exception after a successful stop still
   triggers one best-effort `start_core()` and then re-raises. The restart result
   is not returned because the exception path exits through the route's
   last-resort catch.

4. **More error detail in JSON.** `reason` is preserved on
   `BlockedBeforeBackup`, `BlockedAfterStop`, `BlockedByPull`, and
   `BlockedByVerify`; `restart` is added to the blocked-after-stop variants.
   These are additive payload changes.

## Publish design (v2c)

Publish commits selected config files and pushes them. It is deliberately
selective: there is no background watcher and no A/D/I/M auto-push policy. The
user chooses whole files, optionally reviews diffs, writes the commit message,
and presses Publish.

### Decisions

- File-level selection only. Hunk-level selection is out of scope.
- Every status entry is selectable: modifications, deletions, and untracked
  files.
- Selecting a file does not require opening its diff. Diffs are lazy-loaded.
- Nothing is selected initially.
- The commit message is editable, prefilled, and required non-empty.
- Published commits use `HA Deploy <ha-deploy@localhost>`.
- No auto-push. v2c has no watcher and no policy enum.
- Existing unpushed commits are pushed too; the UI shows the ahead count.
- A failed push keeps the local commit and offers Retry push.
- A stale preview is rejected; the user must refresh.
- Only selected paths are staged and committed; unrelated staged changes are
  left alone.
- v2c adds no app options and leaves `options`/`schema` empty. The fixed commit
  identity keeps configuration out of this round; `log_level` remains v2d.

### Preview

`GET /publish/preview`:

1. Acquire the shared mutation lock.
2. `git fetch origin`.
3. Read a raw status snapshot: branch, ahead, behind, and every status entry.
4. Return `PublishPreviewBlocked` for fetch/auth/status failure, behind origin,
   diverged branch, or a missing upstream.
5. Return `PublishPreviewReady` with `branch`, `ahead`, `behind`, `files`, and
   `preview_id`. `files` includes every status entry, including untracked
   files. A clean tree is a ready preview with an empty file list; the UI can
   still offer Push when `ahead > 0`.

`preview_id` is a SHA-256 fingerprint over the status output, `HEAD`, the binary
diff of tracked changes, and the content hashes of untracked files. It covers
the snapshot without sending every diff to the browser.

### Diff

`GET /publish/diff?path=...`:

- Reject a path that is not in the current status snapshot.
- Tracked path: `git diff HEAD -- <path>`, so staged and unstaged changes are
  both shown.
- Untracked path: `git diff --no-index -- /dev/null <path>`; exit code 1 is the
  normal result for a difference.
- Binary or unreadable content: `PublishDiffBinary` or `PublishDiffFailed`.
- Otherwise `PublishDiffText(path, diff)`.

The diff endpoint is advisory. Selecting a file never requires fetching its
diff, and publish does not require every selected diff to have been viewed.

### Publish request

`POST /publish` accepts `PublishRequest(paths, message, preview_id)`.

1. Decode at the boundary. Invalid JSON or shape is `PublishRequestInvalid`.
2. Reject an empty path list or an empty commit message.
3. Acquire the shared mutation lock.
4. Recompute the status snapshot and `preview_id`.
5. If the fingerprint differs, return `PublishStale`.
6. Reject any selected path that is no longer present in status.
7. `git add -A -- <paths>`.
8. Commit only those paths:
   `git -c user.name=HA Deploy -c user.email=ha-deploy@localhost commit --only -m <message> -- <paths>`.
9. `git push`.
10. Return `PublishSucceeded` with the branch, commit hash, and number of
    commits pushed.

`git commit --only` keeps unrelated staged changes out of the new commit. If the
commit fails, selected paths may remain staged; the UI refreshes status and
reports the failure. If the push fails after a successful commit, return
`PublishPushFailed(commit, reason)` and leave the commit in place.

### Retry push

`POST /publish/push`:

1. Acquire the shared mutation lock.
2. Fetch origin and read status.
3. Block on fetch/auth/status failure, behind origin, diverged branch, or a
   missing upstream.
4. If `ahead == 0`, return `PushNothing`.
5. `git push`.
6. Return `PushSucceeded` or `PushFailed`.

This handles both a failed Publish push and pre-existing unpushed commits.

### Concurrency and safety

- One process-wide lock serializes deploy, publish, and retry-push.
- The lock is held across fetch, status, stage, commit, and push.
- Publish never runs automatically.
- There is no YAML parse guard or secrets scan in v2c. The user reviews the
  selected file list and can inspect any diff.

### Elm frontend

- Elm 0.19.1, `Browser.element`; no URL routing.
- `init` loads `/status` and `/publish/preview`.
- The model holds status, preview, selected paths, active diff, commit message,
  check result, busy state, and the last result.
- Section names describe the action: **Status**, **Commit & push**,
  **Check config**, **Pull & restart**. Each header has a one-line description.
- The commit & push panel renders the file list with status and path, a checkbox
  per file, and Select all / Select none.
- Clicking a row loads its diff on demand. The checkbox is independent.
- Commit & push is disabled when nothing is selected, the message is empty, a
  request is running, or the preview is stale.
- When `ahead > 0`, the panel states how many existing commits will also be
  pushed.
- `PublishPushFailed` renders Retry push; `PublishStale` renders Refresh.
- The check panel has its own button and shows the pass/fail outcome and log.
  It is independent of pulling and never restarts the core, so it still works
  while Home Assistant is up.
- The pull & restart panel decodes `DeployOutcome`; the backend kind names are
  unchanged.
- The old “Create test file” button is removed from the UI. `POST /create`
  remains until v2d cleanup.
- The custom confirmation modal is v2d; the selection and Commit & push button
  are the explicit confirmation.

### Build and shipping

- Pin Elm 0.19.1.
- Build from `frontend/`:
  `elm make src/Main.elm --optimize --output=../ha_deploy/rootfs/app/web/main.js`.
- Commit the compiled `main.js`.
- Docker copies `rootfs/` only; the image contains no Elm or Node.
- Add a documented build step for frontend changes. The Elm compiler is the
  frontend type check; backend route tests cover the JSON contract.

## Remaining future work (v2d)

- Render `??` as “untracked”.
- Colored grouping of status changes by `kind`.
- Custom confirmation modal instead of the inline publish confirmation.
- Refresh timer.
- `log_level` app option.
- Remove `/debug` and `POST /create` after deploy and publish are settled.

## Testing strategy

- `_start_with_retry`: first start succeeds; first fails and retry succeeds;
  both fail. Assert exactly two `start_core` calls only when the first fails.
- `_finish_success`: pure matrix of `CoreStarted` / `CoreStartFailed` →
  `DeploySucceeded` / `BlockedByStart`.
- `_finish_blocked`: pure matrix of `GateBlocked` / `PullFailed` /
  `VerifyFailed` × restart success/failure.
- `_after_stop`: body success uses the retrying final start; blocked body uses
  exactly one restart; exception path starts once and re-raises.
- `_window_steps`: exact forwarding of `GateBlocked`, `PullFailed`, and
  `VerifyFailed`; success carries the pull output.
- Phase functions: one test per early-return point; assert no later step runs.
- `describe`: exact strings for success, each blocked variant, and both start
  results.
- Publish preview: ready with clean/ahead/files; blocked for fetch, auth,
  status, behind, diverged, and missing upstream.
- Publish diff: tracked, staged-plus-unstaged, untracked, deleted, binary, and
  invalid-path variants.
- Publish request: invalid decode, empty paths, empty message, stale preview,
  missing selected path, selected-only staging, commit failure, push failure,
  and success.
- Retry push: ahead pushes, `PushNothing` at zero ahead, blocked behind/diverged,
  and push failure.
- Route tests: serialization only; no phase logic in `server.py`. Expected
  domain outcomes return `200`; only `RouteCrash` returns `500`.
