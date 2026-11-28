from sqlalchemy import select

from database.staging_tables import (
    staging_auctions,
)
from processing.audit.auction_audits import audit_auction_id_overlap
from processing.audit.helpers import collect_all_database_audits

from processing.constants import STAGING_DATABASES

# ----------------------------------------------------------------------
# AUDIT_AUCTION_DATA
# ----------------------------------------------------------------------

def audit_auction_data(conn, database_name):
    """Collect lot-focused audit results from one staging database."""

    results = {
        "database_name": database_name,
        "auction_identifiers": [],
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

    return results

# ----------------------------------------------------------------------
# AUDIT_AUCTION_ACROSS_DATABASES
# ----------------------------------------------------------------------

def audit_auctions_across_databases(databases=None):
    """Collect auction identifiers and find cross-database overlaps."""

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