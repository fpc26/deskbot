"""Wake-phrase matching for Vosk keyword spotting."""

from __future__ import annotations

import re

_NON_ALNUM = re.compile(r"[^a-z0-9\s]+")


def normalize(text: str) -> str:
    lowered = (text or "").lower()
    cleaned = _NON_ALNUM.sub(" ", lowered)
    return " ".join(cleaned.split())


def phrase_detected(heard: str, phrase: str) -> bool:
    needle = normalize(phrase)
    haystack = normalize(heard)
    if not needle or not haystack:
        return False
    if needle in haystack:
        return True
    needle_words = needle.split()
    hay_words = haystack.split()
    if len(hay_words) < len(needle_words):
        return False
    for index in range(len(hay_words) - len(needle_words) + 1):
        if hay_words[index : index + len(needle_words)] == needle_words:
            return True
    return False


def strip_phrase(heard: str, phrase: str) -> str:
    haystack = normalize(heard)
    needle = normalize(phrase)
    if needle and haystack.startswith(needle):
        return haystack[len(needle) :].strip()
    return haystack
