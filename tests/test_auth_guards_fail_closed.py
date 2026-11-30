from __future__ import annotations

"""P0 regression: unauthenticated users must not execute legacy data pages."""

import sys
from types import ModuleType
from unittest.mock import Mock, patch

import pytest

from nave_data_client import enforce_existing_app_access
from project_workspace_runtime import apply_existing_login_gate
import project_workspace_runtime as workspace


class DeniedByGate(Exception):
    pass


def _runtime(allowed):
    module = ModuleType("runtime_ui")
    module.require_app_access = Mock(return_value=allowed)
    return module


@pytest.mark.parametrize("allowed", [False, None])
def test_legacy_guard_stops_when_app_gate_denies(allowed):
    fake_st = ModuleType("streamlit")
    fake_st.stop = Mock(side_effect=DeniedByGate)

    with patch.dict(sys.modules, {"runtime_ui": _runtime(allowed), "streamlit": fake_st}):
        with pytest.raises(DeniedByGate):
            enforce_existing_app_access()
        fake_st.stop.assert_called_once_with()


@pytest.mark.parametrize("allowed", [False, None])
def test_project_workspace_guard_stops_when_app_gate_denies(allowed):
    with patch.dict(sys.modules, {"runtime_ui": _runtime(allowed)}):
        with patch.object(workspace.st, "stop", side_effect=DeniedByGate) as stop:
            with pytest.raises(DeniedByGate):
                apply_existing_login_gate()
            stop.assert_called_once_with()


def test_legacy_guard_allows_only_explicit_true():
    runtime = _runtime(True)
    with patch.dict(sys.modules, {"runtime_ui": runtime}):
        enforce_existing_app_access()
    runtime.require_app_access.assert_called_once_with()


def test_workspace_guard_allows_only_explicit_true():
    runtime = _runtime(True)
    with patch.dict(sys.modules, {"runtime_ui": runtime}):
        apply_existing_login_gate()
    runtime.require_app_access.assert_called_once_with()


def test_missing_login_gate_must_not_fail_open():
    with patch.dict(sys.modules, {"runtime_ui": None}):
        with pytest.raises(ModuleNotFoundError):
            enforce_existing_app_access()
        with pytest.raises(ModuleNotFoundError):
            apply_existing_login_gate()
