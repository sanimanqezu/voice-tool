import re
from pathlib import Path

from prompts import load_prompts, split_sentences, to_spoken

PROMPTS_FILE = Path(__file__).resolve().parent.parent / "prompts.txt"


def test_to_spoken_expands_currency():
    assert to_spoken("It costs R50 today.") == "It costs fifty rand today."
    assert to_spoken("Only R1,500!") == "Only one thousand five hundred rand!"
    assert to_spoken("R12.50 each") == "twelve rand fifty cents each"


def test_to_spoken_expands_24_7():
    assert to_spoken("Open 24/7.") == "Open twenty four seven."


def test_to_spoken_keeps_brand_names():
    assert to_spoken("ProtoGen makes Social Agent.") == "ProtoGen makes Social Agent."


def test_to_spoken_percent_ampersand_abbreviations():
    assert to_spoken("Save 20% now") == "Save twenty percent now"
    assert to_spoken("Salt & pepper") == "Salt and pepper"
    assert to_spoken("Dr. Smith vs. Mr. Jones") == "Doctor Smith versus Mister Jones"
    assert to_spoken("e.g. pizza") == "for example pizza"


def test_to_spoken_plain_numbers_and_ordinals():
    assert to_spoken("We have 3 tables") == "We have three tables"
    assert to_spoken("the 1st day") == "the first day"
    assert to_spoken("3.5 stars") == "three point five stars"


def test_to_spoken_normalizes_dashes_ellipsis_and_pipe():
    out = to_spoken("And, uh... you — yes | no")
    assert "..." not in out and "—" not in out and "|" not in out
    assert "-" in out


def test_split_sentences_splits_on_terminal_punctuation():
    text = "It is free! Is it? Yes. Dr. Who agrees."
    assert split_sentences(text) == ["It is free!", "Is it?", "Yes.", "Dr. Who agrees."]


def test_load_prompts_ignores_blank_lines(tmp_path):
    p = tmp_path / "p.txt"
    p.write_text("One.\n\n   \nTwo.\n", encoding="utf-8")
    assert load_prompts(str(p)) == ["One.", "Two."]


def test_load_prompts_strips_pipe(tmp_path):
    p = tmp_path / "p.txt"
    p.write_text("a | b\n", encoding="utf-8")
    assert all("|" not in x for x in load_prompts(str(p)))


def test_generated_prompts_file_is_plain_spoken_text():
    lines = load_prompts(str(PROMPTS_FILE))
    assert len(lines) == 5  # short guided-read capture (was a large generated dataset)
    assert PROMPTS_FILE.read_text(encoding="utf-8").count("|") == 0
    for line in lines:
        assert not re.search(r"[0-9%&/|–—£$]", line), line
        assert not re.search(r"\bR\d", line), line
