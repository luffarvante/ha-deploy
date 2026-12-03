"""Home Assistant core control: start, stop, and config check.

This module owns the core control boundary and its outcomes. It knows nothing
about git or the deploy flow.
"""

import logging
from typing import Annotated, Literal

from pydantic import BaseModel, Field, JsonValue
import supervisor
from typing_extensions import assert_never

_LOGGER = logging.getLogger(__name__)


class CoreStopped(BaseModel):
    """POST /core/stop answered 2xx."""

    kind: Literal["core-stopped"] = "core-stopped"


class CoreStopFailed(BaseModel):
    """the core could not be stopped; reason carries the detail."""

    kind: Literal["core-stop-failed"] = "core-stop-failed"
    reason: str


CoreStopResult = Annotated[
    CoreStopped | CoreStopFailed,
    Field(discriminator="kind"),
]


def stop_core() -> CoreStopResult:
    """POST /core/stop - synchronous control call (2xx == stopped, no polling)."""
    match supervisor.supervisor_request("POST", "/core/stop", None, timeout=30):
        case supervisor.SupervisorOk():
            return CoreStopped()
        case supervisor.SupervisorError(code=code, body=body):
            _LOGGER.error("DEPLOY: stop failed code=%s body=%s", code, body)
            return CoreStopFailed(reason=f"core stop returned {code}: {body}")
        case supervisor.SupervisorBodyMismatch(code=code, raw=raw):
            _LOGGER.error(
                "DEPLOY: stop failed code=%s with non-JSON body %r", code, raw
            )
            return CoreStopFailed(
                reason=f"core stop returned {code} with a non-JSON body: {raw}"
            )
        case supervisor.SupervisorUnreachable(reason=reason):
            _LOGGER.error("DEPLOY: stop failed, unreachable: %s", reason)
            return CoreStopFailed(reason=f"core stop unreachable: {reason}")
        case never:
            assert_never(never)


class CoreStarted(BaseModel):
    """POST /core/start answered 2xx."""

    kind: Literal["core-started"] = "core-started"


class CoreStartFailed(BaseModel):
    """the core could not be started; reason carries the detail."""

    kind: Literal["core-start-failed"] = "core-start-failed"
    reason: str


CoreStartResult = Annotated[
    CoreStarted | CoreStartFailed,
    Field(discriminator="kind"),
]


def start_core() -> CoreStartResult:
    """POST /core/start - synchronous control call (2xx == started, no polling)."""
    match supervisor.supervisor_request("POST", "/core/start", None, timeout=30):
        case supervisor.SupervisorOk():
            return CoreStarted()
        case supervisor.SupervisorError(code=code, body=body):
            _LOGGER.error("DEPLOY: start failed code=%s body=%s", code, body)
            return CoreStartFailed(reason=f"core start returned {code}: {body}")
        case supervisor.SupervisorBodyMismatch(code=code, raw=raw):
            _LOGGER.error(
                "DEPLOY: start failed code=%s with non-JSON body %r", code, raw
            )
            return CoreStartFailed(
                reason=f"core start returned {code} with a non-JSON body: {raw}"
            )
        case supervisor.SupervisorUnreachable(reason=reason):
            _LOGGER.error("DEPLOY: start failed, unreachable: %s", reason)
            return CoreStartFailed(reason=f"core start unreachable: {reason}")
        case never:
            assert_never(never)


class CoreCheckPassed(BaseModel):
    """POST /core/check answered 2xx: the configuration is valid."""

    kind: Literal["core-check-passed"] = "core-check-passed"


class CoreCheckFailed(BaseModel):
    """the configuration check failed; reason carries the check log."""

    kind: Literal["core-check-failed"] = "core-check-failed"
    reason: str


CoreCheckResult = Annotated[
    CoreCheckPassed | CoreCheckFailed,
    Field(discriminator="kind"),
]


class CoreCheckRouteCrash(BaseModel):
    """the check route raised unexpectedly; last-resort 500 payload."""

    kind: Literal["core-check-route-crash"] = "core-check-route-crash"
    reason: str


def _error_reason(action: str, code: int, body: JsonValue) -> str:
    """Use the Supervisor's message when present; otherwise show the body."""
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, str):
            return f"{action} returned {code}: {message}"
    return f"{action} returned {code}: {body}"


def check_core() -> CoreCheckResult:
    """POST /core/check - validate config without restarting the core.

    The Supervisor puts the check log in the error body's `message` field on
    failure; success carries no log.
    """
    match supervisor.supervisor_request("POST", "/core/check", None, timeout=120):
        case supervisor.SupervisorOk():
            return CoreCheckPassed()
        case supervisor.SupervisorError(code=code, body=body):
            _LOGGER.error("CHECK: config check failed code=%s body=%s", code, body)
            return CoreCheckFailed(reason=_error_reason("config check", code, body))
        case supervisor.SupervisorBodyMismatch(code=code, raw=raw):
            _LOGGER.error(
                "CHECK: config check failed code=%s with non-JSON body %r", code, raw
            )
            return CoreCheckFailed(
                reason=f"config check returned {code} with a non-JSON body: {raw}"
            )
        case supervisor.SupervisorUnreachable(reason=reason):
            _LOGGER.error("CHECK: config check unreachable: %s", reason)
            return CoreCheckFailed(reason=f"config check unreachable: {reason}")
        case never:
            assert_never(never)
