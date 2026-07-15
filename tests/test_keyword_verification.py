from pathlib import Path

from config.settings import Settings
from models.keyword import FiverrAutocompleteResult, FiverrCategoryHint, FiverrSuggestion
from services.keyword_verification import build_verification_plan, select_seed_queries


def make_settings() -> Settings:
    return Settings(
        ollama_host="http://localhost:11434",
        ollama_model="llama3",
        ollama_max_retries=3,
        ollama_timeout_seconds=60,
        niche_max_length=100,
        keyword_count_min=1,
        keyword_count_max=50,
        output_dir=Path("output"),
        log_dir=Path("logs"),
        workbook_path=Path("data/Fiverr_Niche_Audit_Workbook.xlsm"),
        workbook_keep_vba=True,
        workbook_backup_directory=Path("output/backups"),
        seed_query_delay_min_seconds=0,
        seed_query_delay_max_seconds=0,
    )


def existing_row(keyword, category="AI", source="Research Hypothesis", live_verified="No", row_number=4):
    return {
        "row_number": row_number,
        "keyword": keyword,
        "normalized_keyword": keyword.lower(),
        "category": category,
        "source": source,
        "live_verified": live_verified,
    }


def mock_workbook_reads(mocker, existing_rows):
    mocker.patch("services.keyword_verification.load_workbook_safely", return_value=mocker.MagicMock())
    mocker.patch("services.keyword_verification.read_keyword_summary_rows", return_value=existing_rows)


async def test_exact_match_updates_existing_row_preserving_display_and_category(mocker):
    mock_workbook_reads(mocker, [existing_row("Claude Code")])
    result = FiverrAutocompleteResult(
        seed_query="claude",
        suggestions=[
            FiverrSuggestion(
                keyword="Claude Code", normalized_keyword="claude code", position=0, seed_query="claude"
            )
        ],
        category_hints=[],
        status="completed",
    )
    mocker.patch(
        "services.keyword_verification.collect_fiverr_autocomplete",
        new_callable=mocker.AsyncMock,
        return_value=result,
    )

    plan = await build_verification_plan(["claude"], settings=make_settings())

    assert plan.exact_matches == 1
    assert plan.new_suggestions == 0
    assert len(plan.entries) == 1
    entry = plan.entries[0]
    assert entry.keyword == "Claude Code"
    assert entry.category is None
    assert entry.source == "Both"
    assert entry.live_verified is True


async def test_new_suggestion_appended_with_directly_associated_category(mocker):
    mock_workbook_reads(mocker, [])
    result = FiverrAutocompleteResult(
        seed_query="claude",
        suggestions=[
            FiverrSuggestion(
                keyword="claude prompts", normalized_keyword="claude prompts", position=0, seed_query="claude"
            )
        ],
        category_hints=[
            FiverrCategoryHint(
                keyword="claude prompts",
                category="Writing & Translation",
                position=1,
                seed_query="claude",
            )
        ],
        status="completed",
    )
    mocker.patch(
        "services.keyword_verification.collect_fiverr_autocomplete",
        new_callable=mocker.AsyncMock,
        return_value=result,
    )

    plan = await build_verification_plan(["claude"], settings=make_settings())

    assert plan.new_suggestions == 1
    assert len(plan.entries) == 1
    entry = plan.entries[0]
    assert entry.keyword == "claude prompts"
    assert entry.category == "Writing & Translation"
    assert entry.source == "Fiverr Autocomplete"
    assert entry.live_verified is True


async def test_category_hints_never_become_keyword_entries(mocker):
    mock_workbook_reads(mocker, [])
    result = FiverrAutocompleteResult(
        seed_query="claude",
        suggestions=[],
        category_hints=[
            FiverrCategoryHint(keyword="x", category="AI Services", position=0, seed_query="claude"),
            FiverrCategoryHint(keyword="y", category="Writing", position=1, seed_query="claude"),
        ],
        status="completed",
    )
    mocker.patch(
        "services.keyword_verification.collect_fiverr_autocomplete",
        new_callable=mocker.AsyncMock,
        return_value=result,
    )

    plan = await build_verification_plan(["claude"], settings=make_settings())

    assert plan.category_hints_found == 2
    assert plan.entries == []
    assert plan.new_suggestions == 0
    assert plan.exact_matches == 0


