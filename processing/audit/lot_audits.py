from collections import Counter
from sqlalchemy.engine import Connection
from sqlalchemy import (
    Integer,
    func,
    select,
    case
)
from database.staging_tables import (
    staging_auctions,
    staging_lot_summaries,
    staging_lot_details,
)

from processing.helpers.temporal import parse_utc_timestamp


# ---------------------------------------------------------
# FIND_SUMMARIES_WITHOUT_DETAILS
# ---------------------------------------------------------

def find_summaries_without_details(conn):
    """Return summary records without corresponding detail records.

    This function performs a LEFT OUTER JOIN between the summary and detail
    tables and filters for rows where the detail table has no matching record. 
    So far the audit results only show summary records that lack corresponding 
    detail records in the month_01 staging database.
    """

    summaries = staging_lot_summaries
    details = staging_lot_details

    statement = (
        select(
            summaries.c.lot_id,
            summaries.c.auction_id,
            summaries.c.lot_number,
            summaries.c.collection_run_id,
        )
        .select_from(
            summaries.outerjoin(
                details,
                summaries.c.lot_id == details.c.lot_id,
            )
        )
        .where(details.c.lot_id.is_(None))
        .order_by(summaries.c.auction_id, summaries.c.lot_id)
    )

    return [
        dict(row)
        for row in conn.execute(statement).mappings()
    ]

# ---------------------------------------------------------
# AUDIT_SHARED_LOT_FIELDS
# ---------------------------------------------------------

def audit_shared_lot_fields(
    conn: Connection,
    database_name: str,
    shared_fields: list[str],
) -> list[dict[str, str | int]]:
    """
    Compare shared fields between lot summaries and lot details.

    Only lots present in both tables are compared.
    NULL differences are reported separately from value mismatches.
    """

    # Create aliases to prevent mismatches when column 
    # names are the same in both tables.
    summaries = staging_lot_summaries.alias("s")
    details = staging_lot_details.alias("d")

    # Validate all shared fields across both tables before querying.
    for field in shared_fields:
        if (
            field not in summaries.c
            or field not in details.c
        ):
            # Not shared if just one field is nonempty.
            raise ValueError(
                f"Shared field '{field}' is not present in both "
                "staging_lot_summaries and staging_lot_details."
            )

    results: list[dict[str, str | int]] = []

    # Now query each shared field to compare values between lot 
    # summaries and lot details. It will identify whether values 
    # match, mismatch, or if one table has a value while the other is NULL.
    for field in shared_fields:

        summary_col = summaries.c[field]
        detail_col = details.c[field]

        # Each CASE statement returns either 1 when field values match or 0
        statement = (
            select(
                func.count().label("compared_lots"),

                func.sum(
                    case(
                        (
                            summary_col.is_not(None)
                            & detail_col.is_not(None)
                            & (summary_col == detail_col),
                            1,
                        ),
                        else_=0,
                    )
                ).label("match_count"),

                func.sum(
                    case(
                        (
                            summary_col.is_not(None)
                            & detail_col.is_not(None)
                            & (summary_col != detail_col),
                            1,
                        ),
                        else_=0,
                    )
                ).label("mismatch_count"),

                func.sum(
                    case(
                        (
                            summary_col.is_not(None)
                            & detail_col.is_(None),
                            1,
                        ),
                        else_=0,
                    )
                ).label("summary_only_count"),

                func.sum(
                    case(
                        (
                            summary_col.is_(None)
                            & detail_col.is_not(None),
                            1,
                        ),
                        else_=0,
                    )
                ).label("detail_only_count"),

                func.sum(
                    case(
                        (
                            summary_col.is_(None)
                            & detail_col.is_(None),
                            1,
                        ),
                        else_=0,
                    )
                ).label("both_null_count"),
            )
            # Join the lot summaries and lot details tables on lot_id
            # to compare the shared fields between the two tables.
            .select_from(
                summaries.join(
                    details,
                    summaries.c.lot_id == details.c.lot_id,
                )
            )
        )
        # Will execute the statement and return one row with all the 
        # shared field comparison results.
        row = conn.execute(statement).one()

        results.append(
            {
                "database_name": database_name,
                "field_name": field,
                "compared_lots": int(row.compared_lots),

                # SUM over an empty join can be null, 
                # so use 0 in that case.
                "match_count": int(row.match_count or 0),
                "mismatch_count": int(row.mismatch_count or 0),
                "summary_only_count": int(
                    row.summary_only_count or 0
                ),
                "detail_only_count": int(
                    row.detail_only_count or 0
                ),
                "both_null_count": int(
                    row.both_null_count or 0
                ),
            }
        )

    return results

