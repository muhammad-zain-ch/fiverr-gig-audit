from pathlib import Path

from config.settings import load_settings


def test_playwright_headless_defaults_to_true(mocker, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("")
    mocker.patch("config.settings.BASE_DIR", tmp_path)
    mocker.patch.dict("os.environ", {}, clear=False)
    mocker.patch("os.getenv", side_effect=lambda key, default=None: default)

    settings = load_settings()

    assert settings.playwright_headless is True


def test_playwright_headless_parses_false_from_env(mocker):
    mocker.patch(
        "os.getenv",
        side_effect=lambda key, default=None: "false" if key == "PLAYWRIGHT_HEADLESS" else default,
    )

    settings = load_settings()

    assert settings.playwright_headless is False


def test_persistent_profile_defaults(mocker):
    mocker.patch("os.getenv", side_effect=lambda key, default=None: default)

    settings = load_settings()

    assert settings.playwright_use_persistent_profile is False
    assert settings.playwright_profile_dir == Path(".playwright-profile")
    assert settings.playwright_browser_channel == "chrome"


def test_persistent_profile_dir_is_project_local_not_real_chrome_profile(mocker):
    mocker.patch("os.getenv", side_effect=lambda key, default=None: default)

    settings = load_settings()

    profile_dir_str = str(settings.playwright_profile_dir)
    assert "Google/Chrome" not in profile_dir_str
    assert ".config/google-chrome" not in profile_dir_str
    assert not settings.playwright_profile_dir.is_absolute()


def test_persistent_profile_parses_env_overrides(mocker):
    values = {
        "PLAYWRIGHT_USE_PERSISTENT_PROFILE": "true",
        "PLAYWRIGHT_PROFILE_DIR": "output/test-profile",
        "PLAYWRIGHT_BROWSER_CHANNEL": "chromium",
    }
    mocker.patch("os.getenv", side_effect=lambda key, default=None: values.get(key, default))

    settings = load_settings()

    assert settings.playwright_use_persistent_profile is True
    assert settings.playwright_profile_dir == Path("output/test-profile")
    assert settings.playwright_browser_channel == "chromium"
