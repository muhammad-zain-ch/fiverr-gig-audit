from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook as openpyxl_load_workbook

from config.settings import Settings
from integrations.workbook_adapter import (
    EXPECTED_HEADERS,
    GIG_AUDIT_SHEET,
    KEYWORD_SOURCE_MAPPING,
    KEYWORD_SUMMARY_SHEET,
    PROTECTED_FORMULA_COLUMNS,
    REQUIRED_SHEETS,
    SHEET_DATA_START_ROW,
    SHEET_MAX_ROW,
    KeywordWriteEntry,
    WorkbookAdapterError,
    create_backup,
    find_existing_gig,
    find_existing_normalized_keywords,
    get_next_writable_row,
    load_workbook_safely,
    read_approved_rows,
    validate_target_cell_is_writable,
    validate_workbook_exists,
    verify_required_headers,
    verify_required_sheets,
    workbook_exists,
    workbook_is_readable,
    write_keyword_summary_transaction,
)

REAL_WORKBOOK_PATH = Path("data/Fiverr_Niche_Audit_Workbook.xlsm")


def make_settings(workbook_path: Path, backup_directory: Path | None = None) -> Settings:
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
        workbook_path=workbook_path,
        workbook_keep_vba=True,
        workbook_backup_directory=backup_directory or Path("output/backups"),
    )


def build_temp_workbook(tmp_path: Path, filename: str = "temp_workbook.xlsx") -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)

    for sheet_name in REQUIRED_SHEETS:
        worksheet = workbook.create_sheet(sheet_name)
        if sheet_name in EXPECTED_HEADERS:
            for column, header in EXPECTED_HEADERS[sheet_name].items():
                worksheet[f"{column}3"] = header
        if sheet_name in PROTECTED_FORMULA_COLUMNS:
            start_row = SHEET_DATA_START_ROW[sheet_name]
            for column in PROTECTED_FORMULA_COLUMNS[sheet_name]:
                worksheet[f"{column}{start_row}"] = f'=IF(A{start_row}="","",1)'

    workbook_path = tmp_path / filename
    workbook.save(workbook_path)
    return workbook_path


# --- Existence / load / VBA -------------------------------------------------


def test_workbook_exists_true_for_real_file():
    settings = make_settings(REAL_WORKBOOK_PATH)
    assert workbook_exists(settings) is True


def test_workbook_exists_false_for_missing_file():
    settings = make_settings(Path("data/does_not_exist.xlsm"))
    assert workbook_exists(settings) is False


def test_validate_workbook_exists_raises_for_missing_file():
    settings = make_settings(Path("data/does_not_exist.xlsm"))
    with pytest.raises(WorkbookAdapterError, match="not found"):
        validate_workbook_exists(settings)


def test_load_workbook_safely_missing_file_raises():
    settings = make_settings(Path("data/does_not_exist.xlsm"))
    with pytest.raises(WorkbookAdapterError, match="not found"):
        load_workbook_safely(settings)


