from collections import defaultdict
from collections.abc import Mapping

from sqlalchemy.engine import Connection
from sqlalchemy import (
    func,
    select,
    text
)

from database.staging_tables import (
    staging_auctions,
    staging_lot_summaries,
    staging_lot_details,
    staging_lot_bid_histories,
    staging_bid_events,
)

from processing.audit.helpers import (
    count_unmatched,
    quote_identifier,
)

# ---------------------------------------------------------
# AUDIT_REFERENTIAL_INTEGRITY
# ---------------------------------------------------------

def audit_referential_integrity(
    conn: Connection,
    database_name: str,
) -> dict[str, str | int]:
    """
    Audit relationships and record coverage across staging tables.

    All checks are read-only and scoped to one staging database.
    A missing match means missing *within this database*, not necessarily
    missing across every monthly file. Coverage gaps are not automatically
    crawler errors.
    """

    auctions = staging_auctions
    summaries = staging_lot_summaries
    details = staging_lot_details
    histories = staging_lot_bid_histories
    bids = staging_bid_events

    # Referential integrity: every summary/detail auction_id should have
    # a corresponding auction record in this same monthly database.
    orphaned_summaries = count_unmatched(
        conn, summaries, auctions, "auction_id", "auction_id"
    )

    orphaned_details = count_unmatched(
        conn, details, auctions, "auction_id", "auction_id"
    )

    # Endpoint coverage: these two counts measure missing counterparts
    # in opposite directions. They are not necessarily data corruption.
    summaries_without_details = count_unmatched(
        conn, summaries, details, "lot_id", "lot_id"
    )

    details_without_summaries = count_unmatched(
        conn, details, summaries, "lot_id", "lot_id"
    )

    # There is no master lots table in staging. UNION combines lot IDs
    # from summaries and details and removes duplicates, so a history is
    # orphaned only if neither endpoint contains its lot.
    known_lots = (
        select(summaries.c.lot_id)
        .union(select(details.c.lot_id))
        .subquery()
    )

    histories_without_lots = count_unmatched(
        conn, histories, known_lots, "lot_id", "lot_id"
    )

    # Each bid event should be associated with a successfully collected
    # history response for its lot. Histories with zero bids are valid.
    bids_without_histories = count_unmatched(
        conn, bids, histories, "lot_id", "lot_id"
    )

    # A lot_id present in both endpoints should belong to the same
    # auction_id. An INNER JOIN limits the comparison to shared lots;
    # missing counterparts were counted separately above.
    auction_disagreements = (
        select(func.count())
        .select_from(
            summaries.join(
                details,
                summaries.c.lot_id == details.c.lot_id,
            )
        )
        .where(
            summaries.c.auction_id != details.c.auction_id
        )
    )

    mismatched_lot_auction_ids = conn.execute(
        auction_disagreements
    ).scalar_one()

    return {
        "database_name": database_name,
        "orphaned_summaries": orphaned_summaries,
        "orphaned_details": orphaned_details,
        "summaries_without_details": summaries_without_details,
        "details_without_summaries": details_without_summaries,
        "histories_without_lots": histories_without_lots,
        "bids_without_histories": bids_without_histories,
        "mismatched_lot_auction_ids": mismatched_lot_auction_ids,
    }
    
# ---------------------------------------------------------
# CLASSIFY_COLUMN
# ---------------------------------------------------------

def classify_column(
    row_count: int,
    non_null_count: int,
    distinct_non_null_count: int,
    null_count: int,
) -> str:
    """Classify column variability without treating NULL as a value.
    
    A column can have a single observed non-null value but still have
    missing data. This is different from a strictly constant column.
    """

    # Check for empty table first, in which case it
    # isn't a constant or variable.
    if row_count == 0:
        return "empty_table"

    # All rows exist, but every value in the column is NULL.
    elif non_null_count == 0:
        return "all_null"

    # Only 1 distinct non-null value observed.
    elif distinct_non_null_count == 1:
        # Check if there's complete coverage of the one non-null value.
        if non_null_count == row_count:
            return "strict_constant"
        # If not, the column is constant only when the value is present.
        return "constant_when_present"

    else:
        # More than one distinct non-null value observed.
        return "variable_with_nulls" if null_count > 0 else "variable"

# ---------------------------------------------------------
# AUDIT_COLUMN_PROFILES
# ---------------------------------------------------------

