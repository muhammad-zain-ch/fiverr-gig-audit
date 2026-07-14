import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from config.settings import Settings, load_settings
from services.keyword_validator import clean_display_text, normalize_keyword

KEYWORD_SUMMARY_SHEET = "Keyword Summary"
GIG_AUDIT_SHEET = "Gig Audit"

REQUIRED_SHEETS = [
    "How to Use",
    "Settings",
    "Lists",
    KEYWORD_SUMMARY_SHEET,
    GIG_AUDIT_SHEET,
    "Dashboard",
]

HEADER_ROW = 3

SHEET_DATA_START_ROW = {
    KEYWORD_SUMMARY_SHEET: 4,
    GIG_AUDIT_SHEET: 5,
}

SHEET_MAX_ROW = {
    KEYWORD_SUMMARY_SHEET: 203,
    GIG_AUDIT_SHEET: 1005,
}

APPROVED_WRITABLE_COLUMNS = {
    KEYWORD_SUMMARY_SHEET: ["A", "B", "C", "D", "F", "G"],
    GIG_AUDIT_SHEET: ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "M", "S", "U"],
}

MANUAL_ONLY_COLUMNS = {
    KEYWORD_SUMMARY_SHEET: ["E", "U", "V", "Z", "AA", "AC"],
    GIG_AUDIT_SHEET: ["L", "R", "T"],
}

PROTECTED_FORMULA_COLUMNS = {
    KEYWORD_SUMMARY_SHEET: [
        "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T",
        "W", "X", "Y", "AB", "AD", "AE", "AF", "AG", "AH",
    ],
    GIG_AUDIT_SHEET: ["N", "O", "P", "Q", "V", "W", "X", "Y"],
}

EXPECTED_HEADERS = {
    KEYWORD_SUMMARY_SHEET: {
        "A": "Keyword",
        "B": "Category",
        "C": "Keyword Source",
        "D": "Live Verified?",
        "F": "Fiverr Search URL",
        "G": "Displayed Results",
        "E": "Buyer Awareness",
        "U": "Decision",
        "V": "Manual Notes",
        "Z": "Keyword Role (Manual)",
        "AA": "Primary Keyword (Manual)",
        "AC": "Role Notes",
    },
    GIG_AUDIT_SHEET: {
        "A": "Audit Date",
        "B": "Keyword",
        "C": "Gig Title",
        "D": "Seller Name",
        "E": "Seller Level",
        "F": "Gig Reviews",
        "G": "Public Total Orders (Optional)",
        "H": "Latest Review Date",
        "I": "Reviews in Last 30 Days",
        "J": "Orders in Queue",
        "M": "Sponsored?",
        "S": "Gig URL",
        "U": "Search Position",
        "L": "Exact Relevance?",
        "R": "Notes",
        "T": "Service Segment",
    },
}

KEYWORD_SOURCE_MAPPING = {
    "Ollama": "Research Hypothesis",
    "Fiverr Autocomplete": "Fiverr Autocomplete",
    "Fiverr Search Page": "Fiverr Search Page",
    "Both": "Fiverr Keyword Research",
}


class WorkbookAdapterError(Exception):
    pass


def validate_workbook_exists(settings: Settings | None = None) -> Path:
    settings = settings or load_settings()
    workbook_path = settings.workbook_path
    if not workbook_path.is_file():
        raise WorkbookAdapterError(f"Workbook not found at {workbook_path}")
    return workbook_path


def load_workbook_safely(settings: Settings | None = None) -> Workbook:
    settings = settings or load_settings()
    workbook_path = validate_workbook_exists(settings)

    try:
        workbook = load_workbook(filename=workbook_path, keep_vba=settings.workbook_keep_vba)
    except Exception as exc:
        raise WorkbookAdapterError(f"Workbook could not be loaded with VBA preserved: {exc}") from exc

    verify_vba_preserved(workbook, settings)

    return workbook


def verify_vba_preserved(workbook: Workbook, settings: Settings | None = None) -> None:
    settings = settings or load_settings()
    if settings.workbook_keep_vba and workbook.vba_archive is None:
        raise WorkbookAdapterError("Workbook loaded but VBA archive was not preserved")


def verify_required_sheets(workbook: Workbook) -> None:
    missing = [name for name in REQUIRED_SHEETS if name not in workbook.sheetnames]
    if missing:
        raise WorkbookAdapterError(f"Missing required sheet(s): {', '.join(missing)}")


