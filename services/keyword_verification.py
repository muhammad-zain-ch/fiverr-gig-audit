import asyncio
import random
from dataclasses import dataclass, field

from config.settings import Settings, load_settings
from integrations.workbook_adapter import (
    KeywordWriteEntry,
    load_workbook_safely,
    read_keyword_summary_rows,
)
from models.keyword import FiverrAutocompleteResult, FiverrCategoryHint, FiverrSuggestion
from services.fiverr_autocomplete import collect_fiverr_autocomplete

_VERIFIED_YES = "yes"


@dataclass
class VerificationPlan:
    seed_rows_processed: int = 0
    suggestions_found: int = 0
    category_hints_found: int = 0
    exact_matches: int = 0
    new_suggestions: int = 0
    entries: list[KeywordWriteEntry] = field(default_factory=list)
    seed_statuses: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def select_seed_queries(
    niche: str | None, all_pending: bool, settings: Settings | None = None
) -> list[str]:
    settings = settings or load_settings()

    if not all_pending:
        cleaned_niche = (niche or "").strip()
        return [cleaned_niche] if cleaned_niche else []

    workbook = load_workbook_safely(settings)
    try:
        rows = read_keyword_summary_rows(workbook)
    finally:
        workbook.close()

    pending_keywords: list[str] = []
    for row in rows:
        live_verified = row["live_verified"]
        is_verified_yes = (
            isinstance(live_verified, str) and live_verified.strip().lower() == _VERIFIED_YES
        )
        if not is_verified_yes:
            pending_keywords.append(str(row["keyword"]))
    return pending_keywords


def _associated_category(
    suggestion: FiverrSuggestion, category_hints: list[FiverrCategoryHint]
) -> str | None:
    for hint in category_hints:
        if hint.position == suggestion.position + 1:
            return hint.category
    return None


async def build_verification_plan(
    seed_queries: list[str], settings: Settings | None = None
) -> VerificationPlan:
    settings = settings or load_settings()
    plan = VerificationPlan()

    if not seed_queries:
        plan.warnings.append("No seed rows selected for verification")
        return plan

    workbook = load_workbook_safely(settings)
    try:
        existing_rows = read_keyword_summary_rows(workbook)
    finally:
        workbook.close()

    existing_by_normalized = {row["normalized_keyword"]: row for row in existing_rows}
    staged_normalized: set[str] = set()

    for index, seed_query in enumerate(seed_queries):
        if index > 0:
            # Randomized delay between requests to the same site lowers request
            # velocity, which is one of the signals server-side bot detection
            # (e.g. PerimeterX) uses to score an IP as automated. Does not fix
            # an already-flagged IP, only avoids reinforcing the pattern.
            delay = random.uniform(
                settings.seed_query_delay_min_seconds, settings.seed_query_delay_max_seconds
            )
            await asyncio.sleep(delay)

        plan.seed_rows_processed += 1
        result: FiverrAutocompleteResult = await collect_fiverr_autocomplete(seed_query, settings=settings)

        if result.status == "failed":
            reason = "; ".join(result.warnings) or "autocomplete failed"
            plan.warnings.append(f"Seed '{seed_query}': {reason}")
            plan.seed_statuses[seed_query] = "failed"
            continue

        plan.seed_statuses[seed_query] = "completed"
        plan.suggestions_found += len(result.suggestions)
        plan.category_hints_found += len(result.category_hints)
        plan.warnings.extend(f"Seed '{seed_query}': {warning}" for warning in result.warnings)

        for suggestion in result.suggestions:
            normalized = suggestion.normalized_keyword
            if normalized in staged_normalized:
                continue
            staged_normalized.add(normalized)

            existing_row = existing_by_normalized.get(normalized)
            if existing_row is not None:
                plan.entries.append(
                    KeywordWriteEntry(
                        keyword=str(existing_row["keyword"]),
                        category=None,
                        source="Both",
                        live_verified=True,
                    )
                )
                plan.exact_matches += 1
            else:
                category = _associated_category(suggestion, result.category_hints)
                plan.entries.append(
                    KeywordWriteEntry(
                        keyword=suggestion.keyword,
                        category=category,
                        source="Fiverr Autocomplete",
                        live_verified=True,
                    )
                )
                plan.new_suggestions += 1

    return plan
