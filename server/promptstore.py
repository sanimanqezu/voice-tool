"""B2-backed teleprompter list, seeded once from the shipped prompts.txt."""
import json

from prompts import load_prompts, to_spoken

PROMPTS_KEY = "config/prompts.json"


def _key(prefix: str = "") -> str:
    """Storage key for a tenant's prompt list. `prefix` namespaces it to one
    account (e.g. "accounts/<id>/"); the default empty prefix keeps the legacy
    global key for callers that have no account context."""
    return prefix + PROMPTS_KEY


def _write(storage, lines: list[str], prefix: str = "") -> None:
    storage.put(_key(prefix), json.dumps(lines, ensure_ascii=False).encode("utf-8"))


def load(storage, default_path: str, prefix: str = "") -> list[str]:
    key = _key(prefix)
    if storage.exists(key):
        return json.loads(storage.get(key).decode("utf-8"))
    lines = load_prompts(default_path)
    _write(storage, lines, prefix)
    return lines


def save(storage, lines: list[str], prefix: str = "") -> list[str]:
    cleaned = []
    for line in lines:
        text = to_spoken(str(line).replace("|", " "))
        if text:
            cleaned.append(text)
    _write(storage, cleaned, prefix)
    return cleaned
