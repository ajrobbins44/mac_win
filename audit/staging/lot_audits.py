from collections import Counter, defaultdict
from sqlalchemy.engine import Connection
from decimal import Decimal, InvalidOperation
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
    staging_bid_events,
)

from processing.helpers.temporal import (
    parse_utc_timestamp, 
    HENDERSON_TIMEZONE
)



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
# AUDIT_LOT_AUCTION_COMPARISON
# ----------------------------------------------------------------------

def audit_lot_auction_comparison(
    conn,
    database_name,
    comparisons,
):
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

    comparison_audit_results = []

    # ------------------------------------------------------------------
    # 1. VALIDATE THE COMPLETE COMPARISON CONFIGURATION
    # ------------------------------------------------------------------

    # Check all configured names before executing comparison queries.
    for comparison in comparisons:
        comparison_name = comparison["name"]
        comparison_type = comparison["comparison_type"]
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
        # 2. QUERY AND COMPARE EACH FIELD PAIR
        # ------------------------------------------------------------------

        for comparison in comparisons:
            comparison_name = comparison["name"]
            comparison_type = comparison["comparison_type"]
            lot_field = comparison["lot_field"]
            auction_field = comparison["auction_field"]

            # Select the helper for this comparison.
            handler = comparison_handlers[comparison_type]

            for table_name in comparison["lot_tables"]:
                lot_table = lot_tables[table_name]

                # Standard labels give every helper the same row structure.
                stmt = (
                    select(
                        lot_table.c.lot_id,
                        lot_table.c.auction_id,
                        lot_table.c[lot_field].label("lot_value"),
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

                rows = conn.execute(stmt).mappings()

                try:
                    comparison_result = handler(
                        rows,
                        sample_limit=10,
                    )
                finally:
                    rows.close()

                comparison_audit_results.append(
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

        return comparison_audit_results

# ----------------------------------------------------------------------
# COLLECT_DIMENSION_OBSERVATIONS
# ----------------------------------------------------------------------

def collect_dimension_observations(
    conn,
):
    """Identify and count individual dimensions values for eligible 
    auction lots from source detail tables.
    """

    observations = {}

    stmt = (
        select(
            staging_lot_details.c.dimensions_text,
            func.count().label("lot_count"),
        )
        .select_from(
            staging_lot_details.join(
                staging_auctions,
                staging_lot_details.c.auction_id
                == staging_auctions.c.auction_id,
            )
        )
        .where(
            staging_auctions.c.auction_type_id == 1,
        )
        .group_by(staging_lot_details.c.dimensions_text)
    )

    rows = conn.execute(stmt).mappings()

    try:
        return [dict(row) for row in rows]
    finally:
        rows.close()


# ----------------------------------------------------------------------
# AUDIT_DIMENSIONS
# ----------------------------------------------------------------------

def audit_dimensions(monthly_results, *, sample_limit=20):
    """Summarize dimensions coverage and common text values across databases."""

    results = {}

    value_counts = Counter()
    examined_count = 0
    null_count = 0
    blank_count = 0

    for database_name, database_results in monthly_results.items():
        observations = database_results["dimension_observations"]

        for observation in observations:
            value = observation["dimensions_text"]
            lot_count = observation["lot_count"]

            examined_count += lot_count

            if value is None:
                null_count += lot_count
                continue

            # SQLite TEXT values should arrive as strings.
            if not isinstance(value, str):
                raise ValueError(
                    f"{database_name}, staging_lot_details: "
                    f"dimensions_text must be text or None, "
                    f"got {value!r}"
                )
            
            # Combine values that differ only in surrounding whitespace.
            text = value.strip()

            if not text:
                blank_count += lot_count
                continue

            value_counts[text] += lot_count

    return {
        "examined_count": examined_count,
        "null_count": null_count,
        "blank_count": blank_count,
        "populated_count": sum(value_counts.values()),
        "distinct_text_count": len(value_counts),
        "common_values": [
            {
                "dimensions_text": text,
                "lot_count": lot_count,
            }
            for text, lot_count in value_counts.most_common(
                sample_limit
            )
        ],
    }

# ----------------------------------------------------------------------
# AUDIT_POSSIBLE_INSTANT_WINS
# ----------------------------------------------------------------------

def audit_possible_instant_wins(
    conn,
    database_name,
    *,
    sample_limit=5,
):
    """Find and summarize possible instant wins based on the criterias that actual 
    close dates are null and the instant-win and winning bid amounts are identical.
    """

    counts = Counter({
        "lots_examined": 0,
        "missing_close": 0,
        "present_close": 0,
    })

    # Each lot falls into one close-state and price-result combination.
    for close_state in ("missing_close", "present_close"):
        for price_result in (
            "prices_match",
            "prices_differ",
            "price_missing",
            "price_invalid",
        ):
            counts[f"{close_state}_{price_result}"] = 0

    samples_by_result = {}

    stmt = (
        select(
            staging_lot_details.c.lot_id,
            staging_lot_details.c.auction_id,
            staging_lot_details.c.closed_date_source,
            staging_lot_details.c.instant_win_price_source,
            staging_lot_details.c.winning_bid_amount_source,
            staging_lot_details.c.lot_status_source,
        )
        .order_by(staging_lot_details.c.lot_id)
    )

    rows = conn.execute(stmt).mappings()

    try:
        for row in rows:
            counts["lots_examined"] += 1

            close_state = (
                "missing_close"
                if row["closed_date_source"] is None
                else "present_close"
            )
            counts[close_state] += 1

            amounts = {}
            missing_fields = []
            invalid_fields = []

            for field in (
                "instant_win_price_source",
                "winning_bid_amount_source",
            ):
                value = row[field]

                if value is None:
                    missing_fields.append(field)
                    continue

                if not isinstance(value, str):
                    invalid_fields.append(field)
                    continue

                text = value.strip()

                if not text:
                    missing_fields.append(field)
                    continue

                try:
                    amount = Decimal(text)
                except InvalidOperation:
                    invalid_fields.append(field)
                    continue

                if not amount.is_finite() or amount < 0:
                    invalid_fields.append(field)
                    continue

                amounts[field] = amount

            if invalid_fields:
                price_result = "price_invalid"
            elif missing_fields:
                price_result = "price_missing"
            elif (
                amounts["instant_win_price_source"]
                == amounts["winning_bid_amount_source"]
            ):
                price_result = "prices_match"
            else:
                price_result = "prices_differ"

            result_name = f"{close_state}_{price_result}"
            counts[result_name] += 1

            samples = samples_by_result.setdefault(
                result_name,
                [],
            )

            if len(samples) < sample_limit:
                samples.append({
                    **dict(row),
                    "missing_price_fields": missing_fields,
                    "invalid_price_fields": invalid_fields,
                })

    finally:
        rows.close()

    return {
        "database_name": database_name,
        "counts": dict(counts),
        "samples_by_result": samples_by_result,
    }

# ---------------------------------------------------------
# SUMMARIZE_BID_HISTORY_CONSISTENCY
# ---------------------------------------------------------

def summarize_bid_history_consistency(rows, database_name, *, sample_limit=3):
    """Summarize one joined observation per lot, without changing values."""
    counts = Counter({
        "lots_examined": 0,
        "lots_without_bid_events": 0,
        "missing_actual_close_with_bid_events": 0,
        "invalid_timestamp_values": 0,
        "invalid_winning_amounts": 0,
    })
    end_differences = Counter()
    seasonal_differences = defaultdict(Counter)
    samples = defaultdict(list)
    latest_gap_min = None
    latest_gap_max = None

    # -----------------------------------------------
    # SAVE_SAMPLE
    # -----------------------------------------------
    def save_sample(category, row, **extra):
        if len(samples[category]) < sample_limit:
            samples[category].append({**dict(row), **extra})

    for row in rows:
        counts["lots_examined"] += 1

        # Skip lots with no bid events.
        if not row["event_count"]:
            counts["lots_without_bid_events"] += 1
            continue

        timestamps = {}

        for field in (
            "expected_close_date_source",
            "closed_date_source",
            "earliest_bid_time",
            "latest_bid_time",
            "earliest_bid_lot_end_time",
        ):
            value = row[field]

            # Skip any fields that have null values
            if value is None:
                timestamps[field] = None
                continue

            try:
                # Attempt to parse the timestamp value into a UTC datetime object.
                timestamps[field] = parse_utc_timestamp(value, field)

            except (TypeError, ValueError) as exc:
                # If parsing fails, record the invalid timestamp and save a sample for review.
                counts["invalid_timestamp_values"] += 1
                timestamps[field] = None
                save_sample("invalid_timestamp", row, field=field, reason=str(exc))

        # At this point, all timestamps are either parsed UTC datetime objects or None 
        # if they were null or invalid.
        expected = timestamps["expected_close_date_source"]

        # Value takes time extensions into account and can be None in 
        # some cases (e.g., if item was instant-win).
        actual = timestamps["closed_date_source"]

        # The end timestamp from the row attached to the lot's earliest 
        # (smallest) bid lot end time.
        earliest_end = timestamps["earliest_bid_lot_end_time"]

        # The latest (largest) bid timestamp for the lot.
        latest_bid = timestamps["latest_bid_time"]

        if row["closed_date_source"] is None:
            counts["missing_actual_close_with_bid_events"] += 1

        if expected is not None and earliest_end is not None:

            # Compare the difference between the earliest bid lot end time and 
            # the expected close date.
            difference = round((earliest_end - expected).total_seconds(), 3)
            counts["expected_close_pairs_compared"] += 1
            end_differences[difference] += 1

            local = expected.astimezone(HENDERSON_TIMEZONE)
            season = f"{local:%Y-%m}, Henderson offset {local:%z}"
            seasonal_differences[season][difference] += 1

            # Organize examples by their difference in seconds from the expected close date, 
            # such as 0, +14400 (+4 hours), +18000 (+5 hours).
            if difference in (0, 14400, 18000):
                category = f"earliest_end_minus_expected_{difference:+g}_seconds"
            else:
                category = "earliest_end_minus_expected_other"
            save_sample(category, row, difference_seconds=difference)

        else:
            counts["expected_close_pairs_unavailable"] += 1

        if actual is not None and latest_bid is not None:

            # Compare the gaps (difference) between the latest bid 
            # time and the actual close date.
            gap = round((latest_bid - actual).total_seconds(), 3)
            counts["latest_bid_actual_close_pairs_compared"] += 1

            # Track the minimum and maximum time gaps in seconds 
            # between the latest bid time and the actual close date.
            latest_gap_min = gap if latest_gap_min is None else min(latest_gap_min, gap)
            latest_gap_max = gap if latest_gap_max is None else max(latest_gap_max, gap)

            # Check if latest bid occurred after, before, or exactly at the actual close date.
            relation = "after" if gap > 0 else "before" if gap < 0 else "equal"
            counts[f"latest_bid_{relation}_actual_close"] += 1
            if relation == "after":
                save_sample("latest_bid_after_actual_close", row, difference_seconds=gap)
        else:
            counts["latest_bid_actual_close_pairs_unavailable"] += 1

        winning_value = row["winning_bid_amount_source"]

        # Skip rows with missing winning amounts.
        if winning_value is None:
            counts["missing_winning_amount"] += 1
            continue

        # Attempt to parse the winning amount as a non-negative finite Decimal.
        try:
            winning = Decimal(str(winning_value).strip())
            if not winning.is_finite() or winning < 0:
                raise ValueError("winning amount must be finite and nonnegative")
        except (InvalidOperation, ValueError) as exc:
            counts["invalid_winning_amounts"] += 1
            save_sample("invalid_winning_amount", row, reason=str(exc))
            continue

        for field in ("maximum_bid_amount", "maximum_displayed_bid"):
            value = row[field]

            if value is None:
                counts[f"{field}_missing"] += 1
                continue

            # The bid-event source fields are integer dollars, not cents.
            if type(value) is not int or value < 0:
                counts[f"{field}_invalid"] += 1
                save_sample("invalid_bid_amount", row, field=field)
                continue

            # Compare the bid amount to the winning amount to determine if 
            # it matches, is above, or below.
            difference = Decimal(value) - winning
            relation = "matches" if difference == 0 else "above" if difference > 0 else "below"
            counts[f"{field}_{relation}_winning"] += 1
            if relation != "matches":
                save_sample(
                    f"{field}_{relation}_winning", row,
                    difference_dollars=str(difference),
                )
                
    # -----------------------------------------------
    # DESCRIBE_DIFFERENCES
    # -----------------------------------------------
    def describe_differences(counter):
        return [
            {"difference_seconds": difference, "lot_count": count}
            for difference, count in counter.most_common(10)
        ]

    return {
        "database_name": database_name,
        "counts": dict(counts),
        "earliest_end_minus_expected": {
            "compared_lots": sum(end_differences.values()),
            "distinct_differences": len(end_differences),
            "common_differences": describe_differences(end_differences),
            "other_lots": sum(count for _, count in end_differences.most_common()[10:]),
        },
        "seasonal_earliest_end_minus_expected": {
            season: {
                "compared_lots": sum(differences.values()),
                "common_differences": describe_differences(differences),
                "other_lots": sum(count for _, count in differences.most_common()[10:]),
            }
            for season, differences in sorted(seasonal_differences.items())
        },
        "latest_bid_minus_actual_close_seconds_min": latest_gap_min,
        "latest_bid_minus_actual_close_seconds_max": latest_gap_max,
        "samples_by_result": dict(samples),
    }

# ----------------------------------------------------------------------
# AUDIT_BID_HISTORY_CONSISTENCY
# ----------------------------------------------------------------------

def audit_bid_history_consistency(conn, database_name, *, sample_limit=3):
    """Compare detail timestamps/prices with bid histories in one database.

    Examine all detail lots, including those without events. Observations
    from overlapping files remain separate. Min/max timestamp selection
    assumes the fixed-width UTC source format checked by timestamp audits.
    """
    bids = staging_bid_events
    details = staging_lot_details

    # One aggregate record per lot, rather than loading all bid events.
    history = (
        select(
            bids.c.lot_id,
            func.count().label("event_count"),
            func.min(bids.c.bid_time_source).label("earliest_bid_time"),
            func.max(bids.c.bid_time_source).label("latest_bid_time"),
            func.max(bids.c.bid_amount_source).label("maximum_bid_amount"),
            func.max(bids.c.displayed_bid_source).label("maximum_displayed_bid"),
        )
        .group_by(bids.c.lot_id)
        .subquery()
    )

    # Select the end time belonging to the earliest timestamped event.
    # Do not use MIN(lot_end_time), which could belong to another event.
    earliest_end = (
        select(bids.c.lot_end_time_source)
        .where(
            bids.c.lot_id == details.c.lot_id,
            bids.c.bid_time_source.is_not(None),
        )
        .order_by(bids.c.bid_time_source, bids.c.bid_sequence)
        .limit(1)
        .correlate(details)
        .scalar_subquery()
    )

    stmt = (
        select(
            details.c.lot_id,
            details.c.auction_id,
            details.c.expected_close_date_source,
            details.c.closed_date_source,
            details.c.winning_bid_amount_source,
            details.c.lot_status_source,
            history.c.event_count,
            history.c.earliest_bid_time,
            history.c.latest_bid_time,
            history.c.maximum_bid_amount,
            history.c.maximum_displayed_bid,
            earliest_end.label("earliest_bid_lot_end_time"),
        )
        .select_from(details.outerjoin(history, details.c.lot_id == history.c.lot_id))
        .order_by(details.c.lot_id)
    )

    rows = conn.execute(stmt).mappings()
    try:
        return summarize_bid_history_consistency(
            rows, database_name, sample_limit=sample_limit
        )
    finally:
        rows.close()