def audit_column_profiles(
        conn: Connection,
        database_name: str,
        table_name: str,
        columns: list,
        row_count: int,
)-> list[dict]:
    """Profile NULL coverage and distinct-value counts for every column.

    The audit is descriptive: it does not assume columns are constant.
    It returns one dictionary per column for later reporting.
    """
    
    audit_results = []

    quoted_table_name = quote_identifier(table_name)

    for column in columns:

        # Accept either names from SQLAlchemy inspect().get_columns()
        # after extraction, or PRAGMA table_info() tuples (name at index 1).
        if isinstance(column, str):
            column_name = column
        elif isinstance(column, Mapping):
            column_name = column["name"]
        else:
            column_name = column[1]
        quoted_column_name = quote_identifier(column_name)

        # COUNT(column) ignores NULL; COUNT(DISTINCT column) counts
        # distinct non-NULL values. Row count is supplied by the runner.
        result = conn.execute(
            text(
                f"""
                SELECT
                    COUNT({quoted_column_name}),
                    COUNT(DISTINCT {quoted_column_name})
                FROM {quoted_table_name}
                """
            )
        ).one()

        non_null_count = result[0]
        distinct_non_null_count = result[1]

        # Derive missingness without fetching the underlying data rows.
        null_count = row_count - non_null_count

        classification = classify_column(
            row_count=row_count,
            non_null_count=non_null_count,
            distinct_non_null_count=distinct_non_null_count,
            null_count=null_count,
        )

        # One representative value is enough to compare monthly constants.
        # Never fetch every distinct value from high-cardinality columns.
        constant_value = None
        if distinct_non_null_count == 1:
            constant_value = conn.execute(text(
                f"SELECT {quoted_column_name} FROM {quoted_table_name} "
                f"WHERE {quoted_column_name} IS NOT NULL LIMIT 1"
            )).scalar_one()

        audit_results.append(
            {
                "database_name": database_name,
                "table_name": table_name,
                "column_name": column_name,
                "row_count": row_count,
                "non_null_count": non_null_count,
                "null_count": null_count,
                "distinct_non_null_count": distinct_non_null_count,
                "classification": classification,
                "constant_value": constant_value,
            }
        )

    return audit_results

# ---------------------------------------------------------
# COMBINE_COLUMN_PROFILES
# ---------------------------------------------------------

def combine_column_profiles(all_results):
    """Classify each physical column across every input, not month by month.

    Distinct counts cannot be added: the same value can occur in many files.
    Monthly counts plus each monthly constant's value are sufficient to prove
    whether a column is globally constant. For variable columns we report
    bounds for distinct counts rather than inventing an exact global count.
    """
    grouped = defaultdict(dict)

    for database_name, results in all_results.items():

        for profile in results["column_profiles"]:
            key = (profile["table_name"], profile["column_name"])
            grouped[key][database_name] = profile

    combined = []

    for (table_name, column_name), monthly in sorted(grouped.items()):
        profiles = list(monthly.values())
        rows = sum(p["row_count"] for p in profiles)
        non_null = sum(p["non_null_count"] for p in profiles)
        present = [p for p in profiles if p["non_null_count"] > 0]
        constants = {p["constant_value"] for p in present
                     if p["distinct_non_null_count"] == 1}
        
        # If any month is variable, the union is necessarily variable too.
        is_constant = (bool(present)
                       and all(p["distinct_non_null_count"] == 1 for p in present)
                       and len(constants) == 1)
        
        classification = classify_column(
            row_count=rows, non_null_count=non_null,
            distinct_non_null_count=0 if not present else (1 if is_constant else 2),
            null_count=rows - non_null,
        )

        lower = max([p["distinct_non_null_count"] for p in profiles] + [len(constants)])
        upper = sum(p["distinct_non_null_count"] for p in profiles)

        if is_constant:
            lower = upper = 1

        missing = sorted(set(all_results) - set(monthly))

        combined.append({
            "table_name": table_name, "column_name": column_name,
            "row_count": rows, "non_null_count": non_null,
            "null_count": rows - non_null,
            "classification": classification,
            "constant_value": next(iter(constants)) if is_constant else None,
            "distinct_count_lower_bound": lower,
            "distinct_count_upper_bound": upper,
            "missing_from_databases": missing,  
            "monthly_profiles": monthly,
        })

    return combined