# ---------------------------------------------------------
# SAMPLE_SHARED_FIELD_DISAGREEMENTS
# ---------------------------------------------------------

def sample_shared_field_disagreements(
    conn,
    field_name: str,
    limit: int = 20,
):
    """Retrieve examples of conflicting non-NULL field values. 
    
    This is a helper function for displaying disagreements between 
    summary and detail tables.
    """

    summaries = staging_lot_summaries
    details = staging_lot_details

    if (
        field_name not in summaries.c
        or field_name not in details.c
    ):
        raise ValueError(f"Invalid shared field: {field_name}")

    summary_col = summaries.c[field_name]
    detail_col = details.c[field_name]

    statement = (
        select(
            summaries.c.lot_id,
            summaries.c.auction_id,
            summary_col.label("summary_value"),
            detail_col.label("detail_value"),
        )
        .select_from(
            summaries.join(
                details,
                summaries.c.lot_id == details.c.lot_id,
            )
        )
        .where(
            summary_col.is_not(None)
            & detail_col.is_not(None)
            & (summary_col != detail_col)
        )
        .order_by(summaries.c.lot_id)
        .limit(limit)
    )

    return [
        dict(row)
        for row in conn.execute(statement).mappings()
    ]

# ----------------------------------------------------------------------
# CREATE_COMPARISON_RESULT
# ----------------------------------------------------------------------

def create_comparison_result():
    """Create the counts shared by all comparison types."""

    return {
        "compared_lots": 0,
        "both_present_count": 0,
        "lot_only_count": 0,
        "auction_only_count": 0,
        "both_null_count": 0,
        "samples": [],
    }


# ----------------------------------------------------------------------
# RECORD_COMPARISON_COVERAGE
# ----------------------------------------------------------------------

def record_comparison_coverage(result, row):
    """Count source coverage and return whether both values are present."""

    result["compared_lots"] += 1

    lot_value = row["lot_value"]
    auction_value = row["auction_value"]

    if lot_value is None and auction_value is None:
        result["both_null_count"] += 1
        return False

    if lot_value is None:
        result["auction_only_count"] += 1
        return False

    if auction_value is None:
        result["lot_only_count"] += 1
        return False

    result["both_present_count"] += 1
    return True


# ----------------------------------------------------------------------
# ADD_COMPARISON_SAMPLE
# ----------------------------------------------------------------------

def add_comparison_sample(
    result,
    row,
    *,
    reason,
    sample_limit,
):
    """Keep a bounded number of examples with their source identifiers."""

    if len(result["samples"]) >= sample_limit:
        return

    result["samples"].append(
        {
            "lot_id": row["lot_id"],
            "auction_id": row["auction_id"],
            "lot_value": row["lot_value"],
            "auction_value": row["auction_value"],
            "reason": reason,
        }
    )

# ----------------------------------------------------------------------
# COMPARE_TIMESTAMP_FIELDS
# ----------------------------------------------------------------------

