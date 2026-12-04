from collections import Counter, defaultdict
from processing.audit.lot_audits import(
    audit_shared_lot_fields,
    audit_lot_auction_comparison,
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
        "lot_auction_fields": [],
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

    results["lot_auction_fields"] = audit_lot_auction_comparison(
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
# COMBINE_LOT_AUCTION_RESULTS
# ----------------------------------------------------------------------

def combine_lot_auction_results(monthly_results):
    """Aggregate comparisons while keeping lot tables separate."""

    grouped_results = {}

    count_fields = (
        "compared_lots",
        "both_present_count",
        "lot_only_count",
        "auction_only_count",
        "both_null_count",
        "valid_pair_count",
        "invalid_pair_count",
        "match_count",
        "mismatch_count",
        "lot_earlier_count",
        "lot_later_count",
    )

    for database_name, database_results in monthly_results.items():
        for result in database_results["lot_auction_fields"]:
            # Include the full field pair so distinct comparisons
            # cannot accidentally be merged.
            group_key = (
                result["comparison_name"],
                result["comparison_type"],
                result["lot_table"],
                result["lot_field"],
                result["auction_table"],
                result["auction_field"],
            )

            if group_key not in grouped_results:
                grouped_results[group_key] = {
                    "comparison_name": result["comparison_name"],
                    "comparison_type": result["comparison_type"],
                    "lot_table": result["lot_table"],
                    "lot_field": result["lot_field"],
                    "auction_table": result["auction_table"],
                    "auction_field": result["auction_field"],
                    "database_count": 0,
                    "samples": [],
                    "mapping_pair_counts": Counter(),
                }

            combined = grouped_results[group_key]
            combined["database_count"] += 1

            for field in count_fields:
                if field in result:
                    combined[field] = (
                        combined.get(field, 0) + result[field]
                    )

            total = result.get("difference_seconds_total")

            if total is not None:
                combined["difference_seconds_total"] = (
                    combined.get("difference_seconds_total", 0)
                    + total
                )

            for field, operation in (
                ("difference_seconds_min", min),
                ("difference_seconds_max", max),
            ):
                value = result.get(field)

                if value is not None:
                    if field in combined:
                        combined[field] = operation(
                            combined[field], value
                        )
                    else:
                        combined[field] = value

            # Retain source database context for each sample.
            for sample in result.get("samples", []):
                combined["samples"].append(
                    {**sample, "database_name": database_name}
                )

            for pair in result.get("mapping_pairs", []):
                pair_key = (
                    pair["lot_label"],
                    pair["auction_type_id"],
                )
                combined["mapping_pair_counts"][pair_key] += (
                    pair["lot_count"]
                )

    for combined in grouped_results.values():
        if combined["comparison_type"] == "timestamp":
            valid_count = combined.get("valid_pair_count", 0)
            total = combined.get("difference_seconds_total")

            combined["mean_difference_seconds"] = (
                total / valid_count
                if valid_count and total is not None
                else None
            )

        pair_counts = combined.pop("mapping_pair_counts")

        if combined["comparison_type"] == "category_mapping":
            combined["mapping_pairs"] = [
                {
                    "lot_label": label,
                    "auction_type_id": type_id,
                    "lot_count": count,
                }
                for (label, type_id), count in pair_counts.items()
            ]

            label_to_ids = defaultdict(set)
            id_to_labels = defaultdict(set)

            for label, type_id in pair_counts:
                label_to_ids[label].add(type_id)
                id_to_labels[type_id].add(label)

            combined["labels_with_multiple_ids"] = {
                label: sorted(type_ids, key=str)
                for label, type_ids in label_to_ids.items()
                if len(type_ids) > 1
            }

            combined["ids_with_multiple_labels"] = {
                type_id: sorted(labels, key=str)
                for type_id, labels in id_to_labels.items()
                if len(labels) > 1
            }

    return list(grouped_results.values())

# ----------------------------------------------------------------------
# PRINT_LOT_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_lot_audit_summary(results):
    """Print shared-field, lot-to-auction, and missing-detail findings."""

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
    # 2. LOT-TO-AUCTION FIELD COMPARISONS
    # ------------------------------------------------------------------

    print("\n2. LOT-TO-AUCTION FIELD COMPARISONS")

    combined_results = combine_lot_auction_results(monthly_results)

    metric_fields = (
        "compared_lots",
        "both_present_count",
        "lot_only_count",
        "auction_only_count",
        "both_null_count",
        "valid_pair_count",
        "invalid_pair_count",
        "match_count",
        "mismatch_count",
        "lot_earlier_count",
        "lot_later_count",
        "mean_difference_seconds",
        "difference_seconds_min",
        "difference_seconds_max",
    )

    for result in combined_results:
        print(
            f"\n  {result['comparison_name']} "
            f"({result['comparison_type']})"
        )
        print(
            f"    {result['lot_table']}.{result['lot_field']} -> "
            f"{result['auction_table']}.{result['auction_field']}"
        )
        print(f"    Databases combined: {result['database_count']}")

        # Print aggregate findings before examples.
        for field in metric_fields:
            if field not in result:
                continue

            value = result[field]

            if value is None:
                print(f"    {field}: unavailable")
            elif isinstance(value, float):
                print(f"    {field}: {value:,.2f}")
            else:
                print(f"    {field}: {value:,}")

        if result["comparison_type"] == "category_mapping":
            print("    Observed mappings:")

            for pair in result["mapping_pairs"]:
                print(
                    f"      {pair['lot_label']!r} -> "
                    f"{pair['auction_type_id']}: "
                    f"{pair['lot_count']:,} lot observations"
                )

            print(
                "    labels_with_multiple_ids: "
                f"{result['labels_with_multiple_ids']}"
            )
            print(
                "    ids_with_multiple_labels: "
                f"{result['ids_with_multiple_labels']}"
            )

        samples = result["samples"]

        if samples:
            print("    Examples:")

            for sample in samples[:5]:
                print(f"      {sample}")

            remaining = len(samples) - 5

            if remaining > 0:
                print(
                    f"      {remaining:,} additional examples "
                    "retained in monthly results."
                )

    if not combined_results:
        print("  No lot-to-auction comparison results returned.")

    # ------------------------------------------------------------------
    # 3. SUMMARIES WITHOUT DETAILS
    # ------------------------------------------------------------------

    print("\n3. SUMMARIES WITHOUT DETAILS")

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