"""Detect the primary language of document text (US-87).

Uses script heuristics for non-Latin writing systems, then langdetect for
Latin-script text. Returns ISO 639-1 codes (zh for Chinese variants).
"""

from __future__ import annotations

import re
from collections import Counter

from langdetect import DetectorFactory, LangDetectException, detect_langs

# Deterministic langdetect results across workers.
DetectorFactory.seed = 0

_MIN_CHARS = 24
_LATIN_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}")

# Prefer these when langdetect is close between a few Latin languages.
_DISPLAY_NAMES = {
    "en": "English",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "it": "Italian",
    "ru": "Russian",
    "ar": "Arabic",
    "hi": "Hindi",
    "nl": "Dutch",
    "pl": "Polish",
    "tr": "Turkish",
    "vi": "Vietnamese",
    "th": "Thai",
    "sv": "Swedish",
    "uk": "Ukrainian",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "el": "Greek",
    "he": "Hebrew",
    "id": "Indonesian",
    "ms": "Malay",
    "fi": "Finnish",
    "da": "Danish",
    "no": "Norwegian",
}


def language_display_name(code: str | None) -> str | None:
    if not code:
        return None
    normalized = normalize_language(code)
    if normalized is None:
        return None
    return _DISPLAY_NAMES.get(normalized, normalized)


def normalize_language(code: str | None) -> str | None:
    if not code:
        return None
    value = code.strip().lower().replace("_", "-")
    if not value:
        return None
    if value.startswith("zh"):
        return "zh"
    primary = value.split("-", 1)[0]
    return primary or None


def detect_language(text: str | None) -> str | None:
    """Return an ISO 639-1 language code, or None when text is too thin."""
    if not text:
        return None
    compact = " ".join(text.split())
    if len(compact) < _MIN_CHARS:
        return _detect_by_script(compact)

    script = _detect_by_script(compact)
    if script and script != "en":
        return script

    try:
        guesses = detect_langs(compact)
    except LangDetectException:
        return script

    if not guesses:
        return script

    top = normalize_language(guesses[0].lang)
    if top is None:
        return script
    # Short Latin snippets are noisy; require a modest confidence.
    if guesses[0].prob < 0.55 and script is None:
        return None
    return top


def detect_language_from_texts(texts: list[str]) -> str | None:
    """Majority language across several text samples (pages or regions)."""
    votes: Counter[str] = Counter()
    for text in texts:
        code = detect_language(text)
        if code:
            votes[code] += 1
    if not votes:
        joined = "\n".join(t for t in texts if t and t.strip())
        return detect_language(joined)
    return votes.most_common(1)[0][0]


def _detect_by_script(text: str) -> str | None:
    if not text:
        return None
    counts = Counter()
    for char in text:
        code = ord(char)
        if 0x3040 <= code <= 0x30FF or 0x31F0 <= code <= 0x31FF:
            counts["ja"] += 2
        elif 0xAC00 <= code <= 0xD7AF or 0x1100 <= code <= 0x11FF:
            counts["ko"] += 2
        elif 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF:
            counts["zh"] += 1
        elif 0x0600 <= code <= 0x06FF or 0x0750 <= code <= 0x077F:
            counts["ar"] += 2
        elif 0x0400 <= code <= 0x04FF:
            counts["ru"] += 2
        elif 0x0900 <= code <= 0x097F:
            counts["hi"] += 2
        elif 0x0E00 <= code <= 0x0E7F:
            counts["th"] += 2
        elif 0x0370 <= code <= 0x03FF:
            counts["el"] += 2
        elif 0x0590 <= code <= 0x05FF:
            counts["he"] += 2
        elif char.isalpha() and char.isascii():
            counts["latin"] += 1

    if not counts:
        return None

    # Japanese often mixes kana with kanji; prefer ja when kana is present.
    if counts["ja"] >= 3:
        return "ja"
    if counts["ko"] >= 3:
        return "ko"
    if counts["zh"] >= 8 and counts["zh"] >= counts["latin"]:
        return "zh"
    if counts["ar"] >= 3:
        return "ar"
    if counts["ru"] >= 3:
        return "ru"
    if counts["hi"] >= 3:
        return "hi"
    if counts["th"] >= 3:
        return "th"
    if counts["el"] >= 3:
        return "el"
    if counts["he"] >= 3:
        return "he"
    if counts["latin"] >= 12 or len(_LATIN_WORD.findall(text)) >= 4:
        return "en"
    return None
