"""Unit tests for the Sentry observability module."""
from utils import observability


def test_init_is_noop_without_dsn(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert observability.init_observability() is False


def test_capture_error_is_safe_without_initialized_sdk():
    try:
        raise ValueError("boom")
    except ValueError as error:
        observability.capture_error(error, endpoint="unit-test")


def test_data_collection_disables_personal_data():
    policy = observability._DATA_COLLECTION_PII_OFF
    assert policy["user_info"] is False
    assert policy["http_bodies"] == []
