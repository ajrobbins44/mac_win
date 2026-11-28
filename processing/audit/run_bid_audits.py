from collections import Counter

from processing.audit.bid_audits import audit_bid_record_counts
from processing.audit.helpers import collect_all_database_audits

from processing.constants import STAGING_DATABASES

# ----------------------------------------------------------------------
# AUDIT_BID_DATA
# ----------------------------------------------------------------------

def audit_bid_data(conn, database_name):
    """Collect bid-focused audit results from one staging database."""

    results = {
        "database_name": database_name,
        "bid_record_counts": {},
    }

    # ------------------------------------------------------
    # 1. BID HISTORY CONSISTENCY
    # ------------------------------------------------------

    # Compare each successful bid-history response's
    # observed_bid_record_count against the actual number
    # of bid events stored for that lot.
    results["bid_record_counts"] = audit_bid_record_counts(
        conn=conn,
    )

    return results

# ----------------------------------------------------------------------
# AUDIT_BIDS_ACROSS_DATABASES
# ----------------------------------------------------------------------

def audit_bids_across_databases(databases=None):
    """Collect bid-focused findings from all selected databases."""

    if databases is None:
        databases = STAGING_DATABASES

    monthly_results = collect_all_database_audits(
        databases=databases,
        audit_function=audit_bid_data,
    )

    return {
        "databases": monthly_results,
    }

# ----------------------------------------------------------------------
# PRINT_BID_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_bid_audit_summary(results):
    """Print history-to-event count consistency across databases."""

    monthly_results = results["databases"]

    print(f"\n{'=' * 65}")
    print(
        f"BID AUDIT ACROSS "
        f"{len(monthly_results)} DATABASES"
    )
    print("=" * 65)

    print("\n1. BID RECORD CONSISTENCY")

    bid_count_totals = Counter()

    for database_name, database_results in monthly_results.items():
        bid_results = database_results["bid_record_counts"]

        # Add values belonging to the same count key.
        bid_count_totals.update(bid_results)

        mismatch_count = bid_results["bid_count_mismatches"]

        if mismatch_count:
            print(
                f"  {database_name}: "
                f"{mismatch_count:,} bid-count mismatches"
            )

    print(
        f"  Histories checked: "
        f"{bid_count_totals['histories_checked']:,}"
    )

    print(
        f"  Bid-count mismatches: "
        f"{bid_count_totals['bid_count_mismatches']:,}"
    )

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():

    results = audit_bids_across_databases()
    print_bid_audit_summary(results)

    print(
        f"\nCompleted bid audits for "
        f"{len(results['databases'])} staging databases."
    )

if __name__ == "__main__":
    main()