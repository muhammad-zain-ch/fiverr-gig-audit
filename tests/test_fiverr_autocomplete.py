from pathlib import Path

import pytest

from config.settings import Settings
from models.keyword import FiverrAutocompleteResult
from services.fiverr_autocomplete import _select_proxy, collect_fiverr_autocomplete

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "fiverr_autocomplete"


def fixture_url(name: str) -> str:
    return f"file://{(FIXTURES_DIR / name).resolve()}"


def make_settings(
    fiverr_search_url: str,
    debug_dir: Path,
    navigation_timeout_ms: int = 3000,
) -> Settings:
    return Settings(
        ollama_host="http://localhost:11434",
        ollama_model="llama3",
        ollama_max_retries=3,
        ollama_timeout_seconds=5,
        niche_max_length=100,
        keyword_count_min=1,
        keyword_count_max=50,
        output_dir=Path("output"),
        log_dir=Path("logs"),
        workbook_path=Path("data/Fiverr_Niche_Audit_Workbook.xlsm"),
        workbook_keep_vba=True,
        workbook_backup_directory=Path("output/backups"),
        fiverr_search_url=fiverr_search_url,
        fiverr_headless=True,
        fiverr_navigation_timeout_ms=navigation_timeout_ms,
        fiverr_typing_delay_ms=0,
        debug_dir=debug_dir,
    )


