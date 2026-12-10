import json
from pathlib import Path

import pytest

import promptstore
from storage import LocalStorage

SHIPPED_PROMPTS = Path(__file__).resolve().parent.parent / "prompts.txt"


def test_shipped_prompts_are_the_short_guided_read():
    lines = SHIPPED_PROMPTS.read_text(encoding="utf-8").splitlines()
    nonblank = [ln for ln in lines if ln.strip()]
    assert len(nonblank) == 5
    assert len(lines) == len(nonblank)  # no blank lines interleaved


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(str(tmp_path / "store"))


@pytest.fixture
def default_file(tmp_path):
    p = tmp_path / "default.txt"
    p.write_text("First line.\n\nSecond|line.\n", encoding="utf-8")
    return str(p)


def test_key():
    assert promptstore.PROMPTS_KEY == "config/prompts.json"


def test_load_seeds_from_default_and_persists(storage, default_file):
    assert promptstore.load(storage, default_file) == ["First line.", "Second line."]
    assert json.loads(storage.get(promptstore.PROMPTS_KEY)) == ["First line.", "Second line."]


def test_load_prefers_stored_over_default(storage, default_file):
    storage.put(promptstore.PROMPTS_KEY, json.dumps(["Stored."]).encode())
    assert promptstore.load(storage, default_file) == ["Stored."]


def test_save_normalizes_and_drops_blanks(storage):
    out = promptstore.save(storage, ["Call R50 now!", "a|b", "  ", ""])
    assert out == ["Call fifty rand now!", "a b"]
    assert json.loads(storage.get(promptstore.PROMPTS_KEY)) == out


def test_load_after_save(storage, default_file):
    promptstore.save(storage, ["Call R50 now!", "a|b"])
    assert promptstore.load(storage, default_file) == ["Call fifty rand now!", "a b"]
