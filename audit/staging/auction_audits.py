import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from sqlalchemy import select

from processing.helpers.temporal import (
    parse_utc_timestamp,
    HENDERSON_TIMEZONE,
)

from database.staging_tables import (
    staging_lot_summaries,
    staging_lot_details,
)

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

# ----------------------------------------------------------------------
# COLLECT_LOT_NUMBER_OBSERVATIONS
# ----------------------------------------------------------------------

def collect_lot_number_observations(conn, database_name):
    """Collect lot numbers from staging summaries and details."""

    observations = []

    for table in (
        staging_lot_summaries,
        staging_lot_details,
    ):
        stmt = select(
            table.c.lot_number,
            table.c.lot_id,
            table.c.auction_id,
        )

        rows = conn.execute(stmt).mappings()

        try:
            for row in rows:
                observations.append({
                    "database_name": database_name,
                    "table_name": table.name,
                    **dict(row),
                })
        finally:
            rows.close()

    return {
        "observations": observations,
    }


# ----------------------------------------------------------------------
# AUDIT_LOT_NUMBER_UNIQUENESS
# ----------------------------------------------------------------------

def audit_lot_number_uniqueness(monthly_results, *, sample_limit=10):
    """Find lot numbers used by more than one distinct lot(if any)."""

    lot_ids_by_lot_number = defaultdict(set)
    examples_by_lot_number = defaultdict(list)

    for database_results in monthly_results.values():
        lot_number_results = database_results["lot_number_observations"]
        observations = lot_number_results["observations"]

        for observation in observations:
            lot_number = observation["lot_number"]
            lot_id = observation["lot_id"]

            known_lot_ids = lot_ids_by_lot_number[lot_number]

            # Prevents audit from counting the same lot multiple times 
            # if it appears in both summary and detail tables.
            if lot_id in known_lot_ids:
                continue

            known_lot_ids.add(lot_id)

            examples = examples_by_lot_number[lot_number]

            if len(examples) < sample_limit:
                examples.append(observation)

    reused_lot_numbers = sorted(
        lot_number
        for lot_number, lot_ids in lot_ids_by_lot_number.items()
        if len(lot_ids) > 1
    )

    return {
        "distinct_lot_numbers": len(lot_ids_by_lot_number),
        "reused_lot_number_count": len(reused_lot_numbers),
        "reused_number_samples": [
            {
                "lot_number": lot_number,
                "distinct_lot_count": len(
                    lot_ids_by_lot_number[lot_number]
                ),
                "examples": examples_by_lot_number[lot_number],
            }
            for lot_number in reused_lot_numbers[:sample_limit]
        ],
    }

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
# AUDIT_PICKUP_ABANDONMENT_DATES
# ----------------------------------------------------------------------

