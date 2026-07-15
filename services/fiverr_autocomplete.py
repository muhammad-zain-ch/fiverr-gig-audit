import json
import asyncio
import random
import secrets
from urllib.parse import urlparse
from rebrowser_playwright.async_api import async_playwright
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

# Desktop Chrome UA/viewport combo kept internally consistent. The UA declares
# Windows; playwright-stealth derives navigator.platform (Win32) from it, so we
# don't spoof platform separately here.
STEALTH_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
STEALTH_VIEWPORT = {"width": 1920, "height": 1080}
STEALTH_DEVICE_SCALE_FACTOR = 1

# Chromium launch flags that remove automation-specific behavior the JS
# layer can't reach: --disable-blink-features=AutomationControlled hides a
# Blink-level flag some detectors read directly (independent of the
# navigator.webdriver override below); the rest quiet down UI/infra
# features unique to automated launches (bot dialogs, IPC throttling).
STEALTH_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-features=IsolateOrigins,site-per-process",
    "--disable-infobars",
    "--no-first-run",
    "--no-default-browser-check",
]

# --incognito only applies to a normal chromium.launch() + new_context() (our
# default ephemeral mode). It's redundant with the isolation new_context()
# already provides, but is added explicitly on request. It must NOT be passed
# to launch_persistent_context — a persistent on-disk profile is the opposite
# of incognito and Chromium rejects/ignores the combination.
STEALTH_EPHEMERAL_LAUNCH_ARGS = STEALTH_LAUNCH_ARGS + ["--incognito"]

# Chrome switches Playwright adds by default that mark the browser as
# automated. --enable-automation drives the "Chrome is being controlled by
# automated test software" infobar and historically flipped navigator.webdriver;
# stripping it makes the browser present as a normal user launch. IdleDetection
# being force-enabled is another automation-only default worth dropping.
STEALTH_IGNORE_DEFAULT_ARGS = [
    "--enable-automation",
    "--enable-blink-features=IdleDetection",
]

# Injected before any page script runs (Playwright's addInitScript hook).
# Each override targets a specific automation "tell" that fingerprinting
# scripts commonly check.
# IMPORTANT: This script runs AFTER playwright-stealth has already patched the
# common navigator/WebGL/permissions tells the "native" way (defining on the
# prototype, masking getter.toString). We deliberately do NOT re-patch
# navigator.webdriver / plugins / languages / hardwareConcurrency / platform /
# chrome.runtime / WebGL / permissions here: doing so with
# Object.defineProperty(navigator, ...) creates an OWN property where real
# Chrome keeps these on Navigator.prototype, which is itself a detectable
# tampering signal. This script only fills the gaps stealth leaves open:
# deviceMemory, getBattery, screen size consistency, and per-session canvas
# noise — each defined on the prototype and wrapped so one failure can't abort
# the rest.
STEALTH_INIT_SCRIPT_TEMPLATE = """
(() => {
    // Define a getter on an object's PROTOTYPE (not the instance) so the
    // property location matches real Chrome, and mask the getter's toString
    // so it reports as native code rather than our arrow function source.
    const defineOnProto = (proto, prop, getter) => {
        try {
            Object.defineProperty(getter, 'toString', {
                value: () => 'function get ' + prop + '() { [native code] }',
                writable: true, configurable: true,
            });
            Object.defineProperty(proto, prop, { get: getter, configurable: true });
        } catch (e) { /* leave native value if we can't override */ }
    };

    // 1. deviceMemory: headless Chromium leaves this undefined; real desktop
    //    Chrome reports a power-of-two GB value. 8 matches the spoofed 8-core
    //    hardwareConcurrency that stealth already sets.
    try {
        if (navigator.deviceMemory === undefined) {
            defineOnProto(Navigator.prototype, 'deviceMemory', () => 8);
        }
    } catch (e) {}

    // 2. Battery Status API: real desktop Chrome exposes navigator.getBattery;
    //    headless Chromium omits it entirely, and a MISSING getBattery is
    //    itself a tell. Add a plugged-in, fully-charged desktop battery.
    try {
        if (typeof navigator.getBattery !== 'function') {
            const battery = {
                charging: true,
                chargingTime: 0,
                dischargingTime: Infinity,
                level: 1.0,
                addEventListener: () => {},
                removeEventListener: () => {},
                dispatchEvent: () => false,
                onchargingchange: null,
                onchargingtimechange: null,
                ondischargingtimechange: null,
                onlevelchange: null,
            };
            const getBattery = () => Promise.resolve(battery);
            Object.defineProperty(getBattery, 'toString', {
                value: () => 'function getBattery() { [native code] }',
                writable: true, configurable: true,
            });
            defineOnProto(Navigator.prototype, 'getBattery', () => getBattery);
        }
    } catch (e) {}

    // 3. screen dimensions should agree with the configured viewport rather
    //    than the default headless framebuffer, and stay internally consistent
    //    (avail* <= outer, colorDepth/pixelDepth = 24).
    try {
        defineOnProto(Screen.prototype, 'width', () => __VIEWPORT_WIDTH__);
        defineOnProto(Screen.prototype, 'height', () => __VIEWPORT_HEIGHT__);
        defineOnProto(Screen.prototype, 'availWidth', () => __VIEWPORT_WIDTH__);
        defineOnProto(Screen.prototype, 'availHeight', () => __VIEWPORT_HEIGHT__);
        defineOnProto(Screen.prototype, 'colorDepth', () => 24);
        defineOnProto(Screen.prototype, 'pixelDepth', () => 24);
    } catch (e) {}

    // 4. Canvas fingerprinting: headless Chromium renders perfectly
    //    deterministic canvases; real hardware/driver combos add tiny pixel
    //    noise that is consistent WITHIN a machine/session but differs ACROSS
    //    machines. A FIXED noise pattern is itself a blocklistable constant, so
    //    we seed from a fresh per-session value (secrets.randbelow in Python)
    //    and derive each pixel's delta from a hash of (seed, pixel index): the
    //    same canvas content re-read in one session yields the SAME output,
    //    while two different sessions diverge — matching real GPU behavior.
    try {
        const canvasSeed = __CANVAS_SEED__;
        const noiseAt = (index) => {
            let h = Math.imul(index ^ canvasSeed, 0x2545F491);
            h = Math.imul(h ^ (h >>> 15), 0x2545F491);
            h = (h ^ (h >>> 13)) >>> 0;
            return (h % 3) - 1; // -1, 0, or +1
        };
        const canvasNoise = (imageData) => {
            const data = imageData.data;
            for (let i = 0; i < data.length; i += 4) {
                data[i] = Math.min(255, Math.max(0, data[i] + noiseAt(i)));
            }
            return imageData;
        };
        const originalGetImageData = CanvasRenderingContext2D.prototype.getImageData;
        CanvasRenderingContext2D.prototype.getImageData = function (...args) {
            return canvasNoise(originalGetImageData.apply(this, args));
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
    } catch (e) {}
})();
""".replace("__VIEWPORT_WIDTH__", str(STEALTH_VIEWPORT["width"])).replace(
    "__VIEWPORT_HEIGHT__", str(STEALTH_VIEWPORT["height"])
)


