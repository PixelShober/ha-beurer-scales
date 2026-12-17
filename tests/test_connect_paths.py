"""A hanging or failing path is given up on and another one tried (ADR 0012)."""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest

from custom_components.beurer_scales.protocol import session as session_module
from custom_components.beurer_scales.protocol.errors import (
    PairingFailed,
    ScaleConnectionError,
)


@pytest.fixture(autouse=True)
def short_connect_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_module, "CONNECT_TIMEOUT", 0.05)


def device() -> Any:
    ble = MagicMock()
    ble.address = "AA:BB:CC:DD:EE:01"
    ble.details = {"source": "proxy"}
    return ble


async def test_a_hanging_path_is_abandoned_for_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    client = object()

    async def connect(*_args: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(10)
        return client

    monkeypatch.setattr(session_module, "_connect", connect)

    assert await session_module._connect_any_path(device(), lambda _c: None) is client
    assert calls == 2


async def test_gives_up_after_connect_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def connect(*_args: Any) -> Any:
        nonlocal calls
        calls += 1
        raise ScaleConnectionError("ESP_GATT_ERROR")

    monkeypatch.setattr(session_module, "_connect", connect)

    with pytest.raises(ScaleConnectionError):
        await session_module._connect_any_path(device(), lambda _c: None)
    assert calls == session_module.CONNECT_PATHS


async def test_a_pairing_error_is_not_retried_here(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def connect(*_args: Any) -> Any:
        nonlocal calls
        calls += 1
        raise PairingFailed("error 80")

    monkeypatch.setattr(session_module, "_connect", connect)

    with pytest.raises(PairingFailed):
        await session_module._connect_any_path(device(), lambda _c: None)
    assert calls == 1
