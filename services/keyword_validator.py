import re
from dataclasses import dataclass

MAX_KEYWORD_LENGTH = 80
_WHITESPACE_RE = re.compile(r"\s+")
_HAS_ALPHANUMERIC_RE = re.compile(r"[a-zA-Z0-9]")


@dataclass
class ValidatedKeyword:
    display_keyword: str
    normalized_keyword: str


def clean_display_text(keyword: str) -> str:
    return _WHITESPACE_RE.sub(" ", keyword.strip())


def normalize_keyword(keyword: str) -> str:
    return clean_display_text(keyword).lower()


def is_punctuation_only(keyword: str) -> bool:
    return not _HAS_ALPHANUMERIC_RE.search(keyword)


def validate_keyword(keyword: str) -> tuple[bool, str | None]:
    if keyword is None:
        return False, "Keyword is malformed (None)"
    if not isinstance(keyword, str):
        return False, "Keyword is malformed (not a string)"

    cleaned = clean_display_text(keyword)

    if not cleaned:
        return False, "Keyword is empty"
    if is_punctuation_only(cleaned):
        return False, "Keyword is punctuation-only"
    if len(cleaned) > MAX_KEYWORD_LENGTH:
        return False, f"Keyword exceeds maximum length of {MAX_KEYWORD_LENGTH} characters"

    return True, None


def validate_and_normalize_keywords(
    keywords: list[str],
) -> tuple[list[ValidatedKeyword], list[str]]:
    validated: list[ValidatedKeyword] = []
    warnings: list[str] = []
    seen_normalized: set[str] = set()

    for raw_keyword in keywords:
        is_valid, reason = validate_keyword(raw_keyword)
        if not is_valid:
            warnings.append(f"Rejected '{raw_keyword}': {reason}")
            continue

        display = clean_display_text(raw_keyword)
        normalized = normalize_keyword(raw_keyword)

        if normalized in seen_normalized:
            warnings.append(f"Rejected '{raw_keyword}': duplicate normalized keyword")
            continue

        seen_normalized.add(normalized)
        validated.append(ValidatedKeyword(display_keyword=display, normalized_keyword=normalized))

    return validated, warnings
