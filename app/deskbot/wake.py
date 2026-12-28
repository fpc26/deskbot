"""Wake-phrase matching for Vosk keyword spotting."""

from __future__ import annotations

import json
import re

_NON_ALNUM = re.compile(r"[^a-z0-9\s]+")

# vosk-model-small-en-us-0.15 has no "deskbot" token, so the recognizer emits
# nearby words. Grammar spotting uses the in-vocabulary forms plus [unk].
WAKE_VARIANTS = (
    "hey desk bot",
    "hey desk but",
    "hey desk got",
    "a desk bot",
    "a desk but",
    "a desk got",
    "desk bot",
    "desk but",
    "desk got",
    "hey deskbot",
    "deskbot",
)
GRAMMAR_PHRASES = (
    "hey desk bot",
    "hey desk but",
    "hey desk got",
    "a desk bot",
    "a desk but",
    "a desk got",
    "desk bot",
    "desk but",
    "desk got",
)


def normalize(text: str) -> str:
    lowered = (text or "").lower()
    cleaned = _NON_ALNUM.sub(" ", lowered)
    return " ".join(cleaned.split())


def _variants_for(phrase: str) -> tuple[str, ...]:
    needle = normalize(phrase)
    if needle in ("", "hey deskbot", "hey desk bot"):
        ordered: list[str] = []
        if needle:
            ordered.append(needle)
        for variant in WAKE_VARIANTS:
            if variant not in ordered:
                ordered.append(variant)
        return tuple(ordered)
    return (needle,) if needle else ()


def phrase_detected(heard: str, phrase: str) -> bool:
    haystack = normalize(heard)
    if not haystack:
        return False
    hay_words = haystack.split()
    for needle in _variants_for(phrase):
        if not needle:
            continue
        if needle in haystack:
            return True
        needle_words = needle.split()
        if len(hay_words) < len(needle_words):
            continue
        for index in range(len(hay_words) - len(needle_words) + 1):
            if hay_words[index : index + len(needle_words)] == needle_words:
                return True
    return False


def strip_phrase(heard: str, phrase: str) -> str:
    haystack = normalize(heard)
    variants = sorted(_variants_for(phrase), key=len, reverse=True)
    for needle in variants:
        if needle and haystack.startswith(needle):
            return haystack[len(needle) :].strip()
        if needle and needle in haystack:
            return haystack.replace(needle, " ", 1).strip()
    return haystack


def wake_grammar(phrase: str = "hey deskbot") -> str:
    phrases: list[str] = []
    needle = normalize(phrase)
    if needle and needle not in ("hey deskbot", "hey desk bot") and "deskbot" not in needle:
        phrases.append(needle)
    for item in GRAMMAR_PHRASES:
        if item not in phrases:
            phrases.append(item)
    phrases.append("[unk]")
    return json.dumps(phrases)