def compare_timestamp_fields(rows, *, sample_limit=5):
    """Compare UTC instants and summarize lot-minus-auction differences."""

    result = create_comparison_result()

    result.update(
        {
            "valid_pair_count": 0,
            "invalid_pair_count": 0,
            "match_count": 0,
            "mismatch_count": 0,
            "lot_earlier_count": 0,
            "lot_later_count": 0,
            "difference_seconds_total": 0.0,
            "difference_seconds_min": None,
            "difference_seconds_max": None,
        }
    )

    for row in rows:

        if not record_comparison_coverage(result, row):
            continue

        try:
            lot_timestamp = parse_utc_timestamp(
                row["lot_value"],
                "lot_value",
            )

            auction_timestamp = parse_utc_timestamp(
                row["auction_value"],
                "auction_value",
            )

        except ValueError as exc:
            result["invalid_pair_count"] += 1

            add_comparison_sample(
                result,
                row,
                reason=str(exc),
                sample_limit=sample_limit,
            )

            continue

        difference = (
            lot_timestamp - auction_timestamp
        ).total_seconds()

        result["valid_pair_count"] += 1
        result["difference_seconds_total"] += difference

        minimum = result["difference_seconds_min"]
        maximum = result["difference_seconds_max"]

        if minimum is None or difference < minimum:
            result["difference_seconds_min"] = difference

        if maximum is None or difference > maximum:
            result["difference_seconds_max"] = difference

        if difference == 0:
            result["match_count"] += 1
            continue

        result["mismatch_count"] += 1

        if difference < 0:
            result["lot_earlier_count"] += 1
        else:
            result["lot_later_count"] += 1

        add_comparison_sample(
            result,
            row,
            reason=f"lot_minus_auction_seconds={difference}",
            sample_limit=sample_limit,
        )

    return result

# ----------------------------------------------------------------------
# COMPARE_EQUALITY_FIELDS
# ----------------------------------------------------------------------

def compare_equality_fields(rows, *, sample_limit=5):
    """Compare non-NULL values directly without coercing their types."""

    result = create_comparison_result()

    result.update(
        {
            "match_count": 0,
            "mismatch_count": 0,
        }
    )

    for row in rows:

        if not record_comparison_coverage(result, row):
            continue

        if row["lot_value"] == row["auction_value"]:
            result["match_count"] += 1

        else:
            result["mismatch_count"] += 1

            add_comparison_sample(
                result,
                row,
                reason="Values differ",
                sample_limit=sample_limit,
            )

    return result

# ----------------------------------------------------------------------
# COMPARE_CATEGORY_MAPPING_FIELDS
# ----------------------------------------------------------------------

def compare_category_mapping_fields(
    rows,
    *,
    sample_limit=5,
):
    """Count label-to-ID associations and identify ambiguous mappings."""

    result = create_comparison_result()

    result.update(
        {
            "valid_pair_count": 0,
            "invalid_pair_count": 0,
        }
    )

    pair_counts = Counter()

    for row in rows:

        if not record_comparison_coverage(result, row):
            continue

        label = row["lot_value"]
        category_id = row["auction_value"]

        if (
            not isinstance(label, str)
            or not label.strip()
            or type(category_id) is not int
        ):
            result["invalid_pair_count"] += 1

            add_comparison_sample(
                result,
                row,
                reason=(
                    "Expected a nonempty lot category label "
                    "and an integer auction category ID"
                ),
                sample_limit=sample_limit,
            )

            continue

        # Remove surrounding whitespace without merging case variants.
        label = label.strip()

        pair_counts[(label, category_id)] += 1
        result["valid_pair_count"] += 1

    ids_by_label = {}
    labels_by_id = {}

    mapping_pairs = []

    for (label, category_id), count in sorted(
        pair_counts.items()
    ):
        ids_by_label.setdefault(label, set()).add(category_id)
        labels_by_id.setdefault(category_id, set()).add(label)

        mapping_pairs.append(
            {
                "lot_label": label,
                "auction_type_id": category_id,
                "lot_count": count,
            }
        )

    result["mapping_pairs"] = mapping_pairs

    result["labels_with_multiple_ids"] = {
        label: sorted(category_ids)
        for label, category_ids in ids_by_label.items()
        if len(category_ids) > 1
    }

    result["ids_with_multiple_labels"] = {
        category_id: sorted(labels)
        for category_id, labels in labels_by_id.items()
        if len(labels) > 1
    }

    return result

