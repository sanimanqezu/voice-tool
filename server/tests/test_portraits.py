import pytest

import portraits
import avatar_audio
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


# --- portraits ---

def test_save_list_get_portrait(storage):
    rec = portraits.save_portrait(storage, "a", data=b"\x89PNG..", ext="png",
                                  content_type="image/png", now=1.0)
    assert rec["ext"] == "png" and rec["content_type"] == "image/png"
    assert [p["id"] for p in portraits.list_portraits(storage, "a")] == [rec["id"]]
    data, ctype = portraits.get_portrait(storage, "a", rec["id"])
    assert data == b"\x89PNG.." and ctype == "image/png"


def test_delete_portrait(storage):
    rec = portraits.save_portrait(storage, "a", data=b"\xff\xd8\xff", ext="jpg",
                                  content_type="image/jpeg", now=1.0)
    portraits.delete_portrait(storage, "a", rec["id"])
    assert portraits.list_portraits(storage, "a") == []
    with pytest.raises(KeyError):
        portraits.get_portrait(storage, "a", rec["id"])


def test_portraits_are_account_isolated(storage):
    rec = portraits.save_portrait(storage, "a", data=b"\x89PNG", ext="png",
                                  content_type="image/png", now=1.0)
    assert portraits.list_portraits(storage, "b") == []
    with pytest.raises(KeyError):
        portraits.get_portrait(storage, "b", rec["id"])


def test_get_missing_portrait_raises(storage):
    with pytest.raises(KeyError):
        portraits.get_portrait(storage, "a", "nope")


# --- uploaded driving audio ---

def test_save_and_get_upload(storage):
    aid = avatar_audio.save_upload(storage, "a", b"RIFFwav", now=1.0)
    assert avatar_audio.get_upload(storage, "a", aid) == b"RIFFwav"


def test_upload_is_account_isolated(storage):
    aid = avatar_audio.save_upload(storage, "a", b"RIFFwav", now=1.0)
    with pytest.raises(KeyError):
        avatar_audio.get_upload(storage, "b", aid)