async def test_duplicate_suggestions_across_seeds_are_collapsed(mocker):
    mock_workbook_reads(mocker, [])

    async def fake_collect(seed_query, settings=None):
        return FiverrAutocompleteResult(
            seed_query=seed_query,
            suggestions=[
                FiverrSuggestion(
                    keyword="claude prompts",
                    normalized_keyword="claude prompts",
                    position=0,
                    seed_query=seed_query,
                )
            ],
            category_hints=[],
            status="completed",
        )

    mocker.patch("services.keyword_verification.collect_fiverr_autocomplete", side_effect=fake_collect)

    plan = await build_verification_plan(["claude", "claude ai"], settings=make_settings())

    assert plan.new_suggestions == 1
    assert len(plan.entries) == 1


async def test_autocomplete_failure_produces_warning_without_entries(mocker):
    mock_workbook_reads(mocker, [])
    result = FiverrAutocompleteResult(
        seed_query="badseed",
        status="failed",
        warnings=["No suggestions or category hints were found"],
    )
    mocker.patch(
        "services.keyword_verification.collect_fiverr_autocomplete",
        new_callable=mocker.AsyncMock,
        return_value=result,
    )

    plan = await build_verification_plan(["badseed"], settings=make_settings())

    assert plan.entries == []
    assert plan.seed_statuses["badseed"] == "failed"
    assert any("badseed" in warning for warning in plan.warnings)


async def test_all_pending_reports_partial_status_when_one_seed_fails(mocker):
    mock_workbook_reads(mocker, [])

    async def fake_collect(seed_query, settings=None):
        if seed_query == "bad seed":
            return FiverrAutocompleteResult(seed_query=seed_query, status="failed", warnings=["boom"])
        return FiverrAutocompleteResult(
            seed_query=seed_query,
            suggestions=[
                FiverrSuggestion(
                    keyword="claude code",
                    normalized_keyword="claude code",
                    position=0,
                    seed_query=seed_query,
                )
            ],
            category_hints=[],
            status="completed",
        )

    mocker.patch("services.keyword_verification.collect_fiverr_autocomplete", side_effect=fake_collect)

    plan = await build_verification_plan(["bad seed", "good seed"], settings=make_settings())

    assert plan.seed_rows_processed == 2
    assert plan.seed_statuses["bad seed"] == "failed"
    assert plan.seed_statuses["good seed"] == "completed"
    assert len(plan.entries) == 1
    assert plan.entries[0].keyword == "claude code"


async def test_delay_is_applied_between_seed_queries_but_not_before_first(mocker):
    mock_workbook_reads(mocker, [])

    async def fake_collect(seed_query, settings=None):
        return FiverrAutocompleteResult(seed_query=seed_query, status="failed", warnings=[])

    mocker.patch("services.keyword_verification.collect_fiverr_autocomplete", side_effect=fake_collect)
    sleep_mock = mocker.patch("services.keyword_verification.asyncio.sleep", new_callable=mocker.AsyncMock)

    settings = make_settings().model_copy(
        update={"seed_query_delay_min_seconds": 3.0, "seed_query_delay_max_seconds": 8.0}
    )
    await build_verification_plan(["one", "two", "three"], settings=settings)

    assert sleep_mock.await_count == 2
    for call in sleep_mock.await_args_list:
        (delay,) = call.args
        assert 3.0 <= delay <= 8.0


def test_select_seed_queries_all_pending_filters_verified_rows(mocker):
    rows = [
        existing_row("claude code", live_verified="Yes"),
        existing_row("claude ai", live_verified="No"),
        existing_row("claude prompts", live_verified=None),
        existing_row("claude bots", live_verified="yes"),
    ]
    mock_workbook_reads(mocker, rows)

    seeds = select_seed_queries(niche=None, all_pending=True, settings=make_settings())

    assert seeds == ["claude ai", "claude prompts"]


def test_select_seed_queries_niche_mode_returns_single_seed():
    seeds = select_seed_queries(niche="claude", all_pending=False, settings=make_settings())
    assert seeds == ["claude"]
