"""Unit tests for document language detection (US-87)."""

from app.pipeline.language import (
    detect_language,
    detect_language_from_texts,
    language_display_name,
    normalize_language,
)


def test_normalize_chinese_variants():
    assert normalize_language("zh-cn") == "zh"
    assert normalize_language("zh_TW") == "zh"
    assert normalize_language("EN") == "en"


def test_detect_english_from_latin_text():
    text = (
        "As a user, I would like the system to detect document language "
        "and use the appropriate OCR model for each uploaded file."
    )
    assert detect_language(text) == "en"


def test_detect_chinese_from_han_script():
    text = "这是一个用于测试中文语言检测的示例文档，包含足够的汉字以便可靠识别。"
    assert detect_language(text) == "zh"


def test_detect_japanese_when_kana_present():
    text = "これは日本語のテストです。ひらがなとカタカナが含まれています。"
    assert detect_language(text) == "ja"


def test_detect_korean_hangul():
    text = "이것은 한국어 문서입니다. 언어 감지를 위한 충분한 한글 텍스트입니다."
    assert detect_language(text) == "ko"


def test_detect_language_from_texts_majority():
    assert (
        detect_language_from_texts(
            [
                "这是中文页面一的内容，用来做语言检测。",
                "这是中文页面二的内容，继续检测语言。",
                "Short EN",
            ]
        )
        == "zh"
    )


def test_short_text_returns_none_or_script_guess():
    assert detect_language("hi") is None


def test_language_display_name():
    assert language_display_name("zh") == "Chinese"
    assert language_display_name("en") == "English"
