from dataclasses import dataclass

import requests

from config.settings import Settings, load_settings
from integrations.workbook_adapter import workbook_is_readable


@dataclass
class HealthCheckResult:
    name: str
    ok: bool
    message: str


def check_configuration() -> HealthCheckResult:
    try:
        settings: Settings = load_settings()
        return HealthCheckResult(
            "Configuration", True, f"Loaded (ollama_host={settings.ollama_host})"
        )
    except Exception as exc:
        return HealthCheckResult("Configuration", False, f"Failed to load: {exc}")


def check_ollama() -> HealthCheckResult:
    try:
        settings = load_settings()
        response = requests.get(f"{settings.ollama_host}/api/tags", timeout=3)
        if response.status_code == 200:
            return HealthCheckResult("Ollama", True, f"Reachable at {settings.ollama_host}")
        return HealthCheckResult(
            "Ollama", False, f"Unexpected status code {response.status_code}"
        )
    except Exception as exc:
        return HealthCheckResult("Ollama", False, f"Unreachable: {exc}")


def check_playwright_chromium() -> HealthCheckResult:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            version = browser.version
            browser.close()
        return HealthCheckResult("Playwright Chromium", True, f"Launched (version {version})")
    except Exception as exc:
        return HealthCheckResult("Playwright Chromium", False, f"Unavailable: {exc}")


def check_output_dir() -> HealthCheckResult:
    try:
        settings = load_settings()
        output_dir = settings.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        test_file = output_dir / ".health_check_tmp"
        test_file.write_text("ok")
        test_file.unlink()
        return HealthCheckResult("Output Directory", True, f"Writable ({output_dir.resolve()})")
    except Exception as exc:
        return HealthCheckResult("Output Directory", False, f"Not writable: {exc}")


def check_workbook() -> HealthCheckResult:
    try:
        settings = load_settings()
        is_readable, reason = workbook_is_readable(settings)
        if is_readable:
            return HealthCheckResult("Workbook", True, f"Readable ({settings.workbook_path})")
        return HealthCheckResult("Workbook", False, reason or "Workbook is not readable")
    except Exception as exc:
        return HealthCheckResult("Workbook", False, f"Check failed: {exc}")


def run_health_checks() -> list[HealthCheckResult]:
    return [
        check_configuration(),
        check_ollama(),
        check_playwright_chromium(),
        check_output_dir(),
        check_workbook(),
    ]