def _build_stealth_init_script() -> str:
    """Renders the stealth init script with a fresh random canvas noise seed.

    A new seed per browser session keeps canvas fingerprints from converging
    on one recognizable constant across runs, while staying stable within a
    single session (see the canvas noise comment in the template above).
    """
    canvas_seed = secrets.randbelow(2_147_483_647)
    return STEALTH_INIT_SCRIPT_TEMPLATE.replace("__CANVAS_SEED__", str(canvas_seed))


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


async def _move_mouse_naturally(page, target_locator, steps: int = 12) -> None:
    """Moves the mouse to target_locator's center in several small hops.

    Playwright's locator.click() dispatches a mouse event directly at the
    target with no preceding movement — a real cursor always travels there
    first. PerimeterX/DataDome-style detectors watch for exactly this
    "teleporting cursor" pattern (a click with zero prior mousemove events) as
    an automation signal. This walks a slightly randomized multi-point path
    from the current position to the target before any click.
    """
    box = await target_locator.bounding_box()
    if box is None:
        return
    target_x = box["x"] + box["width"] / 2
    target_y = box["y"] + box["height"] / 2

    start_x = target_x + random.uniform(-200, 200)
    start_y = target_y + random.uniform(-150, 150)
    await page.mouse.move(start_x, start_y)

    for step in range(1, steps + 1):
        fraction = step / steps
        jitter_x = random.uniform(-3, 3) if step < steps else 0
        jitter_y = random.uniform(-3, 3) if step < steps else 0
        await page.mouse.move(
            start_x + (target_x - start_x) * fraction + jitter_x,
            start_y + (target_y - start_y) * fraction + jitter_y,
        )
        await page.wait_for_timeout(random.uniform(8, 24))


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


