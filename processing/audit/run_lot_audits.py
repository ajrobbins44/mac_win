from collections import Counter, defaultdict
from processing.audit.lot_audits import(
    audit_shared_lot_fields,
    audit_lot_auction_fields,
    sample_shared_field_disagreements,
    find_summaries_without_details,
)

from processing.audit.helpers import collect_all_database_audits

from processing.constants import (
    SHARED_LOT_FIELDS,
    LOT_AUCTION_FIELD_COMPARISONS,
    STAGING_DATABASES,
)

# ----------------------------------------------------------------------
# AUDIT_LOT_DATA
# ----------------------------------------------------------------------

def audit_lot_data(conn, database_name):
    """Collect lot-focused audit results from one staging database."""

    results = {
        "database_name": database_name,
        "shared_lot_fields": [],
        "shared_lot_fields_disagreement_samples": {},
        "summaries_without_details": [],
    }

    # ------------------------------------------------------------------
    # 1. SHARED LOT FIELD CONSISTENCY
    # ------------------------------------------------------------------

    # Compare observations from the summary and detail
    # endpoints for lots present in both tables.
    #
    # Mismatches and asymmetric NULL values are reported
    # separately because they have different implications.
    shared_field_results = audit_shared_lot_fields(
        conn=conn,
        database_name=database_name,
        shared_fields=list(SHARED_LOT_FIELDS),
    )

    results["shared_lot_fields"] = shared_field_results

    # ------------------------------------------------------
    # 1A. SHARED FIELD DISAGREEMENT DIAGNOSTICS
    # ------------------------------------------------------
    # Retrieve examples only for fields with conflicting non-NULL values.
    # Fields with only asymmetric NULLs remain represented in the counts.
    mismatched_fields = [
        result["field_name"]
        for result in results["shared_lot_fields"]
        if int(result["mismatch_count"]) > 0
    ]

    # Only list up to 10 examples per field to avoid overwhelming output.
    for field_name in mismatched_fields:
        samples = sample_shared_field_disagreements(
            conn,
            str(field_name),
            limit=10,
        )

        # Save samples inside the nested dictionary for the current field.
        results["shared_lot_fields_disagreement_samples"][
            field_name
        ] = samples

    # ------------------------------------------------------------------
    # 2. LOT-TO-AUCTION FIELD COMPARISONS
    # ------------------------------------------------------------------

    results["lot_auction_fields"] = audit_lot_auction_fields(
        conn=conn,
        database_name=database_name,
        comparisons=LOT_AUCTION_FIELD_COMPARISONS,
    )

    # ------------------------------------------------------------------
    # 3. INVESTIGATE MISSING LOT DETAILS
    # ------------------------------------------------------------------

    # Retrieve the summaries that lack corresponding detail records
    # as a list of dictionaries for each summary.
    results["summaries_without_details"] = (
        find_summaries_without_details(conn)
    )

    return results

# ----------------------------------------------------------------------
# AUDIT_LOTS_ACROSS_DATABASES
# ----------------------------------------------------------------------

def audit_lots_across_databases(databases=None):
    """Collect lot-focused findings from all selected databases."""

    if databases is None:
        databases = STAGING_DATABASES

    monthly_results = collect_all_database_audits(
        databases=databases,
        audit_function=audit_lot_data,
    )

    return {
        "databases": monthly_results,
    }

# ----------------------------------------------------------------------
# PRINT_LOT_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_lot_audit_summary(results):
    """Print shared lot-field comparisons and missing-detail examples."""

    monthly_results = results["databases"]

    print(f"\n{'=' * 65}")
    print(
        f"LOT AUDIT ACROSS "
        f"{len(monthly_results)} DATABASES"
    )
    print("=" * 65)

    # ------------------------------------------------------------------
    # 1. SHARED LOT FIELD CONSISTENCY
    # ------------------------------------------------------------------

    print("\n1. SHARED LOT FIELD CONSISTENCY")

    shared_field_totals = defaultdict(Counter)

    count_fields = (
        "compared_lots",
        "match_count",
        "mismatch_count",
        "summary_only_count",
        "detail_only_count",
        "both_null_count",
    )

    issue_count_fields = (
        "mismatch_count",
        "summary_only_count",
        "detail_only_count",
    )

    for database_results in monthly_results.values():
        for field_result in database_results["shared_lot_fields"]:
            field_name = field_result["field_name"]

            for count_field in count_fields:
                shared_field_totals[field_name][count_field] += (
                    field_result[count_field]
                )

    print(f"  Fields compared: {len(shared_field_totals)}")

    issues_found = False

    for field_name, counts in sorted(shared_field_totals.items()):
        has_issues = any(
            counts[count_field] > 0
            for count_field in issue_count_fields
        )

        if not has_issues:
            continue

        issues_found = True

        print(
            f"\n  {field_name}: "
            f"{counts['mismatch_count']:,} mismatches, "
            f"{counts['summary_only_count']:,} summary-only, "
            f"{counts['detail_only_count']:,} detail-only"
        )

        # These samples show non-NULL value disagreements.
        examples_printed = 0

        for database_name, database_results in monthly_results.items():
            samples_by_field = database_results[
                "shared_lot_fields_disagreement_samples"
            ]

            for example in samples_by_field.get(field_name, []):
                print(f"    {database_name}: {example}")
                examples_printed += 1

                if examples_printed >= 5:
                    break

            if examples_printed >= 5:
                break

    if not issues_found:
        print("  No value mismatches or asymmetric NULLs found.")

    # ------------------------------------------------------------------
    # 2. SUMMARIES WITHOUT DETAILS
    # ------------------------------------------------------------------

    print("\n2. SUMMARIES WITHOUT DETAILS")

    missing_total = 0

    for database_name, database_results in monthly_results.items():
        missing_details = database_results[
            "summaries_without_details"
        ]

        missing_total += len(missing_details)

        if not missing_details:
            continue

        print(
            f"  {database_name}: "
            f"{len(missing_details):,} missing detail records"
        )

        for missing_detail in missing_details[:10]:
            print(f"    {missing_detail}")

        remaining_count = len(missing_details) - 10

        if remaining_count > 0:
            print(
                f"    {remaining_count:,} additional records "
                "retained in results."
            )

    print(f"  Total missing detail records: {missing_total:,}")

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():

    results = audit_lots_across_databases()
    print_lot_audit_summary(results)

    print(
        f"\nCompleted lot audits for "
        f"{len(results['databases'])} staging databases."
    )

if __name__ == "__main__":
    main()