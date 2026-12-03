"""Tests for core start/stop/check outcome mapping."""

import ha_core
import supervisor


def fake_supervisor(outcome):
    def handler(method, path, body, timeout):
        return outcome

    return handler


# --- stop / start -------------------------------------------------------------


def test_stop_ok(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorOk(code=200, body={"result": "ok"})),
    )
    assert ha_core.stop_core() == ha_core.CoreStopped()


def test_stop_api_error(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorError(code=502, body={"result": "error"})),
    )
    outcome = ha_core.stop_core()
    assert isinstance(outcome, ha_core.CoreStopFailed)
    assert "502" in outcome.reason


def test_stop_2xx_unexpected_body_fails(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorBodyMismatch(code=200, raw="weird")),
    )
    outcome = ha_core.stop_core()
    assert isinstance(outcome, ha_core.CoreStopFailed)
    assert "non-JSON" in outcome.reason


def test_stop_unreachable(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorUnreachable(reason="timeout")),
    )
    outcome = ha_core.stop_core()
    assert isinstance(outcome, ha_core.CoreStopFailed)
    assert "unreachable" in outcome.reason


def test_start_ok(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorOk(code=200, body={"result": "ok"})),
    )
    assert ha_core.start_core() == ha_core.CoreStarted()


def test_start_api_error(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorError(code=500, body={"result": "error"})),
    )
    outcome = ha_core.start_core()
    assert isinstance(outcome, ha_core.CoreStartFailed)
    assert "500" in outcome.reason


def test_start_unreachable(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorUnreachable(reason="timeout")),
    )
    outcome = ha_core.start_core()
    assert isinstance(outcome, ha_core.CoreStartFailed)
    assert "unreachable" in outcome.reason


# --- check --------------------------------------------------------------------


def test_check_ok(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(
            supervisor.SupervisorOk(code=200, body={"result": "ok", "data": {}})
        ),
    )
    assert ha_core.check_core() == ha_core.CoreCheckPassed()


def test_check_api_error_carries_message(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(
            supervisor.SupervisorError(
                code=400,
                body={"result": "error", "message": "Invalid config for [sensor]"},
            )
        ),
    )
    outcome = ha_core.check_core()
    assert isinstance(outcome, ha_core.CoreCheckFailed)
    assert "400" in outcome.reason
    assert "Invalid config for [sensor]" in outcome.reason


def test_check_api_error_without_message_uses_body(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorError(code=500, body={"result": "error"})),
    )
    outcome = ha_core.check_core()
    assert isinstance(outcome, ha_core.CoreCheckFailed)
    assert "500" in outcome.reason
    assert "result" in outcome.reason


def test_check_2xx_unexpected_body_fails(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorBodyMismatch(code=200, raw="weird")),
    )
    outcome = ha_core.check_core()
    assert isinstance(outcome, ha_core.CoreCheckFailed)
    assert "non-JSON" in outcome.reason


def test_check_unreachable(monkeypatch):
    monkeypatch.setattr(
        supervisor,
        "supervisor_request",
        fake_supervisor(supervisor.SupervisorUnreachable(reason="timeout")),
    )
    outcome = ha_core.check_core()
    assert isinstance(outcome, ha_core.CoreCheckFailed)
    assert "unreachable" in outcome.reason