def test_load_workbook_safely_with_temp_workbook(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    assert workbook is not None
    workbook.close()


def test_load_workbook_safely_with_real_workbook_preserves_vba():
    settings = make_settings(REAL_WORKBOOK_PATH)
    workbook = load_workbook_safely(settings)
    assert workbook.vba_archive is not None
    workbook.close()


# --- Required sheets / headers ----------------------------------------------


def test_verify_required_sheets_passes_for_complete_workbook(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    verify_required_sheets(workbook)
    workbook.close()


def test_verify_required_sheets_raises_when_sheet_missing(tmp_path):
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.create_sheet("Settings")
    workbook_path = tmp_path / "incomplete_workbook.xlsx"
    workbook.save(workbook_path)

    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    loaded = load_workbook_safely(settings)
    with pytest.raises(WorkbookAdapterError, match="Missing required sheet"):
        verify_required_sheets(loaded)
    loaded.close()


def test_verify_required_headers_passes_for_matching_workbook(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    verify_required_headers(workbook)
    workbook.close()


def test_verify_required_headers_raises_on_mismatch(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[KEYWORD_SUMMARY_SHEET]["A3"] = "Wrong Header"

    with pytest.raises(WorkbookAdapterError, match="Header mismatch"):
        verify_required_headers(workbook)
    workbook.close()


def test_verify_required_headers_passes_for_real_workbook():
    settings = make_settings(REAL_WORKBOOK_PATH)
    workbook = load_workbook_safely(settings)
    verify_required_headers(workbook)
    workbook.close()


# --- Reading approved rows / next writable row ------------------------------


def test_read_approved_rows_returns_expected_columns(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[KEYWORD_SUMMARY_SHEET]["A4"] = "logo design"

    rows = read_approved_rows(workbook, KEYWORD_SUMMARY_SHEET, max_row=4)
    assert rows[0]["A"] == "logo design"
    assert "H" not in rows[0]
    workbook.close()


def test_get_next_writable_row_finds_first_empty_row(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[KEYWORD_SUMMARY_SHEET]["A4"] = "logo design"
    workbook[KEYWORD_SUMMARY_SHEET]["A5"] = "flyer design"

    next_row = get_next_writable_row(workbook, KEYWORD_SUMMARY_SHEET)
    assert next_row == 6
    workbook.close()


def test_get_next_writable_row_raises_when_sheet_is_full(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    worksheet = workbook[KEYWORD_SUMMARY_SHEET]
    start_row = 4
    max_row = SHEET_MAX_ROW[KEYWORD_SUMMARY_SHEET]
    for row_number in range(start_row, max_row + 1):
        worksheet[f"A{row_number}"] = "filled"

    with pytest.raises(WorkbookAdapterError, match="capacity"):
        get_next_writable_row(workbook, KEYWORD_SUMMARY_SHEET)
    workbook.close()


# --- Writable-cell validation ------------------------------------------------


def test_validate_target_cell_is_writable_allows_approved_column():
    validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "A")
    validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "C")
    validate_target_cell_is_writable(GIG_AUDIT_SHEET, "K")


def test_validate_target_cell_is_writable_rejects_formula_column():
    with pytest.raises(WorkbookAdapterError, match="formula-driven"):
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "H")


def test_validate_target_cell_is_writable_rejects_manual_only_column():
    with pytest.raises(WorkbookAdapterError, match="manual-only"):
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "E")
    with pytest.raises(WorkbookAdapterError, match="manual-only"):
        validate_target_cell_is_writable(GIG_AUDIT_SHEET, "L")


def test_validate_target_cell_is_writable_rejects_unapproved_column():
    with pytest.raises(WorkbookAdapterError, match="not an approved writable column"):
        validate_target_cell_is_writable(GIG_AUDIT_SHEET, "ZZ")


# --- Backup -------------------------------------------------------------------


def test_create_backup_copies_temp_workbook(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    backup_directory = tmp_path / "backups"
    settings = make_settings(workbook_path, backup_directory)

    backup_path = create_backup(settings)

    assert backup_path.exists()
    assert backup_path.parent == backup_directory
    assert backup_path.read_bytes() == workbook_path.read_bytes()


def test_create_backup_raises_when_workbook_missing(tmp_path):
    settings = make_settings(tmp_path / "missing.xlsm", tmp_path / "backups")
    with pytest.raises(WorkbookAdapterError, match="not found"):
        create_backup(settings)


# --- Deduplication helpers ----------------------------------------------------


def test_find_existing_normalized_keywords(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[KEYWORD_SUMMARY_SHEET]["A4"] = "Claude Code"
    workbook[KEYWORD_SUMMARY_SHEET]["A5"] = "logo   design"

    normalized = find_existing_normalized_keywords(workbook)
    assert normalized == {"claude code", "logo design"}
    workbook.close()


def test_find_existing_gig_matches_by_url(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[GIG_AUDIT_SHEET]["S5"] = "https://www.fiverr.com/seller/gig-title"

    found = find_existing_gig(
        workbook,
        gig_url="https://www.fiverr.com/seller/gig-title",
        title="Different Title",
        seller="Different Seller",
    )
    assert found is True
    workbook.close()


def test_find_existing_gig_matches_by_title_and_seller_fallback(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)
    workbook[GIG_AUDIT_SHEET]["C5"] = "I will design a logo"
    workbook[GIG_AUDIT_SHEET]["D5"] = "seller_one"

    found = find_existing_gig(
        workbook, gig_url=None, title="I will design a logo", seller="seller_one"
    )
    assert found is True
    workbook.close()


def test_find_existing_gig_returns_false_when_no_match(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path)
    settings.workbook_keep_vba = False
    workbook = load_workbook_safely(settings)

    found = find_existing_gig(
        workbook, gig_url="https://example.com/none", title="Nothing", seller="Nobody"
    )
    assert found is False
    workbook.close()


# --- Keyword source mapping ----------------------------------------------------


def test_keyword_source_mapping_values():
    assert KEYWORD_SOURCE_MAPPING["Ollama"] == "Research Hypothesis"
    assert KEYWORD_SOURCE_MAPPING["Fiverr Autocomplete"] == "Fiverr Autocomplete"
    assert KEYWORD_SOURCE_MAPPING["Fiverr Search Page"] == "Fiverr Search Page"
    assert KEYWORD_SOURCE_MAPPING["Both"] == "Fiverr Keyword Research"


# --- Readability convenience wrapper -------------------------------------------


def test_workbook_is_readable_for_real_file():
    settings = make_settings(REAL_WORKBOOK_PATH)
    is_readable, reason = workbook_is_readable(settings)
    assert is_readable is True
    assert reason is None


def test_workbook_is_readable_false_for_missing_file():
    settings = make_settings(Path("data/does_not_exist.xlsm"))
    is_readable, reason = workbook_is_readable(settings)
    assert is_readable is False
    assert "not found" in reason.lower()


# --- Keyword Summary write transaction -----------------------------------------


def test_write_keyword_summary_transaction_inserts_new_keyword(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")

    summary = write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics & Design", source="Ollama")],
        settings=settings,
    )

    assert summary.inserted == 1
    assert summary.updated == 0
    assert summary.skipped_duplicates == 0
    assert summary.backup_path is not None

    saved = openpyxl_load_workbook(workbook_path)
    worksheet = saved[KEYWORD_SUMMARY_SHEET]
    assert worksheet["A4"].value == "Logo Design"
    assert worksheet["B4"].value == "Graphics & Design"
    assert worksheet["C4"].value == "Research Hypothesis"
    assert worksheet["D4"].value == "No"
    assert worksheet["F4"].value is None
    assert worksheet["G4"].value is None
    saved.close()


def test_write_keyword_summary_transaction_updates_existing_keyword(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")

    write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics", source="Ollama")],
        settings=settings,
    )

    summary = write_keyword_summary_transaction(
        [
            KeywordWriteEntry(
                keyword="logo   design",
                source="Fiverr Autocomplete",
                live_verified=True,
                fiverr_search_url="https://fiverr.com/search?q=logo",
                displayed_results="1,234",
            )
        ],
        settings=settings,
    )

    assert summary.inserted == 0
    assert summary.updated == 1

    saved = openpyxl_load_workbook(workbook_path)
    worksheet = saved[KEYWORD_SUMMARY_SHEET]
    assert worksheet["A5"].value is None
    assert worksheet["A4"].value == "logo design"
    assert worksheet["C4"].value == "Fiverr Autocomplete"
    assert worksheet["D4"].value == "Yes"
    assert worksheet["F4"].value == "https://fiverr.com/search?q=logo"
    assert worksheet["G4"].value == "1,234"
    assert worksheet["B4"].value == "Graphics"
    saved.close()


def test_write_keyword_summary_transaction_handles_normalized_duplicate_within_batch(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")

    summary = write_keyword_summary_transaction(
        [
            KeywordWriteEntry(keyword="Claude Code", category="AI", source="Ollama"),
            KeywordWriteEntry(keyword="claude   code", category="AI Development", source="Ollama"),
        ],
        settings=settings,
    )

    assert summary.inserted == 1
    assert summary.updated == 1

    saved = openpyxl_load_workbook(workbook_path)
    worksheet = saved[KEYWORD_SUMMARY_SHEET]
    assert worksheet["A4"].value == "claude code"
    assert worksheet["A5"].value is None
    saved.close()


def test_write_keyword_summary_transaction_preserves_protected_formulas(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")

    write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics", source="Ollama")],
        settings=settings,
    )

    saved = openpyxl_load_workbook(workbook_path)
    worksheet = saved[KEYWORD_SUMMARY_SHEET]
    for column in PROTECTED_FORMULA_COLUMNS[KEYWORD_SUMMARY_SHEET]:
        cell = worksheet[f"{column}4"]
        assert cell.value is not None
        assert str(cell.value).startswith("=")
    saved.close()


def test_write_keyword_summary_transaction_preserves_manual_only_cells(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")

    write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics", source="Ollama")],
        settings=settings,
    )

    saved = openpyxl_load_workbook(workbook_path)
    worksheet = saved[KEYWORD_SUMMARY_SHEET]
    worksheet["E4"] = "High"
    worksheet["V4"] = "Manual note"
    saved.save(workbook_path)
    saved.close()

    write_keyword_summary_transaction(
        [
            KeywordWriteEntry(
                keyword="logo design", source="Fiverr Search Page", live_verified=True
            )
        ],
        settings=settings,
    )

    reloaded = openpyxl_load_workbook(workbook_path)
    worksheet = reloaded[KEYWORD_SUMMARY_SHEET]
    assert worksheet["E4"].value == "High"
    assert worksheet["V4"].value == "Manual note"
    reloaded.close()


def test_write_keyword_summary_transaction_creates_exactly_one_backup(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    backup_directory = tmp_path / "backups"
    settings = make_settings(workbook_path, backup_directory)

    write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics", source="Ollama")],
        settings=settings,
    )

    backups = list(backup_directory.glob("*"))
    assert len(backups) == 1
    assert backups[0].exists()


def test_write_keyword_summary_transaction_raises_on_capacity_and_does_not_modify_original(
    tmp_path,
):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")
    settings.workbook_keep_vba = False

    workbook = load_workbook_safely(settings)
    worksheet = workbook[KEYWORD_SUMMARY_SHEET]
    start_row = SHEET_DATA_START_ROW[KEYWORD_SUMMARY_SHEET]
    max_row = SHEET_MAX_ROW[KEYWORD_SUMMARY_SHEET]
    for row_number in range(start_row, max_row + 1):
        worksheet[f"A{row_number}"] = f"keyword {row_number}"
    workbook.save(workbook_path)
    workbook.close()

    original_bytes = workbook_path.read_bytes()

    with pytest.raises(WorkbookAdapterError, match="capacity"):
        write_keyword_summary_transaction(
            [KeywordWriteEntry(keyword="One Too Many", source="Ollama")],
            settings=settings,
        )

    assert workbook_path.read_bytes() == original_bytes
    assert not list((tmp_path / "backups").glob("*"))


def test_write_keyword_summary_transaction_with_vba_disabled(tmp_path):
    workbook_path = build_temp_workbook(tmp_path)
    settings = make_settings(workbook_path, tmp_path / "backups")
    settings.workbook_keep_vba = False

    summary = write_keyword_summary_transaction(
        [KeywordWriteEntry(keyword="Logo Design", category="Graphics", source="Ollama")],
        settings=settings,
    )

    assert summary.inserted == 1
