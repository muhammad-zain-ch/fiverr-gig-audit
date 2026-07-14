from pathlib import Path

import pytest

import main
from config.settings import Settings
from integrations.workbook_adapter import KeywordWriteEntry, KeywordWriteSummary, WorkbookAdapterError
from services.keyword_verification import VerificationPlan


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
    )


def make_plan(entries=None, **overrides) -> VerificationPlan:
    plan = VerificationPlan(
        seed_rows_processed=1,
        suggestions_found=2,
        category_hints_found=1,
        exact_matches=1,
        new_suggestions=1,
        entries=entries if entries is not None else [
            KeywordWriteEntry(keyword="claude code", category="AI", source="Both", live_verified=True),
            KeywordWriteEntry(
                keyword="claude prompts", category="Writing", source="Fiverr Autocomplete", live_verified=True
            ),
        ],
    )
    for key, value in overrides.items():
        setattr(plan, key, value)
    return plan


def test_verify_dry_run_does_not_write_and_reports_summary(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    mocker.patch("main.select_seed_queries", return_value=["claude"])
    mocker.patch("main.build_verification_plan", return_value=make_plan())
    preview_mock = mocker.patch(
        "main.preview_keyword_summary_write",
        return_value=KeywordWriteSummary(inserted=1, updated=1),
    )
    write_mock = mocker.patch("main.write_keyword_summary_transaction")

    exit_code = main.main(["verify", "--niche", "claude", "--dry-run"])

    assert exit_code == 0
    preview_mock.assert_called_once()
    write_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "DRY RUN" in captured.out
    assert "Exact matches: 1" in captured.out
    assert "New keyword suggestions: 1" in captured.out


def test_verify_real_mode_writes_and_creates_backup(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    mocker.patch("main.select_seed_queries", return_value=["claude"])
    mocker.patch("main.build_verification_plan", return_value=make_plan())
    preview_mock = mocker.patch("main.preview_keyword_summary_write")
    write_mock = mocker.patch(
        "main.write_keyword_summary_transaction",
        return_value=KeywordWriteSummary(
            inserted=1, updated=1, backup_path=Path("output/backups/backup_456.xlsm")
        ),
    )

    exit_code = main.main(["verify", "--niche", "claude"])

    assert exit_code == 0
    write_mock.assert_called_once()
    preview_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "backup_456.xlsm" in captured.out
    assert "Inserted rows: 1" in captured.out
    assert "Updated rows: 1" in captured.out


def test_verify_all_pending_selects_pending_rows(mocker):
    mocker.patch("main.load_settings", return_value=make_settings())
    select_mock = mocker.patch("main.select_seed_queries", return_value=["claude ai", "claude prompts"])
    mocker.patch("main.build_verification_plan", return_value=make_plan())
    mocker.patch(
        "main.write_keyword_summary_transaction",
        return_value=KeywordWriteSummary(inserted=2, updated=0, backup_path=Path("backup.xlsm")),
    )

    exit_code = main.main(["verify", "--all-pending"])

    assert exit_code == 0
    select_mock.assert_called_once()
    _, kwargs = select_mock.call_args
    assert kwargs["all_pending"] is True


def test_verify_no_seed_rows_fails_without_writing(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    mocker.patch("main.select_seed_queries", return_value=[])
    plan_mock = mocker.patch("main.build_verification_plan")
    write_mock = mocker.patch("main.write_keyword_summary_transaction")

    exit_code = main.main(["verify", "--niche", "claude"])

    assert exit_code == 2
    plan_mock.assert_not_called()
    write_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "No seed rows" in captured.out


def test_verify_autocomplete_failure_yields_no_changes_and_skips_write(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    mocker.patch("main.select_seed_queries", return_value=["badseed"])
    mocker.patch(
        "main.build_verification_plan",
        return_value=make_plan(entries=[], warnings=["Seed 'badseed': autocomplete failed"]),
    )
    write_mock = mocker.patch("main.write_keyword_summary_transaction")

    exit_code = main.main(["verify", "--niche", "badseed"])

    assert exit_code == 1
    write_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "No verified keyword changes to write" in captured.out
    assert "autocomplete failed" in captured.out


def test_verify_protected_or_manual_column_write_failure_reports_and_exits_nonzero(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    mocker.patch("main.select_seed_queries", return_value=["claude"])
    mocker.patch("main.build_verification_plan", return_value=make_plan())
    mocker.patch(
        "main.write_keyword_summary_transaction",
        side_effect=WorkbookAdapterError(
            "Column 'E' on sheet 'Keyword Summary' is manual-only and cannot be written by automation"
        ),
    )

    exit_code = main.main(["verify", "--niche", "claude"])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert "manual-only" in captured.out


def test_verify_requires_niche_or_all_pending():
    with pytest.raises(SystemExit) as exc_info:
        main.main(["verify"])
    assert exc_info.value.code == 2


def test_verify_rejects_niche_and_all_pending_together():
    with pytest.raises(SystemExit) as exc_info:
        main.main(["verify", "--niche", "claude", "--all-pending"])
    assert exc_info.value.code == 2
