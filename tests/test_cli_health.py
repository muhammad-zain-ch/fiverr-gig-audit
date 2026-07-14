from services.health_service import HealthCheckResult
import main


def test_health_command_all_ok(mocker):
    mocker.patch(
        "main.run_health_checks",
        return_value=[
            HealthCheckResult("Configuration", True, "Loaded"),
            HealthCheckResult("Ollama", True, "Reachable"),
            HealthCheckResult("Playwright Chromium", True, "Launched"),
            HealthCheckResult("Output Directory", True, "Writable"),
        ],
    )
    exit_code = main.main(["health"])
    assert exit_code == 0


def test_health_command_with_failure(mocker):
    mocker.patch(
        "main.run_health_checks",
        return_value=[
            HealthCheckResult("Configuration", True, "Loaded"),
            HealthCheckResult("Ollama", False, "Unreachable"),
            HealthCheckResult("Playwright Chromium", True, "Launched"),
            HealthCheckResult("Output Directory", True, "Writable"),
        ],
    )
    exit_code = main.main(["health"])
    assert exit_code == 1


def test_no_command_prints_help_and_returns_error(capsys):
    exit_code = main.main([])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "usage" in captured.out.lower()


def test_help_flag_exits_zero(capsys):
    try:
        main.main(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    captured = capsys.readouterr()
    assert "health" in captured.out.lower()
