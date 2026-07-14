from pathlib import Path

import main
from config.settings import Settings
from integrations.workbook_adapter import KeywordWriteSummary
from models.keyword import KeywordResult, ResearchResult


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


def make_keyword_result(keyword: str, category: str | None = "AI") -> KeywordResult:
    return KeywordResult(
        keyword=keyword,
        normalized_keyword=keyword.lower(),
        category=category,
        source="ollama",
        seed_query="claude",
    )


def test_generate_dry_run_does_not_write_and_reports_summary(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    result = ResearchResult(
        niche="claude",
        requested_count=2,
        keywords=[make_keyword_result("claude code"), make_keyword_result("claude ai")],
        status="completed",
        warnings=[],
    )
    mocker.patch("main.generate_research_result", return_value=result)
    preview_mock = mocker.patch(
        "main.preview_keyword_summary_write",
        return_value=KeywordWriteSummary(inserted=2, updated=0),
    )
    write_mock = mocker.patch("main.write_keyword_summary_transaction")

    exit_code = main.main(["generate", "--niche", "claude", "--count", "2", "--dry-run"])

    assert exit_code == 0
    preview_mock.assert_called_once()
    write_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "DRY RUN" in captured.out
    assert "Inserted rows: 2" in captured.out


def test_generate_real_mode_writes_and_creates_backup(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    result = ResearchResult(
        niche="claude",
        requested_count=2,
        keywords=[make_keyword_result("claude code"), make_keyword_result("claude ai")],
        status="completed",
        warnings=[],
    )
    mocker.patch("main.generate_research_result", return_value=result)
    preview_mock = mocker.patch("main.preview_keyword_summary_write")
    write_mock = mocker.patch(
        "main.write_keyword_summary_transaction",
        return_value=KeywordWriteSummary(
            inserted=2, updated=0, backup_path=Path("output/backups/backup_123.xlsm")
        ),
    )

    exit_code = main.main(["generate", "--niche", "claude", "--count", "2"])

    assert exit_code == 0
    write_mock.assert_called_once()
    preview_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "backup_123.xlsm" in captured.out
    assert "Inserted rows: 2" in captured.out


def test_generate_partial_result_still_writes_with_warnings(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    result = ResearchResult(
        niche="claude",
        requested_count=5,
        keywords=[make_keyword_result("claude code")],
        status="partial",
        warnings=["Only 1 of 5 requested keywords were generated after 3 attempt(s)"],
    )
    mocker.patch("main.generate_research_result", return_value=result)
    write_mock = mocker.patch(
        "main.write_keyword_summary_transaction",
        return_value=KeywordWriteSummary(inserted=1, updated=0, backup_path=Path("backup.xlsm")),
    )

    exit_code = main.main(["generate", "--niche", "claude", "--count", "5"])

    assert exit_code == 0
    write_mock.assert_called_once()
    captured = capsys.readouterr()
    assert "Only 1 of 5" in captured.out


def test_generate_reports_duplicate_rows(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    result = ResearchResult(
        niche="claude",
        requested_count=2,
        keywords=[make_keyword_result("claude code")],
        status="partial",
        warnings=["Attempt 1: Rejected 'claude code': duplicate normalized keyword"],
    )
    mocker.patch("main.generate_research_result", return_value=result)
    write_mock = mocker.patch(
        "main.write_keyword_summary_transaction",
        return_value=KeywordWriteSummary(inserted=0, updated=1, backup_path=Path("backup.xlsm")),
    )

    exit_code = main.main(["generate", "--niche", "claude", "--count", "2"])

    assert exit_code == 0
    write_mock.assert_called_once()
    captured = capsys.readouterr()
    assert "Duplicates skipped: 1" in captured.out
    assert "Updated rows: 1" in captured.out


def test_generate_complete_failure_returns_nonzero_and_skips_write(mocker, capsys):
    mocker.patch("main.load_settings", return_value=make_settings())
    result = ResearchResult(
        niche="claude",
        requested_count=3,
        keywords=[],
        status="failed",
        warnings=["No valid keywords were generated after 3 attempt(s)"],
    )
    mocker.patch("main.generate_research_result", return_value=result)
    write_mock = mocker.patch("main.write_keyword_summary_transaction")
    preview_mock = mocker.patch("main.preview_keyword_summary_write")

    exit_code = main.main(["generate", "--niche", "claude", "--count", "3"])

    assert exit_code == 1
    write_mock.assert_not_called()
    preview_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "No valid keywords were generated" in captured.out


def test_generate_rejects_empty_niche(mocker):
    mocker.patch("main.load_settings", return_value=make_settings())
    generate_mock = mocker.patch("main.generate_research_result")

    exit_code = main.main(["generate", "--niche", "   ", "--count", "5"])

    assert exit_code == 2
    generate_mock.assert_not_called()


def test_generate_rejects_count_out_of_range(mocker):
    mocker.patch("main.load_settings", return_value=make_settings())
    generate_mock = mocker.patch("main.generate_research_result")

    exit_code = main.main(["generate", "--niche", "claude", "--count", "999"])

    assert exit_code == 2
    generate_mock.assert_not_called()
