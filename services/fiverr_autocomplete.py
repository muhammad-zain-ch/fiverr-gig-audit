import json
import asyncio
from playwright.async_api import async_playwright
from playwright_stealth import Stealth
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from config.settings import Settings, load_settings
from models.keyword import FiverrAutocompleteResult, FiverrCategoryHint, FiverrSuggestion
from services.keyword_validator import validate_and_normalize_keywords

SUGGESTION_CONTAINER_SELECTOR = '[data-testid="autocomplete-list"], ul[role="listbox"]'
SUGGESTION_ITEM_SELECTOR = 'li[role="option"]'
SEARCH_INPUT_ROLES = ("searchbox", "combobox")
SEARCH_INPUT_LABEL_PATTERN = "search"
SEARCH_INPUT_SEMANTIC_SELECTOR = (
    'input[type="search"], input[name="query"], input[aria-label*="search" i], '
    'input[data-testid*="search" i]'
)
SEARCH_INPUT_CSS_FALLBACK = 'input[name="query"], input[data-testid="search-input"]'

# Desktop Chrome UA/viewport combo kept internally consistent (UA platform,
# viewport, device scale factor, and the spoofed navigator.platform below
# all describe the same fictitious machine).
STEALTH_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
STEALTH_VIEWPORT = {"width": 1920, "height": 1080}
STEALTH_DEVICE_SCALE_FACTOR = 1
STEALTH_PLATFORM = "Win32"

# Injected before any page script runs (Playwright's addInitScript hook).
# Each override targets a specific automation "tell" that fingerprinting
# scripts commonly check.
STEALTH_INIT_SCRIPT = """
(() => {
    // 1. navigator.webdriver is true by default in automated Chromium and
    //    is the single most common bot-detection signal — force it false.
    Object.defineProperty(navigator, 'webdriver', { get: () => false });

    // 2. Headless/automated Chromium omits window.chrome.runtime; real
    //    Chrome installs it, so stripping it here matches automated builds
    //    back to normal-looking Chrome (absence of the object, not presence,
    //    is what the CDP-driven browser exposes as a tell in some builds).
    if (window.chrome && window.chrome.runtime) {
        delete window.chrome.runtime;
    }

    // 3. navigator.plugins.length is 0 on headless Chromium; real desktop
    //    Chrome reports a handful of built-in plugins (PDF viewer, etc).
    Object.defineProperty(navigator, 'plugins', {
        get: () => [1, 2, 3, 4].map(() => ({ name: 'Chrome PDF Plugin' })),
    });

    // 4. navigator.languages is empty in some automated contexts.
    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

    // 5. hardwareConcurrency / deviceMemory default to low/absent values on
    //    headless Chromium; typical desktops report 8 cores and 8GB.
    Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
    Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });

    // 6. navigator.platform should agree with the spoofed user agent.
    Object.defineProperty(navigator, 'platform', { get: () => '__STEALTH_PLATFORM__' });

    // 7. Desktop Chrome reports 0 touch points; set explicitly so it can't
    //    be read as "unset" (mobile spoofing would set this > 0 instead).
    Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 0 });

    // 8. screen dimensions should match the configured viewport instead of
    //    the tiny default headless framebuffer.
    Object.defineProperty(window.screen, 'width', { get: () => __VIEWPORT_WIDTH__ });
    Object.defineProperty(window.screen, 'height', { get: () => __VIEWPORT_HEIGHT__ });
    Object.defineProperty(window.screen, 'availWidth', { get: () => __VIEWPORT_WIDTH__ });
    Object.defineProperty(window.screen, 'availHeight', { get: () => __VIEWPORT_HEIGHT__ });

    // 9. Canvas fingerprinting: real hardware/driver combos render canvases
    //    with tiny, consistent pixel noise. Headless Chromium renders
    //    perfectly deterministic canvases, which is itself a signal. Add a
    //    small fixed-seed perturbation to toDataURL/getImageData output so
    //    repeated calls return the SAME (consistent) but non-default image.
    const canvasNoise = (imageData) => {
        const data = imageData.data;
        for (let i = 0; i < data.length; i += 4) {
            data[i] = data[i] ^ 1; // flip the lowest bit of the red channel only
        }
        return imageData;
    };
    const originalGetImageData = CanvasRenderingContext2D.prototype.getImageData;
    CanvasRenderingContext2D.prototype.getImageData = function (...args) {
        const imageData = originalGetImageData.apply(this, args);
        return canvasNoise(imageData);
    };
    const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function (...args) {
        const ctx = this.getContext('2d');
        if (ctx) {
            const imageData = ctx.getImageData(0, 0, this.width, this.height);
            ctx.putImageData(canvasNoise(imageData), 0, 0);
        }
        return originalToDataURL.apply(this, args);
    };

    // 10. WebGL fingerprinting: headless Chromium reports "Google SwiftShader"
    //     as the renderer, an instant automation tell. Report a common,
    //     consistent desktop GPU string instead via the debug_renderer_info
    //     extension parameters (UNMASKED_VENDOR_WEBGL / UNMASKED_RENDERER_WEBGL).
    const spoofWebGL = (prototype) => {
        const originalGetParameter = prototype.getParameter;
        prototype.getParameter = function (parameter) {
            if (parameter === 37445) return 'Intel Inc.'; // UNMASKED_VENDOR_WEBGL
            if (parameter === 37446) return 'Intel Iris OpenGL Engine'; // UNMASKED_RENDERER_WEBGL
            return originalGetParameter.apply(this, [parameter]);
        };
    };
    if (window.WebGLRenderingContext) spoofWebGL(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) spoofWebGL(WebGL2RenderingContext.prototype);

    // 11. Battery Status API: headless environments often report battery
    //     level 0 / not charging, unusual for a real desktop. Report a
    //     plugged-in, fully-charged desktop instead.
    if (navigator.getBattery) {
        navigator.getBattery = () =>
            Promise.resolve({
                charging: true,
                chargingTime: 0,
                dischargingTime: Infinity,
                level: 1.0,
                addEventListener: () => {},
                removeEventListener: () => {},
            });
    }
})();
""".replace("__STEALTH_PLATFORM__", STEALTH_PLATFORM).replace(
    "__VIEWPORT_WIDTH__", str(STEALTH_VIEWPORT["width"])
).replace("__VIEWPORT_HEIGHT__", str(STEALTH_VIEWPORT["height"]))