def verify_required_headers(workbook: Workbook) -> None:
    mismatches: list[str] = []

    for sheet_name, expected_columns in EXPECTED_HEADERS.items():
        worksheet = get_sheet(workbook, sheet_name)
        for column, expected_header in expected_columns.items():
            actual_header = worksheet[f"{column}{HEADER_ROW}"].value
            if actual_header != expected_header:
                mismatches.append(
                    f"{sheet_name}!{column}{HEADER_ROW} expected '{expected_header}' got {actual_header!r}"
                )

    if mismatches:
        raise WorkbookAdapterError(f"Header mismatch: {'; '.join(mismatches)}")


def get_sheet(workbook: Workbook, sheet_name: str) -> Worksheet:
    if sheet_name not in workbook.sheetnames:
        raise WorkbookAdapterError(f"Sheet '{sheet_name}' not found in workbook")
    return workbook[sheet_name]


def read_approved_rows(
    workbook: Workbook, sheet_name: str, max_row: int
) -> list[dict[str, object]]:
    if sheet_name not in APPROVED_WRITABLE_COLUMNS:
        raise WorkbookAdapterError(f"No approved column mapping for sheet '{sheet_name}'")

    worksheet = get_sheet(workbook, sheet_name)
    start_row = SHEET_DATA_START_ROW[sheet_name]
    columns = APPROVED_WRITABLE_COLUMNS[sheet_name]

    rows: list[dict[str, object]] = []
    for row_number in range(start_row, max_row + 1):
        row_values = {
            column: worksheet[f"{column}{row_number}"].value for column in columns
        }
        rows.append(row_values)
    return rows


def get_next_writable_row(
    workbook: Workbook, sheet_name: str, key_column: str = "A"
) -> int:
    if sheet_name not in SHEET_DATA_START_ROW:
        raise WorkbookAdapterError(f"No data-start row configured for sheet '{sheet_name}'")

    worksheet = get_sheet(workbook, sheet_name)
    start_row = SHEET_DATA_START_ROW[sheet_name]
    max_row = SHEET_MAX_ROW[sheet_name]

    row_number = start_row
    while worksheet[f"{key_column}{row_number}"].value not in (None, ""):
        row_number += 1
        if row_number > max_row:
            raise WorkbookAdapterError(
                f"Sheet '{sheet_name}' has reached its configured capacity of {max_row} rows"
            )
    return row_number


def validate_target_cell_is_writable(sheet_name: str, column: str) -> None:
    protected_columns = PROTECTED_FORMULA_COLUMNS.get(sheet_name, [])
    manual_only_columns = MANUAL_ONLY_COLUMNS.get(sheet_name, [])
    approved_columns = APPROVED_WRITABLE_COLUMNS.get(sheet_name, [])

    if column in protected_columns:
        raise WorkbookAdapterError(
            f"Column '{column}' on sheet '{sheet_name}' is formula-driven and cannot be written to"
        )
    if column in manual_only_columns:
        raise WorkbookAdapterError(
            f"Column '{column}' on sheet '{sheet_name}' is manual-only and cannot be written by automation"
        )
    if column not in approved_columns:
        raise WorkbookAdapterError(
            f"Column '{column}' on sheet '{sheet_name}' is not an approved writable column"
        )


def create_backup(settings: Settings | None = None) -> Path:
    settings = settings or load_settings()
    workbook_path = validate_workbook_exists(settings)

    backup_directory = settings.workbook_backup_directory
    backup_directory.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backup_directory / f"{workbook_path.stem}_{timestamp}{workbook_path.suffix}"

    shutil.copy2(workbook_path, backup_path)
    return backup_path


def find_existing_normalized_keywords(workbook: Workbook) -> set[str]:
    worksheet = get_sheet(workbook, KEYWORD_SUMMARY_SHEET)
    start_row = SHEET_DATA_START_ROW[KEYWORD_SUMMARY_SHEET]
    max_row = SHEET_MAX_ROW[KEYWORD_SUMMARY_SHEET]

    normalized_keywords: set[str] = set()
    for row_number in range(start_row, max_row + 1):
        keyword = worksheet[f"A{row_number}"].value
        if keyword:
            normalized_keywords.add(normalize_keyword(str(keyword)))
    return normalized_keywords


