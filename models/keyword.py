from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


class KeywordCandidate(BaseModel):
    keyword: str
    seed_query: str
    source: str


class FiverrSuggestion(BaseModel):
    keyword: str
    normalized_keyword: str = ""
    position: int
    seed_query: str = ""


class FiverrCategoryHint(BaseModel):
    keyword: str
    category: str
    position: int = 0
    seed_query: str = ""


class FiverrAutocompleteResult(BaseModel):
    seed_query: str
    suggestions: list["FiverrSuggestion"] = Field(default_factory=list)
    category_hints: list["FiverrCategoryHint"] = Field(default_factory=list)
    status: str
    warnings: list[str] = Field(default_factory=list)


class KeywordResult(BaseModel):
    keyword: str
    normalized_keyword: str
    category: Optional[str] = None
    source: str
    live_verified: bool = False
    fiverr_position: Optional[int] = None
    seed_query: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    notes: Optional[str] = None


class ResearchResult(BaseModel):
    niche: str
    requested_count: int
    keywords: list[KeywordResult] = Field(default_factory=list)
    category_hints: list[FiverrCategoryHint] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: str
    warnings: list[str] = Field(default_factory=list)