class FiverrAutocompleteError(Exception):
    pass


@dataclass
class _RawSuggestionItem:
    suggestion_type: str
    text: str
    category: str | None


async def _extract_raw_items(page) -> list[_RawSuggestionItem]:
    container = page.locator(SUGGESTION_CONTAINER_SELECTOR).first
    items = container.locator(SUGGESTION_ITEM_SELECTOR)
    count = await items.count()

    raw_items: list[_RawSuggestionItem] = []
    for index in range(count):
        item = items.nth(index)
        suggestion_type = await item.get_attribute("data-suggestion-type") or "keyword"

        text_locator = item.locator('[data-testid="suggestion-text"]')
        text_count = await text_locator.count()
        text = (await text_locator.first.inner_text()).strip() if text_count else (await item.inner_text()).strip()

        category_locator = item.locator('[data-testid="suggestion-category"]')
        category_count = await category_locator.count()
        category = (await category_locator.first.inner_text()).strip() if category_count else None

        raw_items.append(_RawSuggestionItem(suggestion_type=suggestion_type, text=text, category=category))

    return raw_items


def parse_autocomplete_items(
    raw_items: list[_RawSuggestionItem], seed_query: str
) -> tuple[list[FiverrSuggestion], list[FiverrCategoryHint], list[str]]:
    keyword_texts: list[str] = []
    keyword_positions: dict[str, int] = {}
    category_hints: list[FiverrCategoryHint] = []
    warnings: list[str] = []

    for position, raw_item in enumerate(raw_items):
        if raw_item.suggestion_type == "category":
            if not raw_item.text:
                warnings.append(f"Skipped empty category hint at position {position}")
                continue
            category_hints.append(
                FiverrCategoryHint(
                    keyword=raw_item.text,
                    category=raw_item.text,
                    position=position,
                    seed_query=seed_query,
                )
            )
            continue

        if not raw_item.text:
            warnings.append(f"Skipped empty keyword suggestion at position {position}")
            continue

        keyword_texts.append(raw_item.text)
        keyword_positions.setdefault(raw_item.text, position)

    validated_keywords, validation_warnings = validate_and_normalize_keywords(keyword_texts)
    warnings.extend(validation_warnings)

    suggestions = [
        FiverrSuggestion(
            keyword=validated.display_keyword,
            normalized_keyword=validated.normalized_keyword,
            position=keyword_positions[validated.display_keyword],
            seed_query=seed_query,
        )
        for validated in validated_keywords
    ]
    suggestions.sort(key=lambda suggestion: suggestion.position)

    return suggestions, category_hints, warnings


