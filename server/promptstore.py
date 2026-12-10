"""B2-backed teleprompter list, seeded once from the shipped prompts.txt."""
import json

from prompts import load_prompts, to_spoken

PROMPTS_KEY = "config/prompts.json"


def _write(storage, lines: list[str]) -> None:
    storage.put(PROMPTS_KEY, json.dumps(lines, ensure_ascii=False).encode("utf-8"))


def load(storage, default_path: str) -> list[str]:
    if storage.exists(PROMPTS_KEY):
        return json.loads(storage.get(PROMPTS_KEY).decode("utf-8"))
    lines = load_prompts(default_path)
    _write(storage, lines)
    return lines


def save(storage, lines: list[str]) -> list[str]:
    cleaned = []
    for line in lines:
        text = to_spoken(str(line).replace("|", " "))
        if text:
            cleaned.append(text)
    _write(storage, cleaned)
    return cleaned
