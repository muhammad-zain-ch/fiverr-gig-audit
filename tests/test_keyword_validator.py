from services.keyword_validator import (
    MAX_KEYWORD_LENGTH,
    normalize_keyword,
    validate_and_normalize_keywords,
    validate_keyword,
)


def test_normalize_trims_and_lowercases():
    assert normalize_keyword("  Claude Code  ") == "claude code"


def test_normalize_collapses_repeated_spaces():
    assert normalize_keyword("claude   code") == "claude code"


def test_normalize_case_insensitive_equivalence():
    variants = ["Claude Code", "claude code", "claude   code", "CLAUDE CODE"]
    normalized = {normalize_keyword(v) for v in variants}
    assert normalized == {"claude code"}


def test_valid_keyword_passes():
    is_valid, reason = validate_keyword("logo design")
    assert is_valid is True
    assert reason is None


def test_rejects_empty_string():
    is_valid, reason = validate_keyword("")
    assert is_valid is False
    assert "empty" in reason.lower()


def test_rejects_whitespace_only_string():
    is_valid, reason = validate_keyword("    ")
    assert is_valid is False
    assert "empty" in reason.lower()


def test_rejects_punctuation_only():
    is_valid, reason = validate_keyword("!!! --- ???")
    assert is_valid is False
    assert "punctuation" in reason.lower()


def test_rejects_extremely_long_phrase():
    long_keyword = "logo design " * 20
    is_valid, reason = validate_keyword(long_keyword)
    assert is_valid is False
    assert "length" in reason.lower()


def test_accepts_keyword_at_max_length():
    keyword = "a" * MAX_KEYWORD_LENGTH
    is_valid, reason = validate_keyword(keyword)
    assert is_valid is True


def test_rejects_malformed_none():
    is_valid, reason = validate_keyword(None)
    assert is_valid is False
    assert "malformed" in reason.lower()


def test_rejects_malformed_non_string():
    is_valid, reason = validate_keyword(12345)
    assert is_valid is False
    assert "malformed" in reason.lower()


def test_does_not_reject_short_ambiguous_keyword():
    is_valid, reason = validate_keyword("ai")
    assert is_valid is True


def test_does_not_reject_keyword_with_numbers():
    is_valid, reason = validate_keyword("3d modeling")
    assert is_valid is True


def test_dedupes_case_and_spacing_variants():
    keywords = ["Claude Code", "claude code", "claude   code", "CLAUDE CODE"]
    validated, warnings = validate_and_normalize_keywords(keywords)
    assert len(validated) == 1
    assert validated[0].display_keyword == "Claude Code"
    assert validated[0].normalized_keyword == "claude code"
    assert len(warnings) == 3
    assert all("duplicate" in w.lower() for w in warnings)


def test_filters_invalid_and_keeps_valid():
    keywords = ["logo design", "", "!!!", "a" * 200, "logo design"]
    validated, warnings = validate_and_normalize_keywords(keywords)
    assert len(validated) == 1
    assert validated[0].display_keyword == "logo design"
    assert len(warnings) == 4


def test_preserves_clean_display_text():
    validated, _ = validate_and_normalize_keywords(["  Claude   Code  "])
    assert validated[0].display_keyword == "Claude Code"