def test_select_proxy_returns_none_when_unconfigured(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    assert _select_proxy(settings) is None


def test_select_proxy_uses_single_server_with_shared_credentials(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    settings = settings.model_copy(
        update={
            "playwright_proxy_server": "http://proxy.example.com:8080",
            "playwright_proxy_username": "user1",
            "playwright_proxy_password": "pass1",
        }
    )
    assert _select_proxy(settings) == {
        "server": "http://proxy.example.com:8080",
        "username": "user1",
        "password": "pass1",
    }


def test_select_proxy_picks_from_pool_with_embedded_credentials(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    settings = settings.model_copy(
        update={
            "playwright_proxy_pool": ["http://proxy-a:8080::userA::passA"],
        }
    )
    assert _select_proxy(settings) == {
        "server": "http://proxy-a:8080",
        "username": "userA",
        "password": "passA",
    }


def test_select_proxy_pool_falls_back_to_shared_credentials(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    settings = settings.model_copy(
        update={
            "playwright_proxy_pool": ["http://proxy-b:8080"],
            "playwright_proxy_username": "shared_user",
            "playwright_proxy_password": "shared_pass",
        }
    )
    assert _select_proxy(settings) == {
        "server": "http://proxy-b:8080",
        "username": "shared_user",
        "password": "shared_pass",
    }


def test_select_proxy_pool_takes_priority_over_single_server(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    settings = settings.model_copy(
        update={
            "playwright_proxy_server": "http://should-not-be-used:8080",
            "playwright_proxy_pool": ["http://proxy-c:8080"],
        }
    )
    assert _select_proxy(settings)["server"] == "http://proxy-c:8080"


async def test_playwright_headless_setting_is_passed_to_chromium_launch(mocker, tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    settings = settings.model_copy(update={"playwright_headless": False})

    fake_playwright_cm = mocker.AsyncMock()
    fake_playwright = mocker.AsyncMock()
    fake_playwright_cm.start.return_value = fake_playwright
    mocker.patch("services.fiverr_autocomplete.async_playwright", return_value=fake_playwright_cm)

    await collect_fiverr_autocomplete("logo design", settings=settings)

    fake_playwright.chromium.launch.assert_called_once()
    call_kwargs = fake_playwright.chromium.launch.call_args.kwargs
    assert call_kwargs["headless"] is False
    assert call_kwargs["proxy"] is None


async def test_persistent_profile_mode_uses_launch_persistent_context(mocker, tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")
    profile_dir = tmp_path / "profile"
    settings = settings.model_copy(
        update={
            "playwright_use_persistent_profile": True,
            "playwright_profile_dir": profile_dir,
            "playwright_browser_channel": "chrome",
            "playwright_headless": True,
        }
    )

    fake_playwright_cm = mocker.AsyncMock()
    fake_playwright = mocker.AsyncMock()
    fake_playwright_cm.start.return_value = fake_playwright
    mocker.patch("services.fiverr_autocomplete.async_playwright", return_value=fake_playwright_cm)

    await collect_fiverr_autocomplete("logo design", settings=settings)

    fake_playwright.chromium.launch_persistent_context.assert_called_once()
    call_kwargs = fake_playwright.chromium.launch_persistent_context.call_args.kwargs
    assert call_kwargs["user_data_dir"] == str(profile_dir)
    assert call_kwargs["headless"] is True
    assert call_kwargs["channel"] == "chrome"
    fake_playwright.chromium.launch.assert_not_called()
    assert profile_dir.is_dir()


async def test_non_persistent_mode_never_touches_launch_persistent_context(mocker, tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")

    fake_playwright_cm = mocker.AsyncMock()
    fake_playwright = mocker.AsyncMock()
    fake_playwright_cm.start.return_value = fake_playwright
    mocker.patch("services.fiverr_autocomplete.async_playwright", return_value=fake_playwright_cm)

    await collect_fiverr_autocomplete("logo design", settings=settings)

    fake_playwright.chromium.launch_persistent_context.assert_not_called()
    fake_playwright.chromium.launch.assert_called_once()


async def test_locates_search_input_via_semantic_css_fallback(tmp_path):
    settings = make_settings(fixture_url("semantic_only_input.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert result.status == "completed"
    assert [s.keyword for s in result.suggestions] == ["logo design"]


async def test_collect_normal_suggestions(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert isinstance(result, FiverrAutocompleteResult)
    assert result.status == "completed"
    assert result.seed_query == "logo design"
    assert [s.keyword for s in result.suggestions] == [
        "logo design",
        "flyer design",
        "business card design",
    ]
    assert result.category_hints == []
    assert all(s.seed_query == "logo design" for s in result.suggestions)


async def test_suggestion_order_and_position_preserved(tmp_path):
    settings = make_settings(fixture_url("order_suggestions.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("design", settings=settings)

    assert result.status == "completed"
    assert [s.keyword for s in result.suggestions] == [
        "zebra print design",
        "apple logo design",
        "mango branding",
    ]
    assert [s.position for s in result.suggestions] == [0, 1, 2]


async def test_category_hints_separated_from_keywords(tmp_path):
    settings = make_settings(fixture_url("category_hint_separation.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("logo", settings=settings)

    assert result.status == "completed"
    assert [s.keyword for s in result.suggestions] == ["logo design", "minimalist logo design"]
    assert [h.category for h in result.category_hints] == ["Graphics & Design", "Logo Design"]
    keyword_texts = {s.keyword for s in result.suggestions}
    assert "Graphics & Design" not in keyword_texts
    assert "Logo Design" not in keyword_texts


async def test_duplicate_suggestions_are_deduped(tmp_path):
    settings = make_settings(fixture_url("duplicate_suggestions.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert result.status == "completed"
    assert [s.keyword for s in result.suggestions] == ["logo design", "flyer design"]
    assert any("duplicate" in w.lower() for w in result.warnings)


async def test_missing_autocomplete_container_saves_debug_artifacts(tmp_path):
    debug_dir = tmp_path / "debug"
    settings = make_settings(
        fixture_url("missing_container.html"), debug_dir, navigation_timeout_ms=1000
    )

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert result.status == "failed"
    assert any("failed" in w.lower() for w in result.warnings)
    assert result.suggestions == []
    assert result.category_hints == []

    debug_files = list(debug_dir.glob("*"))
    assert any(f.suffix == ".png" for f in debug_files)
    assert any(f.suffix == ".html" for f in debug_files)
    assert any(f.suffix == ".json" for f in debug_files)


async def test_empty_autocomplete_result(tmp_path):
    settings = make_settings(fixture_url("empty_result.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert result.status == "failed"
    assert result.suggestions == []
    assert result.category_hints == []
    assert any("no suggestions" in w.lower() for w in result.warnings)


async def test_empty_seed_query_fails_without_launching_browser(tmp_path):
    settings = make_settings(fixture_url("normal_suggestions.html"), tmp_path / "debug")

    result = await collect_fiverr_autocomplete("   ", settings=settings)

    assert result.status == "failed"
    assert any("empty" in w.lower() for w in result.warnings)


_CHALLENGE_TITLE_MARKERS = ("human touch", "just a moment", "attention required", "are you human")


def _detect_fiverr_challenge(settings) -> bool:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=settings.fiverr_headless)
        page = browser.new_page()
        try:
            page.goto(settings.fiverr_search_url, timeout=settings.fiverr_navigation_timeout_ms)
            page.wait_for_timeout(1000)
            title = (page.title() or "").lower()
            if any(marker in title for marker in _CHALLENGE_TITLE_MARKERS):
                return True
            if page.locator("input").count() == 0:
                return True
            return False
        finally:
            browser.close()


@pytest.mark.live
async def test_live_fiverr_autocomplete():
    """Explicitly invoked only: `.venv/bin/python -m pytest -m live tests/test_fiverr_autocomplete.py`."""
    from config.settings import load_settings

    settings = load_settings()
    if _detect_fiverr_challenge(settings):
        pytest.skip("Fiverr anti-bot challenge detected")

    result = await collect_fiverr_autocomplete("logo design", settings=settings)

    assert isinstance(result, FiverrAutocompleteResult)
    assert result.status == "completed", f"Fiverr anti-bot challenge detected: {result.warnings}"
    assert len(result.suggestions) >= 1