def audit_pickup_abandonment_dates(
    conn,
    database_name,
    auction_table,
    *,
    sample_limit=3,
):
    """Compare local pickup dates with both abandonment interpretations."""

    counts = Counter()
    pickup_day_gaps = Counter()
    source_abandonment_gaps = Counter()
    local_abandonment_gaps = Counter()

    samples_by_pattern = defaultdict(list)
    invalid_samples = []

    stmt = select(
        auction_table.c.auction_id,
        auction_table.c.closing_date_source,
        auction_table.c.pickup_date_source,
        auction_table.c.abandon_date_source,
    ).order_by(auction_table.c.auction_id)

    rows = conn.execute(stmt).mappings()

    try:
        for row in rows:
            counts["examined"] += 1

            fields = (
                "closing_date_source",
                "pickup_date_source",
                "abandon_date_source",
            )

            if any(row[field] is None for field in fields):
                counts["missing_input"] += 1
                continue

            try:
                close_local = parse_utc_timestamp(
                    row["closing_date_source"],
                    "closing_date_source",
                ).astimezone(HENDERSON_TIMEZONE)

                abandon_source = parse_utc_timestamp(
                    row["abandon_date_source"],
                    "abandon_date_source",
                )

                pickup_text = row["pickup_date_source"]

                if not isinstance(pickup_text, str):
                    raise ValueError("Pickup value must be text")

                match = re.fullmatch(
                    r"(Monday|Tuesday|Wednesday|Thursday|Friday|"
                    r"Saturday|Sunday) \(([0-9]{2})/([0-9]{2})\)",
                    pickup_text.strip(),
                )

                if match is None:
                    raise ValueError("Unrecognized pickup format")

                weekday, month, day = match.groups()
                close_date = close_local.date()

                # Pickup text has no year. Infer the nearest valid
                # date using the closing year and adjacent years.
                candidates = []

                for year in (
                    close_date.year - 1,
                    close_date.year,
                    close_date.year + 1,
                ):
                    try:
                        candidates.append(
                            date(year, int(month), int(day))
                        )
                    except ValueError:
                        continue

                if not candidates:
                    raise ValueError("Invalid pickup month/day")

                distances = [
                    abs((candidate - close_date).days)
                    for candidate in candidates
                ]
                nearest = min(distances)

                nearest_dates = [
                    candidate
                    for candidate, distance in zip(
                        candidates, distances
                    )
                    if distance == nearest
                ]

                if len(nearest_dates) != 1:
                    raise ValueError("Ambiguous pickup year")

                pickup_date = nearest_dates[0]

                weekdays = (
                    "Monday", "Tuesday", "Wednesday", "Thursday",
                    "Friday", "Saturday", "Sunday",
                )

                if weekdays[pickup_date.weekday()] != weekday:
                    raise ValueError(
                        "Pickup weekday disagrees with inferred date"
                    )

            except (ValueError, TypeError) as exc:
                counts["invalid_input"] += 1

                if len(invalid_samples) < sample_limit:
                    invalid_samples.append({
                        "auction_id": row["auction_id"],
                        "reason": str(exc),
                    })

                continue

            counts["compared"] += 1

            expected_pickup_date = close_date + timedelta(days=3)

            if pickup_date == expected_pickup_date:
                counts["matches_three_day_expectation"] += 1
            else:
                counts["differs_from_three_day_expectation"] += 1

            abandon_source_date = abandon_source.date()
            abandon_local_date = abandon_source.astimezone(
                HENDERSON_TIMEZONE
            ).date()

            pickup_gap = (pickup_date - close_date).days
            source_gap = (abandon_source_date - pickup_date).days
            local_gap = (abandon_local_date - pickup_date).days

            pickup_day_gaps[pickup_gap] += 1
            source_abandonment_gaps[source_gap] += 1
            local_abandonment_gaps[local_gap] += 1

            pattern = (
                f"pickup_minus_close={pickup_gap}, "
                f"source_abandon_minus_pickup={source_gap}, "
                f"local_abandon_minus_pickup={local_gap}"
            )

            samples = samples_by_pattern.setdefault(pattern, [])

            if len(samples) < sample_limit:
                samples.append({
                    "auction_id": row["auction_id"],
                    "close_date_local": close_date.isoformat(),
                    "pickup_text": pickup_text,
                    "pickup_date_local": pickup_date.isoformat(),
                    "expected_pickup_date": (
                        expected_pickup_date.isoformat()
                    ),
                    "abandon_date_source": (
                        row["abandon_date_source"]
                    ),
                    "abandon_source_date": (
                        abandon_source_date.isoformat()
                    ),
                    "abandon_local_date": (
                        abandon_local_date.isoformat()
                    ),
                })

    finally:
        rows.close()

    return {
        "database_name": database_name,
        "counts": dict(counts),
        "pickup_minus_close_days": dict(pickup_day_gaps),
        "source_abandon_minus_pickup_days": (
            dict(source_abandonment_gaps)
        ),
        "local_abandon_minus_pickup_days": (
            dict(local_abandonment_gaps)
        ),
        "samples_by_pattern": samples_by_pattern,
        "invalid_samples": invalid_samples,
    }