def _select_proxy(settings: Settings) -> dict[str, str] | None:
    """Picks a proxy for one browser session.

    Rotation scaffolding only — it has nothing to rotate through until
    PLAYWRIGHT_PROXY_POOL (or the single PLAYWRIGHT_PROXY_SERVER) is set to
    real proxy endpoints. Each entry in the pool may be a bare server URL
    ("http://host:port") or "server::username::password" for per-entry
    credentials; falls back to PLAYWRIGHT_PROXY_USERNAME/PASSWORD if the entry
    has no embedded credentials.
    """
    if settings.playwright_proxy_pool:
        entry = random.choice(settings.playwright_proxy_pool)
        parts = entry.split("::")
        server = parts[0]
        username = parts[1] if len(parts) > 1 else settings.playwright_proxy_username
        password = parts[2] if len(parts) > 2 else settings.playwright_proxy_password
    elif settings.playwright_proxy_server:
        server = settings.playwright_proxy_server
        username = settings.playwright_proxy_username
        password = settings.playwright_proxy_password
    else:
        return None

    proxy: dict[str, str] = {"server": server}
    if username:
        proxy["username"] = username
    if password:
        proxy["password"] = password
    return proxy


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

    # Using rebrowser-playwright instead of vanilla playwright specifically to
    # avoid the CDP Runtime.enable leak: vanilla Playwright/Puppeteer both call
    # Runtime.enable internally on every page/frame (required for console and
    # exception hooking), and that call leaves a detectable side-channel
    # (subtly different V8 object formatting/evaluation behavior) that sites
    # like CreepJS and PerimeterX check for — re-triggering on every new
    # execution context, i.e. every navigation. No addInitScript can patch
    # this; it requires this patched driver instead.
    playwright = await async_playwright().start()
    browser = None

    proxy = _select_proxy(settings)

    # Context options shared by both launch modes. locale/timezone are set
    # explicitly so navigator.language, Intl, and Date all agree with each
    # other (and ideally with the proxy IP's geography) instead of leaking the
    # host machine's settings.
    context_options = {
        "user_agent": STEALTH_USER_AGENT,
        "viewport": STEALTH_VIEWPORT,
        "device_scale_factor": STEALTH_DEVICE_SCALE_FACTOR,
        "locale": settings.playwright_locale,
    }
    if settings.playwright_timezone_id:
        context_options["timezone_id"] = settings.playwright_timezone_id

    if settings.playwright_use_persistent_profile:
        # Opt-in persistent mode: reuses an on-disk profile directory across
        # runs (aged cookies/history), at the cost of being re-identifiable on
        # return visits. The storage clears further below mitigate but cannot
        # fully eliminate that carryover.
        settings.playwright_profile_dir.mkdir(parents=True, exist_ok=True)
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(settings.playwright_profile_dir),
            headless=settings.playwright_headless,
            channel=settings.playwright_browser_channel,
            args=STEALTH_LAUNCH_ARGS,
            ignore_default_args=STEALTH_IGNORE_DEFAULT_ARGS,
            proxy=proxy,
            **context_options,
        )
    else:
        # Default ephemeral mode: launch a normal browser and create a fresh
        # in-memory context. Nothing is written to a profile directory, so
        # cookies, cache, localStorage, sessionStorage, service workers and
        # all other profile data start empty and are discarded when the
        # context closes — never shared between separate runs.
        browser = await playwright.chromium.launch(
            headless=settings.playwright_headless,
            args=STEALTH_EPHEMERAL_LAUNCH_ARGS,
            ignore_default_args=STEALTH_IGNORE_DEFAULT_ARGS,
            proxy=proxy,
        )
        context = await browser.new_context(**context_options)
    page = await context.new_page()
    # playwright-stealth patches the common navigator/WebGL/permissions tells
    # the native way; our init script (below) only fills the gaps it misses.
    await Stealth().apply_stealth_async(page)
    await context.add_init_script(_build_stealth_init_script())

    page.set_default_timeout(settings.fiverr_navigation_timeout_ms)

    # Wipe every persisted tracking surface before the first navigation. With a
    # persistent profile, cookies/localStorage/IndexedDB/service-workers written
    # by a PRIOR run survive on disk, so a site (or its bot-detection vendor)
    # that flagged this profile once can read its marker back and re-block us on
    # every later visit. clear_cookies + clearBrowserCache handle cookies/cache;
    # Storage.clearDataForOrigin(..., "all") also clears localStorage, IndexedDB,
    # service workers, cache storage and websql for the target origin.
    await context.clear_cookies()
    cdp_session = await context.new_cdp_session(page)
    await cdp_session.send("Network.clearBrowserCache")
    await cdp_session.send("Network.clearBrowserCookies")
    target_origin = "{u.scheme}://{u.netloc}".format(u=urlparse(settings.fiverr_search_url))
    await cdp_session.send(
        "Storage.clearDataForOrigin",
        {"origin": target_origin, "storageTypes": "all"},
    )
    await cdp_session.detach()

    try:
        await page.goto(settings.fiverr_search_url)
        search_input = await _locate_search_input(page, settings)
        await _move_mouse_naturally(page, search_input)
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
