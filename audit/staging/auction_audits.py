import re
from collections import Counter
from sqlalchemy import select
from processing.helpers.temporal import (
    parse_utc_timestamp,
    HENDERSON_TIMEZONE,
)

# ----------------------------------------------------------------------
# AUDIT_ABANDONMENT_PICKUP_DATES
# ----------------------------------------------------------------------
def audit_abandonment_pickup_dates(
    conn,
    database_name,
    auction_table,
    *,
    sample_limit=10,
):
    """Check whether pickup month/day matches source or local abandonment."""

    counts = Counter()
    samples = []

    stmt = select(
        auction_table.c.auction_id,
        auction_table.c.abandon_date_source,
        auction_table.c.pickup_date_source,
    ).order_by(auction_table.c.auction_id)

    rows = conn.execute(stmt).mappings()

    try:
        for row in rows:
            counts["examined"] += 1

            abandonment = row["abandon_date_source"]
            pickup_text = row["pickup_date_source"]

            if abandonment is None or pickup_text is None:
                counts["missing_input"] += 1
                continue

            pickup_match = (
                re.fullmatch(
                    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|"
                    r"Saturday|Sunday) \(([0-9]{2}/[0-9]{2})\)",
                    pickup_text.strip(),
                )
                if isinstance(pickup_text, str)
                else None
            )

            if pickup_match is None:
                counts["unrecognized_pickup_format"] += 1
                continue

            try:
                source = parse_utc_timestamp(
                    abandonment,
                    "abandon_date_source",
                )
            except (ValueError, TypeError):
                counts["invalid_abandonment"] += 1
                continue

            local = source.astimezone(HENDERSON_TIMEZONE)

            pickup_month_day = pickup_match.group(1)
            source_matches = (
                source.strftime("%m/%d") == pickup_month_day
            )
            local_matches = (
                local.strftime("%m/%d") == pickup_month_day
            )

            if source_matches and local_matches:
                outcome = "both_match"
            elif source_matches:
                outcome = "source_only_matches"
            elif local_matches:
                outcome = "local_only_matches"
            else:
                outcome = "neither_matches"

            counts[outcome] += 1

            # Inspect exceptions to preserving the source date first.
            if outcome in ("local_only_matches", "neither_matches"):
                if len(samples) < sample_limit:
                    samples.append({
                        "auction_id": row["auction_id"],
                        "source_abandonment": abandonment,
                        "local_abandonment": local.isoformat(
                            timespec="milliseconds"
                        ),
                        "pickup_text": pickup_text,
                        "result": outcome,
                    })

    finally:
        rows.close()

    return {
        "database_name": database_name,
        "counts": dict(counts),
        "samples": samples,
    }

# ----------------------------------------------------------------------
# AUDIT_ABANDONMENT_MAPPING
# ----------------------------------------------------------------------
def audit_abandonment_mapping(
    conn,
    database_name,
    auction_table,
    *,
    sample_limit=5,
):
    """Compare abandonment timestamps with Henderson time and pickup text."""

    counts = Counter({
        "auctions_examined": 0,
        "missing_abandonment": 0,
        "invalid_abandonment": 0,
        "valid_abandonment": 0,
    })

    source_times = Counter()
    samples_by_pattern = {}
    invalid_samples = []

    stmt = (
        select(
            auction_table.c.auction_id,
            auction_table.c.auction_number,
            auction_table.c.abandon_date_source,
            auction_table.c.closing_date_source,
            auction_table.c.pickup_date_source,
        )
        .order_by(auction_table.c.auction_id)
    )

    rows = conn.execute(stmt).mappings()

    try:
        for row in rows:
            counts["auctions_examined"] += 1
            abandon_value = row["abandon_date_source"]

            if abandon_value is None:
                counts["missing_abandonment"] += 1
                continue

            try:
                abandon_utc = parse_utc_timestamp(
                    abandon_value,
                    "abandon_date_source",
                )
            except (ValueError, TypeError) as exc:
                counts["invalid_abandonment"] += 1

                if len(invalid_samples) < sample_limit:
                    invalid_samples.append({
                        "auction_id": row["auction_id"],
                        "abandon_date_source": abandon_value,
                        "reason": str(exc),
                    })

                continue

            counts["valid_abandonment"] += 1

            abandon_local = abandon_utc.astimezone(
                HENDERSON_TIMEZONE
            )

            source_time = abandon_utc.time().isoformat(
                timespec="milliseconds"
            )
            source_times[source_time] += 1

            # Keep examples for each source time and seasonal offset.
            pattern = (
                f"UTC time {source_time}, "
                f"Henderson offset {abandon_local.strftime('%z')}"
            )

            samples = samples_by_pattern.setdefault(pattern, [])

            if len(samples) >= sample_limit:
                continue

            # Convert the auction close only for retained examples.
            close_local = None
            close_error = None

            if row["closing_date_source"] is not None:
                try:
                    close_utc = parse_utc_timestamp(
                        row["closing_date_source"],
                        "closing_date_source",
                    )
                    close_local = close_utc.astimezone(
                        HENDERSON_TIMEZONE
                    ).isoformat(timespec="milliseconds")
                except (ValueError, TypeError) as exc:
                    close_error = str(exc)

            example = {
                "auction_id": row["auction_id"],
                "auction_number": row["auction_number"],
                "abandon_date_source": abandon_value,
                "abandonment_at_local": (
                    abandon_local.isoformat(timespec="milliseconds")
                ),
                "auction_close_at_local": close_local,
                "pickup_date_source": row["pickup_date_source"],
            }

            if close_error is not None:
                example["auction_close_error"] = close_error

            samples.append(example)

    finally:
        rows.close()

    return {
        "database_name": database_name,
        "counts": dict(counts),
        "source_time_counts": dict(source_times),
        "samples_by_pattern": samples_by_pattern,
        "invalid_samples": invalid_samples,
    }

# ---------------------------------------------------------
# AUDIT_AUCTION_ID_OVERLAP
# ---------------------------------------------------------

def audit_auction_id_overlap(auctions_by_database: dict[str, list]):

    sources_by_auction_id = {}

    for database_name, auctions in auctions_by_database.items():
        for auction in auctions:
            auction_id = auction["auction_id"]

            # Either gets the existing sources for this auction_id 
            # or creates a new empty dict.
            sources = sources_by_auction_id.setdefault(auction_id, {})

            # Populate the nested dictionary with the database name as the key
            # and the auction number as the value.
            sources[database_name] = auction["auction_number"]

    return {
        auction_id: sources
        for auction_id, sources in sorted(sources_by_auction_id.items())
        if len(sources) > 1
    }
