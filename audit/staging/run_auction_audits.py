from sqlalchemy import select
from collections import Counter, defaultdict
from pathlib import Path

from database.staging_tables import (
    staging_auctions,
)
from audit.staging.auction_audits import (
    audit_lot_number_uniqueness,
    audit_pickup_abandonment_dates,
    audit_abandonment_pickup_dates,
    audit_auction_id_overlap,
    audit_product_fields,
    audit_upcs_with_multiple_product_ids,
    collect_lot_number_observations,
    collect_product_field_observations,
)
from audit.staging.helpers import collect_all_database_audits

from processing.constants import EXCLUDED_AUCTION_DATES, STAGING_DATABASES
from processing.import_scope import find_excluded_auction_ids

# ----------------------------------------------------------------------
# AUDIT_AUCTION_DATA
# ----------------------------------------------------------------------

def audit_auction_data(
        conn, 
        database_name,
        excluded_auction_ids=(), # Optional: Not all audits will use this
):
    """Collect auction-focused audit results from one staging database."""

    results = {
        "database_name": database_name,
        "auction_identifiers": [],
        "pickup_abandonment_dates": {},
        "abandonment_pickup_dates": {},
        "lot_number_observations": {},
        "product_field_observations": {},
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

    # ------------------------------------------------------------------
    # 5. PRODUCT FIELD COVERAGE AND ASSOCIATIONS
    # ------------------------------------------------------------------

    results["product_field_observations"] = (
        collect_product_field_observations(
            conn=conn,
            database_name=database_name,
            excluded_auction_ids=excluded_auction_ids,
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

    # Calculate this database's exclusions and pass them to the auction audit.
    # Individual collectors decide where to apply those exclusions.
    def audit_auction_database_with_exclusions(conn, database_name):

        # Convert the database name to the filename for 
        # EXCLUDED_AUCTION_DATES lookup.
        source_filename = Path(databases[database_name]).name

        # Pass the exclusions to collection functions that need filtered observations.
        excluded_auction_ids = find_excluded_auction_ids(
            conn,
            excluded_date=EXCLUDED_AUCTION_DATES.get(source_filename),
        )

        return audit_auction_data(
            conn=conn,
            database_name=database_name,
            excluded_auction_ids=excluded_auction_ids,
        )

    monthly_results = collect_all_database_audits(
        databases=databases,
        audit_function=audit_auction_database_with_exclusions,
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

    # ------------------------------------------------------------------
    # 3. PRODUCT FIELD COVERAGE AND ASSOCIATIONS
    # ------------------------------------------------------------------

    product_fields = audit_product_fields(
        monthly_results
    )

    # ------------------------------------------------------------------
    # 4. UPC TO PRODUCT ID COMPARISON
    # ------------------------------------------------------------------

    upc_product_id_comparison = audit_upcs_with_multiple_product_ids(
        monthly_results
    )

    # Store cross-database findings once in auction_overlaps, 
    # alongside the monthly evidence.
    return {
        "databases": monthly_results,
        "auction_id_overlap": auction_overlaps,
        "lot_number_uniqueness": lot_number_uniqueness,
        "product_fields": product_fields,
        "upc_product_id_comparison": upc_product_id_comparison,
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
# PRINT_PRODUCT_FIELD_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_product_field_audit_summary(results):
    """Print combined coverage and repetition before association examples."""

    print("\n5. PRODUCT FIELD COVERAGE AND ASSOCIATIONS")
    print("  Endpoints are profiled separately across all selected databases.")
    print("  Reuse counts distinct lots; coverage counts source observations.")

    for source_name, profiles in results["product_fields"].items():
        print(f"\n  {source_name.upper()}")

        for profile in profiles:
            print(f"\n    {' + '.join(profile['fields'])}")

            for field in (
                "observations", "missing_observations", "populated_observations",
                "distinct_values", "values_on_multiple_lots",
                "values_on_multiple_lots_and_auctions",
            ):
                print(f"      {field}: {profile[field]:,}")

            for association in profile["associations"]:
                print(
                    f"      Values linked to multiple {association['related_field']} "
                    f"values: {association['values_with_multiple_associations']:,}"
                )
        """
        # Keep the overall counts together before printing examples.
        print(f"\n  {source_name.upper()} EXAMPLES")

        for profile in profiles:
            print(f"\n    {' + '.join(profile['fields'])}")

            for example in profile["repeated_value_examples"]:
                print(f"      Repeated value: {example}")

            for association in profile["associations"]:
                # One printed example per relationship; more retained in results.
                for example in association["examples"][:1]:
                    print(
                        f"      Multiple {association['related_field']} values: "
                        f"{example}"
                    )
        """

# ----------------------------------------------------------------------
# PRINT_UPC_PRODUCT_ID_COMPARISON
# ----------------------------------------------------------------------

def print_upc_product_id_comparison(results):

    print("\nUPCS ASSOCIATED WITH MULTIPLE PRODUCT IDS")

    audit = results["upc_product_id_comparison"]

    print(
        "  UPCs with multiple product IDs: "
        f"{audit['upcs_with_multiple_product_ids']:,}"
    )

    for example in audit["examples"]:
        print(f"\n  UPC: {example['product_upc']}")

        for product in example["products"]:
            print(
                f"    Product ID {product['product_id']}: "
                f"{product['distinct_lot_count']:,} lots, "
                f"{product['distinct_auction_count']:,} auctions"
            )

            for name in product["product_names"]:
                print(f"      {name}")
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

    # ------------------------------------------------------------------
    # 5. PRODUCT FIELD COVERAGE AND ASSOCIATIONS
    # ------------------------------------------------------------------

    print_product_field_audit_summary(results)

    # ------------------------------------------------------------------
    # 6. UPC TO PRODUCT ID COMPARISON
    # ------------------------------------------------------------------

    print_upc_product_id_comparison(results)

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