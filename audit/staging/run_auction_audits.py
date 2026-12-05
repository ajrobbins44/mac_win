from sqlalchemy import select
from collections import Counter, defaultdict

from database.staging_tables import (
    staging_auctions,
)
from audit.staging.auction_audits import (
    audit_abandonment_mapping, 
    audit_abandonment_pickup_dates,
    audit_auction_id_overlap,
)
from audit.staging.helpers import collect_all_database_audits

from processing.constants import STAGING_DATABASES

# ----------------------------------------------------------------------
# AUDIT_AUCTION_DATA
# ----------------------------------------------------------------------

def audit_auction_data(conn, database_name):
    """Collect auction-focused audit results from one staging database."""

    results = {
        "database_name": database_name,
        "auction_identifiers": [],
        "abandonment_mapping": {},
        "abandonment_pickup_dates": {},
    }

    # ------------------------------------------------------------------
    # 1. AUCTION IDENTIFIERS FOR CROSS-DATABASE COMPARISON
    # ------------------------------------------------------------------

    # Collect identifiers here while the database connection is open.
    # Overlap checking happens after all databases have been read.
    stmt = select(
        staging_auctions.c.auction_id,
        staging_auctions.c.auction_number,
    )

    auction_identifiers = []

    for row in conn.execute(stmt).mappings():
        auction_identifiers.append(dict(row))

    results["auction_identifiers"] = auction_identifiers

    # ------------------------------------------------------------------
    # 2. ABANDONMENT DATES AND TIMES
    # ------------------------------------------------------------------
    results["abandonment_mapping"] = audit_abandonment_mapping(
            conn=conn,
            database_name=database_name,
            auction_table=staging_auctions,
        )

    # ------------------------------------------------------------------
    # 3. ABANDONMENT VS PICKUP MONTH/DAY
    # ------------------------------------------------------------------

    results["abandonment_pickup_dates"] = (
        audit_abandonment_pickup_dates(
            conn=conn,
            database_name=database_name,
            auction_table=staging_auctions,
        )
    )
    return results

# ----------------------------------------------------------------------
# AUDIT_AUCTION_ACROSS_DATABASES
# ----------------------------------------------------------------------

def audit_auctions_across_databases(databases=None):
    """Collect auction audit results and find cross-database overlaps."""

    if databases is None:
        databases = STAGING_DATABASES

    monthly_results = collect_all_database_audits(
        databases=databases,
        audit_function=audit_auction_data,
    )

    # ------------------------------------------------------------------
    # FIND AUCTION IDS PRESENT IN MULTIPLE DATABASES
    # ------------------------------------------------------------------

    auctions_by_database = {}

    for database_name, database_results in monthly_results.items():
        auctions_by_database[database_name] = (
            database_results["auction_identifiers"]
        )

    auction_overlaps = audit_auction_id_overlap(
        auctions_by_database
    )

    # Store cross-database findings once in auction_overlaps, 
    # alongside the monthly evidence.
    return {
        "databases": monthly_results,
        "auction_id_overlap": auction_overlaps,
    }