def read_keyword_summary_rows(workbook: Workbook) -> list[dict[str, object]]:
    worksheet = get_sheet(workbook, KEYWORD_SUMMARY_SHEET)
    start_row = SHEET_DATA_START_ROW[KEYWORD_SUMMARY_SHEET]
    max_row = SHEET_MAX_ROW[KEYWORD_SUMMARY_SHEET]

    rows: list[dict[str, object]] = []
    for row_number in range(start_row, max_row + 1):
        keyword = worksheet[f"A{row_number}"].value
        if not keyword:
            continue
        rows.append(
            {
                "row_number": row_number,
                "keyword": str(keyword),
                "normalized_keyword": normalize_keyword(str(keyword)),
                "category": worksheet[f"B{row_number}"].value,
                "source": worksheet[f"C{row_number}"].value,
                "live_verified": worksheet[f"D{row_number}"].value,
            }
        )
    return rows


def _normalized_gig_identity(title: object, seller: object) -> str:
    return normalize_keyword(f"{title or ''}|{seller or ''}")


def find_existing_gig(
    workbook: Workbook, gig_url: str | None, title: str | None, seller: str | None
) -> bool:
    worksheet = get_sheet(workbook, GIG_AUDIT_SHEET)
    start_row = SHEET_DATA_START_ROW[GIG_AUDIT_SHEET]
    max_row = SHEET_MAX_ROW[GIG_AUDIT_SHEET]

    normalized_gig_url = normalize_keyword(gig_url) if gig_url else None
    normalized_identity = _normalized_gig_identity(title, seller)

    for row_number in range(start_row, max_row + 1):
        existing_gig_url = worksheet[f"S{row_number}"].value
        if normalized_gig_url and existing_gig_url:
            if normalize_keyword(str(existing_gig_url)) == normalized_gig_url:
                return True

    for row_number in range(start_row, max_row + 1):
        existing_title = worksheet[f"C{row_number}"].value
        existing_seller = worksheet[f"D{row_number}"].value
        if existing_title or existing_seller:
            if _normalized_gig_identity(existing_title, existing_seller) == normalized_identity:
                return True

    return False


def workbook_exists(settings: Settings | None = None) -> bool:
    settings = settings or load_settings()
    return settings.workbook_path.is_file()


def workbook_is_readable(settings: Settings | None = None) -> tuple[bool, str | None]:
    try:
        workbook = load_workbook_safely(settings)
        verify_required_sheets(workbook)
        verify_required_headers(workbook)
        workbook.close()
        return True, None
    except WorkbookAdapterError as exc:
        return False, str(exc)


@dataclass
class KeywordWriteEntry:
    keyword: str
    category: str | None = None
    source: str = "Ollama"
    live_verified: bool = False
    fiverr_search_url: str | None = None
    displayed_results: str | None = None


@dataclass
class KeywordWriteSummary:
    inserted: int = 0
    updated: int = 0
    skipped_duplicates: int = 0
    backup_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


def build_keyword_source_label(source: str) -> str:
    if source not in KEYWORD_SOURCE_MAPPING:
        raise WorkbookAdapterError(f"Unknown keyword source '{source}'")
    return KEYWORD_SOURCE_MAPPING[source]


def _build_keyword_row_index(worksheet: Worksheet) -> dict[str, int]:
    start_row = SHEET_DATA_START_ROW[KEYWORD_SUMMARY_SHEET]
    max_row = SHEET_MAX_ROW[KEYWORD_SUMMARY_SHEET]

    index: dict[str, int] = {}
    for row_number in range(start_row, max_row + 1):
        keyword = worksheet[f"A{row_number}"].value
        if keyword:
            index[normalize_keyword(str(keyword))] = row_number
    return index


def _verify_protected_formulas_present(workbook: Workbook) -> None:
    missing: list[str] = []
    for sheet_name, protected_columns in PROTECTED_FORMULA_COLUMNS.items():
        worksheet = get_sheet(workbook, sheet_name)
        start_row = SHEET_DATA_START_ROW[sheet_name]
        for column in protected_columns:
            if worksheet[f"{column}{start_row}"].value is None:
                missing.append(f"{sheet_name}!{column}{start_row}")

    if missing:
        raise WorkbookAdapterError(
            f"Protected formula cell(s) missing after save: {', '.join(missing)}"
        )


def _insert_keyword_row(worksheet: Worksheet, row_number: int, entry: KeywordWriteEntry) -> None:
    for column in ("A", "B", "C", "D"):
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, column)

    source_label = build_keyword_source_label(entry.source)

    worksheet[f"A{row_number}"] = clean_display_text(entry.keyword)
    worksheet[f"B{row_number}"] = entry.category
    worksheet[f"C{row_number}"] = source_label
    worksheet[f"D{row_number}"] = "Yes" if entry.live_verified else "No"


