"""Shared test fixtures.

The in-memory per-IP rate limiter in serve.py keeps state at module scope, so
it persists across tests that reuse the same app (all from the TestClient's one
IP). Reset it before each test so one test's requests never exhaust another's
budget. No-op if serve cannot be imported yet.
"""
import pytest


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    try:
        import serve
    except Exception:
        yield
        return
    serve._reset_rate_limits()
    yield
    serve._reset_rate_limits()
