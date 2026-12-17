import pytest

import avatar_status
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


def test_not_ready_without_worker(storage):
    assert avatar_status.status(storage, "a", now=100.0) == {"ready": False, "worker_online": False}


def test_ready_when_fresh_and_engine_ready(storage):
    avatar_status.register(storage, "a", now=100.0, engine_ready=True)
    s = avatar_status.status(storage, "a", now=110.0)
    assert s["ready"] is True and s["worker_online"] is True


def test_online_but_not_ready_when_engine_unavailable(storage):
    avatar_status.register(storage, "a", now=100.0, engine_ready=False)
    s = avatar_status.status(storage, "a", now=110.0)
    assert s["ready"] is False and s["worker_online"] is True


def test_stale_heartbeat_is_not_ready(storage):
    avatar_status.register(storage, "a", now=100.0, engine_ready=True)
    s = avatar_status.status(storage, "a", now=100.0 + avatar_status.DEFAULT_TTL + 1)
    assert s["ready"] is False and s["worker_online"] is False


def test_status_is_account_isolated(storage):
    avatar_status.register(storage, "a", now=100.0, engine_ready=True)
    assert avatar_status.status(storage, "b", now=110.0)["ready"] is False
