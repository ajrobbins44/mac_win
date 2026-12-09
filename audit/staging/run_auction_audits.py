from sqlalchemy import select
from collections import Counter, defaultdict

from database.staging_tables import (
    staging_auctions,
)
from audit.staging.auction_audits import (
    audit_lot_number_uniqueness,
    audit_pickup_abandonment_dates,
    audit_abandonment_pickup_dates,
    audit_auction_id_overlap,
    collect_lot_number_observations,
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
        "pickup_abandonment_dates": {},
        "abandonment_pickup_dates": {},
        "lot_number_observations": {},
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
    # 2. LOT NUMBERS FOR CROSS-DATABASE COMPARISON
    # ------------------------------------------------------------------

    results["lot_number_observations"] = (
        collect_lot_number_observations(
            conn=conn,
            database_name=database_name,
        )
    )

    # ------------------------------------------------------------------
    # 3. ABANDONMENT DATES AND TIMES
    # ------------------------------------------------------------------
    results["pickup_abandonment_dates"] = (
        audit_pickup_abandonment_dates(
            conn=conn,
            database_name=database_name,
            auction_table=staging_auctions,
        )
    )

    # ------------------------------------------------------------------
    # 4. ABANDONMENT VS PICKUP MONTH/DAY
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

    # ------------------------------------------------------------------
    # 2. LOT NUMBER UNIQUENESS
    # ------------------------------------------------------------------

    lot_number_uniqueness = audit_lot_number_uniqueness(
        monthly_results
    )

    # Store cross-database findings once in auction_overlaps, 
    # alongside the monthly evidence.
    return {
        "databases": monthly_results,
        "auction_id_overlap": auction_overlaps,
        "lot_number_uniqueness": lot_number_uniqueness,
    }

# ----------------------------------------------------------------------
# PRINT_PICKUP_ABANDONMENT_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_pickup_abandonment_audit_summary(
    results,
    *,
    sample_limit=5,
):
    print("\n3. PICKUP AND ABANDONMENT CALENDAR DATES")

    totals = Counter()
    distributions = {
        "pickup_minus_close_days": Counter(),
        "source_abandon_minus_pickup_days": Counter(),
        "local_abandon_minus_pickup_days": Counter(),
    }
    examples = {}
    invalid_examples = []

    for database_name, database_results in results["databases"].items():
        audit = database_results["pickup_abandonment_dates"]
        totals.update(audit["counts"])

        for field, combined in distributions.items():
            combined.update(audit[field])

        for pattern, samples in audit["samples_by_pattern"].items():
            if samples and pattern not in examples:
                examples[pattern] = {
                    **samples[0],
                    "database_name": database_name,
                }

        for sample in audit["invalid_samples"]:
            invalid_examples.append({
                **sample,
                "database_name": database_name,
            })

    for field, count in sorted(totals.items()):
        print(f"  {field}: {count:,}")

    for field, distribution in distributions.items():
        print(f"\n  {field}:")

        for days, count in sorted(distribution.items()):
            print(f"    {days:+d} days: {count:,}")

    for pattern, example in sorted(examples.items()):
        print(f"\n  {pattern}")
        print(f"    {example}")

    if invalid_examples:
        print("\n  Invalid input examples:")

        for example in invalid_examples[:5]:
            print(f"    {example}")

# ----------------------------------------------------------------------
# PRINT_ABANDONMENT_VS_PICKUP_SUMMARY
# ----------------------------------------------------------------------

def print_abandonment_vs_pickup_summary(
    results,
    *,
    sample_limit=5,
):
    print("\n4. ABANDONMENT VS PICKUP MONTH/DAY")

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
    # 2. LOT NUMBER UNIQUENESS
    # ------------------------------------------------------------------

    print("\n2. LOT NUMBER UNIQUENESS")

    audit = results["lot_number_uniqueness"]

    print(
        f"  Distinct lot numbers: "
        f"{audit['distinct_lot_numbers']:,}"
    )
    print(
        f"  Numbers used by multiple lots: "
        f"{audit['reused_lot_number_count']:,}"
    )

    for sample in audit["reused_number_samples"]:
        print(
            f"\n  {sample['lot_number']!r}: "
            f"{sample['distinct_lot_count']:,} distinct lots"
        )

        for example in sample["examples"]:
            print(f"    {example}")

    # ------------------------------------------------------------------
    # 3. PICKUP ABANDONMENT DATES
    # ------------------------------------------------------------------

    print_pickup_abandonment_audit_summary(results)

    # ------------------------------------------------------------------
    # 4. ABANDONMENT VS PICKUP MONTH/DAY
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