# ----------------------------------------------------------------------
# PRINT_ABANDONMENT_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_abandonment_audit_summary(
    monthly_results,
    *,
    sample_limit=5,
):
    """Print combined abandonment counts, time patterns, and examples."""

    totals = Counter()
    source_times = Counter()
    samples_by_pattern = defaultdict(list)
    invalid_samples = []

    for database_name, database_results in monthly_results.items():
        audit = database_results["abandonment_mapping"]

        totals.update(audit["counts"])
        source_times.update(audit["source_time_counts"])

        for pattern, samples in audit["samples_by_pattern"].items():
            for sample in samples:
                samples_by_pattern[pattern].append({
                    **sample,
                    "database_name": database_name,
                })

        for sample in audit["invalid_samples"]:
            invalid_samples.append({
                **sample,
                "database_name": database_name,
            })

    print("\n2. ABANDONMENT DATES AND TIMES")
    print(f"  Auction observations: {totals['auctions_examined']:,}")
    print(f"  Valid: {totals['valid_abandonment']:,}")
    print(f"  Missing: {totals['missing_abandonment']:,}")
    print(f"  Invalid: {totals['invalid_abandonment']:,}")

    print("\n  Source UTC clock times:")

    if source_times:
        for clock_time, count in sorted(source_times.items()):
            print(f"    {clock_time}: {count:,}")
    else:
        print("    No valid abandonment timestamps.")

    if samples_by_pattern:
        print("\n  Examples:")

        for pattern, samples in sorted(samples_by_pattern.items()):
            print(f"\n    {pattern}")

            for sample in samples[:sample_limit]:
                print(
                    f"\n      {sample['database_name']} — "
                    f"auction {sample['auction_id']} "
                    f"({sample['auction_number']})"
                )
                print(
                    "        Source abandonment: "
                    f"{sample['abandon_date_source']}"
                )
                print(
                    "        Henderson abandonment: "
                    f"{sample['abandonment_at_local']}"
                )
                print(
                    "        Auction close: "
                    f"{sample['auction_close_at_local']}"
                )
                print(
                    "        Pickup text: "
                    f"{sample['pickup_date_source']}"
                )

                if "auction_close_error" in sample:
                    print(
                        "        Closing timestamp error: "
                        f"{sample['auction_close_error']}"
                    )

    if invalid_samples:
        print("\n  Invalid abandonment examples:")

        for sample in invalid_samples[:sample_limit]:
            print(f"    {sample}")

# ----------------------------------------------------------------------
# PRINT_ABANDONMENT_VS_PICKUP_SUMMARY
# ----------------------------------------------------------------------

def print_abandonment_vs_pickup_summary(
    results,
    *,
    sample_limit=5,
):
    print("\nABANDONMENT VS PICKUP MONTH/DAY")

    totals = Counter()
    examples = []

    for database_name, database_results in results["databases"].items():
        audit = database_results["abandonment_pickup_dates"]
        totals.update(audit["counts"])

        for sample in audit["samples"]:
            examples.append({
                **sample,
                "database_name": database_name,
            })

    for field in (
        "examined",
        "source_only_matches",
        "local_only_matches",
        "both_match",
        "neither_matches",
        "missing_input",
        "unrecognized_pickup_format",
        "invalid_abandonment",
    ):
        print(f"  {field}: {totals[field]:,}")

    if examples:
        print("\n  Exceptions to preserving the source date:")

        for example in examples[:sample_limit]:
            print(f"    {example}")
# ----------------------------------------------------------------------
# PRINT_AUCTION_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_auction_audit_summary(results):
    """Print auction IDs observed in multiple staging databases."""

    monthly_results = results["databases"]

    print(f"\n{'=' * 65}")
    print(
        f"AUCTION AUDIT ACROSS "
        f"{len(monthly_results)} DATABASES"
    )
    print("=" * 65)

    # ------------------------------------------------------------------
    # 1. CROSS-DATABASE AUCTION ID OVERLAP
    # ------------------------------------------------------------------

    print("\n1. CROSS-DATABASE AUCTION ID OVERLAP")

    overlaps = results["auction_id_overlap"]

    print(
        f"  Auction IDs present in multiple files: "
        f"{len(overlaps):,}"
    )

    for auction_id, sources in sorted(overlaps.items()):
        source_labels = []

        for database_name, auction_number in sorted(
            sources.items()
        ):
            source_labels.append(
                f"{database_name} ({auction_number})"
            )

        source_description = ", ".join(source_labels)

        print(f"  {auction_id}: {source_description}")

    # ------------------------------------------------------------------
    # 2. ABANDONMENT DATES AND TIMES
    # ------------------------------------------------------------------

    print_abandonment_audit_summary(results["databases"])

    # ------------------------------------------------------------------
    # 3. ABANDONMENT VS PICKUP MONTH/DAY
    # ------------------------------------------------------------------

    print_abandonment_vs_pickup_summary(results)
    
# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():

    results = audit_auctions_across_databases()
    print_auction_audit_summary(results)

    print(
        f"\nCompleted auction audits for "
        f"{len(results['databases'])} staging databases."
    )


if __name__ == "__main__":
    main()