# ----------------------------------------------------------------------
# AUDIT_LOT_AUCTION_FIELDS
# ----------------------------------------------------------------------

def audit_lot_auction_fields(
    conn,
    database_name,
    comparisons,
) -> list[dict]:
    """Compare configured lot fields with their parent auction fields.

    Each result identifies the source database, lot table, comparison,
    and comparison type. Summary and detail observations remain separate.

    Only lots with a matching parent auction are compared. Missing
    parent auctions are reported by the referential-integrity audit.
    """

    lot_tables = {
        "staging_lot_summaries": staging_lot_summaries,
        "staging_lot_details": staging_lot_details,
    }

    comparison_handlers = {
        "timestamp": compare_timestamp_fields,
        "equality": compare_equality_fields,
        "category_mapping": compare_category_mapping_fields,
    }

    audit_results = []

    # ------------------------------------------------------------------
    # 1. VALIDATE THE COMPLETE COMPARISON CONFIGURATION
    # ------------------------------------------------------------------

    # Check all configured names before executing comparison queries.
    for comparison in comparisons:
        comparison_name = comparison["name"]
        comparison_type = comparison["comparison"]
        lot_field = comparison["lot_field"]
        auction_field = comparison["auction_field"]

        if comparison_type not in comparison_handlers:
            raise ValueError(
                f"{comparison_name}: unsupported comparison type "
                f"{comparison_type!r}"
            )

        if auction_field not in staging_auctions.c:
            raise ValueError(
                f"{comparison_name}: staging_auctions "
                f"has no column {auction_field!r}"
            )

        for table_name in comparison["lot_tables"]:

            if table_name not in lot_tables:
                raise ValueError(
                    f"{comparison_name}: unsupported lot table "
                    f"{table_name!r}"
                )

            lot_table = lot_tables[table_name]

            if lot_field not in lot_table.c:
                raise ValueError(
                    f"{comparison_name}: {table_name} "
                    f"has no column {lot_field!r}"
                )

    # ------------------------------------------------------------------
    # 2. QUERY AND COMPARE EACH CONFIGURED FIELD PAIR
    # ------------------------------------------------------------------

    for comparison in comparisons:
        comparison_name = comparison["name"]
        comparison_type = comparison["comparison"]
        lot_field = comparison["lot_field"]
        auction_field = comparison["auction_field"]

        # Select the helper that implements this comparison behavior.
        handler = comparison_handlers[comparison_type]

        for table_name in comparison["lot_tables"]:
            lot_table = lot_tables[table_name]

            # Standard labels let all three helpers accept the same
            # row structure despite different physical column names.
            stmt = (
                select(
                    lot_table.c.lot_id,
                    lot_table.c.auction_id,
                    lot_table.c[lot_field].label(
                        "lot_value"
                    ),
                    staging_auctions.c[auction_field].label(
                        "auction_value"
                    ),
                )
                .select_from(
                    lot_table.join(
                        staging_auctions,
                        lot_table.c.auction_id
                        == staging_auctions.c.auction_id,
                    )
                )
                .order_by(lot_table.c.lot_id)
            )

            # Pass the result iterator directly to the helper.
            # Avoid loading every joined row into a Python list.
            rows = conn.execute(stmt).mappings()

            try:
                comparison_result = handler(
                    rows,
                    sample_limit=5,
                )

            finally:
                rows.close()

            # Attach enough context to interpret and aggregate the
            # findings without mixing summary and detail observations.
            audit_results.append(
                {
                    "database_name": database_name,
                    "comparison_name": comparison_name,
                    "comparison_type": comparison_type,
                    "lot_table": table_name,
                    "lot_field": lot_field,
                    "auction_table": staging_auctions.name,
                    "auction_field": auction_field,
                    **comparison_result,
                }
            )

    return audit_results