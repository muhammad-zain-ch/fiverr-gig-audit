from datetime import datetime

import pytest
from pydantic import ValidationError

from models.keyword import (
    FiverrCategoryHint,
    FiverrSuggestion,
    KeywordCandidate,
    KeywordResult,
    ResearchResult,
)


def test_keyword_candidate_valid():
    candidate = KeywordCandidate(keyword="logo design", seed_query="logo", source="ollama")
    assert candidate.keyword == "logo design"


def test_keyword_candidate_missing_field():
    with pytest.raises(ValidationError):
        KeywordCandidate(keyword="logo design", seed_query="logo")


def test_fiverr_suggestion_valid():
    suggestion = FiverrSuggestion(keyword="logo design", position=1)
    assert suggestion.position == 1


def test_fiverr_category_hint_valid():
    hint = FiverrCategoryHint(keyword="logo design", category="Graphics & Design")
    assert hint.category == "Graphics & Design"


def test_keyword_result_defaults():
    result = KeywordResult(
        keyword="logo design",
        normalized_keyword="logo-design",
        source="fiverr_autocomplete",
        seed_query="logo",
    )
    assert result.live_verified is False
    assert result.fiverr_position is None
    assert result.category is None
    assert result.notes is None
    assert isinstance(result.created_at, datetime)


def test_keyword_result_full():
    result = KeywordResult(
        keyword="logo design",
        normalized_keyword="logo-design",
        category="Graphics & Design",
        source="fiverr_autocomplete",
        live_verified=True,
        fiverr_position=2,
        seed_query="logo",
        notes="high volume",
    )
    assert result.live_verified is True
    assert result.fiverr_position == 2
    assert result.notes == "high volume"


def test_keyword_result_missing_required_field():
    with pytest.raises(ValidationError):
        KeywordResult(
            normalized_keyword="logo-design",
            source="fiverr_autocomplete",
            seed_query="logo",
        )


def test_research_result_defaults():
    result = ResearchResult(niche="graphic design", requested_count=10, status="completed")
    assert result.keywords == []
    assert result.category_hints == []
    assert result.warnings == []
    assert isinstance(result.generated_at, datetime)


def test_research_result_with_nested_models():
    keyword_result = KeywordResult(
        keyword="logo design",
        normalized_keyword="logo-design",
        source="fiverr_autocomplete",
        seed_query="logo",
    )
    hint = FiverrCategoryHint(keyword="logo design", category="Graphics & Design")
    result = ResearchResult(
        niche="graphic design",
        requested_count=1,
        keywords=[keyword_result],
        category_hints=[hint],
        status="completed",
        warnings=["low match count"],
    )
    assert len(result.keywords) == 1
    assert result.keywords[0].keyword == "logo design"
    assert result.category_hints[0].category == "Graphics & Design"
    assert result.warnings == ["low match count"]


def test_research_result_missing_required_field():
    with pytest.raises(ValidationError):
        ResearchResult(requested_count=10, status="completed")