def _update_keyword_row(worksheet: Worksheet, row_number: int, entry: KeywordWriteEntry) -> None:
    for column in ("A", "B", "C", "D"):
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, column)

    source_label = build_keyword_source_label(entry.source)

    worksheet[f"A{row_number}"] = clean_display_text(entry.keyword)
    if entry.category is not None:
        worksheet[f"B{row_number}"] = entry.category
    worksheet[f"C{row_number}"] = source_label
    worksheet[f"D{row_number}"] = "Yes" if entry.live_verified else "No"

    if entry.fiverr_search_url is not None:
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "F")
        worksheet[f"F{row_number}"] = entry.fiverr_search_url
    if entry.displayed_results is not None:
        validate_target_cell_is_writable(KEYWORD_SUMMARY_SHEET, "G")
        worksheet[f"G{row_number}"] = entry.displayed_results


def _save_workbook_safely(
    workbook: Workbook, target_path: Path, settings: Settings
) -> None:
    temp_path = target_path.with_name(f"{target_path.stem}.tmp{target_path.suffix}")

    try:
        workbook.save(temp_path)
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        raise WorkbookAdapterError(f"Failed to save workbook: {exc}") from exc

    try:
        validation_workbook = load_workbook(filename=temp_path, keep_vba=settings.workbook_keep_vba)
        try:
            verify_vba_preserved(validation_workbook, settings)
            verify_required_sheets(validation_workbook)
            verify_required_headers(validation_workbook)
            _verify_protected_formulas_present(validation_workbook)
        finally:
            validation_workbook.close()
    except WorkbookAdapterError:
        temp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        raise WorkbookAdapterError(f"Saved workbook failed post-save validation: {exc}") from exc

    shutil.move(str(temp_path), str(target_path))


def preview_keyword_summary_write(
    entries: list[KeywordWriteEntry], settings: Settings | None = None
) -> KeywordWriteSummary:
    settings = settings or load_settings()
    validate_workbook_exists(settings)

    workbook = load_workbook_safely(settings)
    try:
        verify_required_sheets(workbook)
        verify_required_headers(workbook)

        worksheet = get_sheet(workbook, KEYWORD_SUMMARY_SHEET)
        existing_index = _build_keyword_row_index(worksheet)
        seen_in_batch: set[str] = set()

        summary = KeywordWriteSummary()

        for entry in entries:
            normalized = normalize_keyword(entry.keyword) if entry.keyword else ""
            if not normalized:
                summary.skipped_duplicates += 1
                summary.warnings.append("Skipped entry with empty or invalid keyword")
                continue

            if normalized in existing_index or normalized in seen_in_batch:
                summary.updated += 1
            else:
                summary.inserted += 1
            seen_in_batch.add(normalized)

        return summary
    finally:
        workbook.close()


def write_keyword_summary_transaction(
    entries: list[KeywordWriteEntry],
    settings: Settings | None = None,
    create_backup_before_save: bool = True,
) -> KeywordWriteSummary:
    settings = settings or load_settings()
    workbook_path = validate_workbook_exists(settings)

    workbook = load_workbook_safely(settings)
    try:
        verify_required_sheets(workbook)
        verify_required_headers(workbook)

        worksheet = get_sheet(workbook, KEYWORD_SUMMARY_SHEET)
        existing_index = _build_keyword_row_index(worksheet)

        summary = KeywordWriteSummary()

        for entry in entries:
            normalized = normalize_keyword(entry.keyword) if entry.keyword else ""
            if not normalized:
                summary.skipped_duplicates += 1
                summary.warnings.append("Skipped entry with empty or invalid keyword")
                continue

            if normalized in existing_index:
                row_number = existing_index[normalized]
                _update_keyword_row(worksheet, row_number, entry)
                summary.updated += 1
            else:
                row_number = get_next_writable_row(workbook, KEYWORD_SUMMARY_SHEET)
                _insert_keyword_row(worksheet, row_number, entry)
                existing_index[normalized] = row_number
                summary.inserted += 1

        backup_path = None
        if create_backup_before_save:
            backup_path = create_backup(settings)
        summary.backup_path = backup_path

        _save_workbook_safely(workbook, workbook_path, settings)

        return summary
    finally:
        workbook.close()
