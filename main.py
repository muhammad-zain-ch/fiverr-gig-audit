import argparse
import asyncio
import sys

from config.settings import load_settings
from integrations.workbook_adapter import (
    KeywordWriteEntry,
    WorkbookAdapterError,
    preview_keyword_summary_write,
    write_keyword_summary_transaction,
)
from models.keyword import ResearchResult
from services.health_service import run_health_checks
from services.keyword_verification import (
    VerificationPlan,
    build_verification_plan,
    select_seed_queries,
)
from services.ollama_service import generate_research_result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py", description="Fiverr Niche Audit CLI"
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("health", help="Check configuration, Ollama, Playwright, and output directory")

    generate_parser = subparsers.add_parser(
        "generate", help="Generate keywords for a niche and write them to the workbook"
    )
    generate_parser.add_argument("--niche", required=True, help="Niche to generate keywords for")
    generate_parser.add_argument("--count", required=True, type=int, help="Number of keywords to generate")
    generate_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run generation and validation without writing to the workbook",
    )

    verify_parser = subparsers.add_parser(
        "verify", help="Verify keywords against Fiverr autocomplete and update the workbook"
    )
    verify_group = verify_parser.add_mutually_exclusive_group(required=True)
    verify_group.add_argument("--niche", help="Niche/keyword to verify via Fiverr autocomplete")
    verify_group.add_argument(
        "--all-pending",
        action="store_true",
        help="Verify all Keyword Summary rows where Live Verified? is blank or No",
    )
    verify_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run verification and merge without writing to the workbook",
    )

    return parser


def run_health_command() -> int:
    results = run_health_checks()
    all_ok = True
    for result in results:
        status = "OK" if result.ok else "FAIL"
        print(f"[{status}] {result.name}: {result.message}")
        if not result.ok:
            all_ok = False
    return 0 if all_ok else 1


def _count_duplicate_warnings(warnings: list[str]) -> int:
    return sum(1 for warning in warnings if "duplicate normalized keyword" in warning.lower())


def _print_generate_summary(
    niche: str,
    requested_count: int,
    result: ResearchResult,
    inserted: int,
    updated: int,
    duplicates_skipped: int,
    workbook_path,
    backup_path,
    dry_run: bool,
) -> None:
    print(f"Niche: {niche}")
    print(f"Requested count: {requested_count}")
    print(f"Valid generated count: {len(result.keywords)}")
    print(f"Inserted rows: {inserted}")
    print(f"Updated rows: {updated}")
    print(f"Duplicates skipped: {duplicates_skipped}")
    print(f"Workbook path: {workbook_path}")
    if dry_run:
        print("Backup path: (dry run - no backup created)")
    else:
        print(f"Backup path: {backup_path}")
    if result.warnings:
        print("Warnings:")
        for warning in result.warnings:
            print(f"  - {warning}")
    if dry_run:
        print("[DRY RUN] No changes were written to the workbook.")


def run_generate_command(args: argparse.Namespace) -> int:
    settings = load_settings()

    niche = (args.niche or "").strip()
    if not niche:
        print("[FAIL] Niche is required and cannot be empty")
        return 2
    if len(niche) > settings.niche_max_length:
        print(f"[FAIL] Niche exceeds maximum length of {settings.niche_max_length} characters")
        return 2

    count = args.count
    if count < settings.keyword_count_min or count > settings.keyword_count_max:
        print(
            f"[FAIL] Count must be between {settings.keyword_count_min} and "
            f"{settings.keyword_count_max}"
        )
        return 2

    result = generate_research_result(niche, count, settings=settings)
    duplicates_skipped = _count_duplicate_warnings(result.warnings)

    if not result.keywords:
        print("[FAIL] No valid keywords were generated")
        for warning in result.warnings:
            print(f"  - {warning}")
        return 1

    entries = [
        KeywordWriteEntry(
            keyword=keyword_result.keyword,
            category=keyword_result.category,
            source="Ollama",
            live_verified=False,
        )
        for keyword_result in result.keywords
    ]

    try:
        if args.dry_run:
            write_summary = preview_keyword_summary_write(entries, settings=settings)
            backup_path = None
        else:
            write_summary = write_keyword_summary_transaction(entries, settings=settings)
            backup_path = write_summary.backup_path
    except WorkbookAdapterError as exc:
        print(f"[FAIL] Workbook write failed: {exc}")
        return 1

    _print_generate_summary(
        niche,
        count,
        result,
        write_summary.inserted,
        write_summary.updated,
        duplicates_skipped,
        settings.workbook_path,
        backup_path,
        args.dry_run,
    )
    return 0


def _print_verify_summary(
    plan: VerificationPlan,
    inserted: int,
    updated: int,
    skipped_duplicates: int,
    workbook_path,
    backup_path,
    dry_run: bool,
) -> None:
    print(f"Seed rows processed: {plan.seed_rows_processed}")
    print(f"Autocomplete suggestions found: {plan.suggestions_found}")
    print(f"Category hints found: {plan.category_hints_found}")
    print(f"Exact matches: {plan.exact_matches}")
    print(f"New keyword suggestions: {plan.new_suggestions}")
    print(f"Inserted rows: {inserted}")
    print(f"Updated rows: {updated}")
    print(f"Skipped duplicates: {skipped_duplicates}")
    print(f"Workbook path: {workbook_path}")
    if dry_run:
        print("Backup path: (dry run - no backup created)")
    else:
        print(f"Backup path: {backup_path}")
    if plan.warnings:
        print("Warnings:")
        for warning in plan.warnings:
            print(f"  - {warning}")
    if dry_run:
        print("[DRY RUN] No changes were written to the workbook.")


def run_verify_command(args: argparse.Namespace) -> int:
    settings = load_settings()

    seed_queries = select_seed_queries(
        niche=args.niche, all_pending=args.all_pending, settings=settings
    )
    if not seed_queries:
        print("[FAIL] No seed rows were selected for verification")
        return 2

    plan = asyncio.run(build_verification_plan(seed_queries, settings=settings))

    if not plan.entries:
        print("[FAIL] No verified keyword changes to write")
        for warning in plan.warnings:
            print(f"  - {warning}")
        return 1

    try:
        if args.dry_run:
            write_summary = preview_keyword_summary_write(plan.entries, settings=settings)
            backup_path = None
        else:
            write_summary = write_keyword_summary_transaction(plan.entries, settings=settings)
            backup_path = write_summary.backup_path
    except WorkbookAdapterError as exc:
        print(f"[FAIL] Workbook write failed: {exc}")
        return 1

    _print_verify_summary(
        plan,
        write_summary.inserted,
        write_summary.updated,
        write_summary.skipped_duplicates,
        settings.workbook_path,
        backup_path,
        args.dry_run,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "health":
        return run_health_command()
    if args.command == "generate":
        return run_generate_command(args)
    if args.command == "verify":
        return run_verify_command(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