async def _save_debug_artifacts(page, settings: Settings, seed_query: str, error: Exception) -> None:
    try:
        settings.debug_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        base_name = f"fiverr_autocomplete_{timestamp}"

        screenshot_path = settings.debug_dir / f"{base_name}.png"
        html_path = settings.debug_dir / f"{base_name}.html"
        meta_path = settings.debug_dir / f"{base_name}.json"

        await page.screenshot(path=str(screenshot_path))
        html_path.write_text(await page.content(), encoding="utf-8")
        meta_path.write_text(
            json.dumps(
                {
                    "seed_query": seed_query,
                    "url": page.url,
                    "timestamp": timestamp,
                    "error": str(error),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


async def _locate_search_input(page, settings: Settings):
    import re

    label_pattern = re.compile(SEARCH_INPUT_LABEL_PATTERN, re.IGNORECASE)

    for role in SEARCH_INPUT_ROLES:
        try:
            input_locator = page.get_by_role(role, name=label_pattern)
            if await input_locator.count():
                return input_locator.first
        except Exception:
            pass

    try:
        input_locator = page.get_by_label(label_pattern)
        if await input_locator.count():
            return input_locator.first
    except Exception:
        pass

    try:
        input_locator = page.get_by_placeholder(label_pattern)
        if await input_locator.count():
            return input_locator.first
    except Exception:
        pass

    try:
        input_locator = page.locator(SEARCH_INPUT_SEMANTIC_SELECTOR)
        if await input_locator.count():
            return input_locator.first
    except Exception:
        pass

    return page.locator(SEARCH_INPUT_CSS_FALLBACK).first


async def collect_fiverr_autocomplete(
    seed_query: str, settings: Settings | None = None
) -> FiverrAutocompleteResult:
    settings = settings or load_settings()

    cleaned_seed = seed_query.strip()
    if not cleaned_seed:
        return FiverrAutocompleteResult(
            seed_query=seed_query,
            status="failed",
            warnings=["Seed query is empty"],
        )

    from playwright.async_api import async_playwright

    playwright = await async_playwright().start()
    browser = None

    proxy = None
    if settings.playwright_proxy_server:
        proxy = {"server": settings.playwright_proxy_server}
        if settings.playwright_proxy_username:
            proxy["username"] = settings.playwright_proxy_username
        if settings.playwright_proxy_password:
            proxy["password"] = settings.playwright_proxy_password

    if settings.playwright_use_persistent_profile:
        settings.playwright_profile_dir.mkdir(parents=True, exist_ok=True)
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(settings.playwright_profile_dir),
            headless=settings.playwright_headless,
            channel=settings.playwright_browser_channel,
            user_agent=STEALTH_USER_AGENT,
            viewport=STEALTH_VIEWPORT,
            device_scale_factor=STEALTH_DEVICE_SCALE_FACTOR,
            proxy=proxy,
        )
    else:
        browser = await playwright.chromium.launch(headless=settings.playwright_headless, proxy=proxy)
        context = await browser.new_context(
            user_agent=STEALTH_USER_AGENT,
            viewport=STEALTH_VIEWPORT,
            device_scale_factor=STEALTH_DEVICE_SCALE_FACTOR,
        )
    page = await context.new_page()
    await Stealth().apply_stealth_async(page)
    await page.add_init_script("alert('HIIIIIIIIIIIIIIIIII Zain')")
    await context.add_init_script(STEALTH_INIT_SCRIPT)

    page.set_default_timeout(settings.fiverr_navigation_timeout_ms)

    await context.clear_cookies()
    cdp_session = await context.new_cdp_session(page)
    await cdp_session.send("Network.clearBrowserCache")
    await cdp_session.detach()

    try:
        await page.goto(settings.fiverr_search_url)
        search_input = await _locate_search_input(page, settings)
        await search_input.click()
        await search_input.type(cleaned_seed, delay=settings.fiverr_typing_delay_ms)

        await page.locator(SUGGESTION_CONTAINER_SELECTOR).first.wait_for(state="visible")

        raw_items = await _extract_raw_items(page)
        suggestions, category_hints, warnings = parse_autocomplete_items(raw_items, cleaned_seed)

        status = "completed" if suggestions or category_hints else "failed"
        if status == "failed":
            warnings.append("No suggestions or category hints were found")

        await page.close()
        await context.close()
        if browser is not None:
            await browser.close()
        await playwright.stop()

        return FiverrAutocompleteResult(
            seed_query=cleaned_seed,
            suggestions=suggestions,
            category_hints=category_hints,
            status=status,
            warnings=warnings,
        )
    except Exception as exc:
        await _save_debug_artifacts(page, settings, cleaned_seed, exc)
        return FiverrAutocompleteResult(
            seed_query=cleaned_seed,
            status="failed",
            warnings=[f"Autocomplete collection failed: {exc}"],
        )


async def run_manual_live_test() -> None:
    """Optional manual smoke test against the real Fiverr site.

    Not run automatically. Invoke directly:
        .venv/bin/python -m services.fiverr_autocomplete
    """
    result = await collect_fiverr_autocomplete(seed_query="logo design")
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    import asyncio

    asyncio.run(run_manual_live_test())
