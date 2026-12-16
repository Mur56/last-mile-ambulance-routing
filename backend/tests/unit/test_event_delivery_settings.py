from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from backend.app.settings import Settings


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("valkey_connect_timeout_s", 0),
        ("valkey_connect_timeout_s", 31),
        ("valkey_socket_timeout_s", 0),
        ("valkey_socket_timeout_s", 31),
        ("valkey_relay_poll_interval_s", 0),
        ("valkey_relay_poll_interval_s", 61),
        ("valkey_retry_base_s", 0),
        ("valkey_retry_base_s", 61),
        ("valkey_retry_max_s", 0),
        ("valkey_retry_max_s", 3_601),
        ("valkey_outbox_batch_size", 0),
        ("valkey_outbox_batch_size", 1_001),
        ("valkey_stream_maxlen", 0),
        ("valkey_stream_maxlen", 1_000_001),
    ],
)
def test_valkey_numeric_configuration_is_bounded(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_valkey_retry_ceiling_cannot_be_below_base_delay() -> None:
    with pytest.raises(ValidationError, match="VALKEY_RETRY_MAX_S"):
        Settings(
            _env_file=None,
            valkey_retry_base_s=10,
            valkey_retry_max_s=5,
        )


@pytest.mark.parametrize(
    "url",
    [
        "redis://valkey-events:6379/0",
        "valkey://user:password@valkey-events:6379/0",
        "valkey://valkey-events:6379/1",
        "valkey://valkey-events:6379/0?decode=true",
        "valkey:///0",
    ],
)
@pytest.mark.parametrize("field", ["valkey_events_url", "valkey_ephemeral_url"])
def test_valkey_url_rejects_unsafe_or_wrong_destinations(url: str, field: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: url})


def test_valkey_event_configuration_is_reported_without_exposing_url() -> None:
    settings = Settings(
        _env_file=None,
        valkey_events_url="valkeys://valkey-events.internal:6379/0",
        valkey_ephemeral_url="valkeys://valkey-ephemeral.internal:6379/0",
        valkey_stream_key="domain-events:v1:test",
    )

    summary: dict[str, Any] = settings.safe_summary()
    assert summary["event_delivery_configured"] is True
    assert summary["event_delivery_stream"] == "domain-events:v1:test"
    assert summary["websocket_ticket_store_configured"] is True
    assert "valkey_events_url" not in summary
    assert "valkey-events.internal" not in str(summary)
    assert "valkey-ephemeral.internal" not in str(summary)
