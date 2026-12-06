"""
Sentry observability for the GymManager backend.

The SDK is initialized only when SENTRY_DSN is set, so local development and
the test suite never send events. Automatic data collection that could carry
client PII (request bodies, user identity, cookies, query params) is disabled
on purpose: this application stores gym members' personal data.
"""
from __future__ import annotations

import logging
import os

import sentry_sdk
from sentry_sdk.integrations.flask import FlaskIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

# Conservative data collection policy: keep stack traces and request metadata,
# drop anything that may carry personal data from clients or payments.
_DATA_COLLECTION_PII_OFF = {
    "user_info": False,
    "http_bodies": [],
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "queues": False,
    "http_headers": {
        "request": {
            "mode": "denylist",
            "terms": [
                "forwarded",
                "-ip",
                "remote-",
                "via",
                "-user",
                "authorization",
                "cookie",
                "token",
            ],
        },
    },
    "cookies": {
        "mode": "denylist",
        "terms": ["forwarded", "-ip", "remote-", "via", "-user", "session", "auth", "token"],
    },
    "url_query_params": {
        "mode": "denylist",
        "terms": ["forwarded", "-ip", "remote-", "via", "-user", "token", "email", "phone", "search"],
    },
}


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def init_observability(service_name: str = "gymmanager-backend") -> bool:
    """Initialize Sentry once per process.

    Returns True when the SDK was enabled, False when no DSN is configured.
    """
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return False

    sentry_sdk.init(
        dsn=dsn,
        integrations=[
            FlaskIntegration(),
            # Every logger.error(...) becomes a Sentry event, including the ones
            # that route handlers catch and turn into JSON responses.
            LoggingIntegration(event_level=logging.ERROR),
        ],
        server_name=service_name,
        environment=os.environ.get(
            "SENTRY_ENVIRONMENT", os.environ.get("FLASK_ENV", "development")
        ),
        release=os.environ.get("SENTRY_RELEASE")
        or os.environ.get("RENDER_GIT_COMMIT")
        or None,
        traces_sample_rate=_float_env("SENTRY_TRACES_SAMPLE_RATE", 0.0),
        max_request_body_size="never",
        data_collection=_DATA_COLLECTION_PII_OFF,
    )
    return True


def capture_error(error: BaseException, **extra) -> None:
    """Capture an exception that a route handles and turns into a response."""
    with sentry_sdk.new_scope() as scope:
        for key, value in extra.items():
            scope.set_extra(key, value)
        sentry_sdk.capture_exception(error)
