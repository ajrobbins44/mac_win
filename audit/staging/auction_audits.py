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

# ----------------------------------------------------------------------
# COLLECT_PRODUCT_FIELD_OBSERVATIONS    
# ----------------------------------------------------------------------

def collect_product_field_observations(
    conn, 
    database_name,
    *,
    excluded_auction_ids=(),
):
    """Collect product fields from the two known staging lot tables."""

    # Fields shared between summary and detail tables.
    shared_fields = ("inventory_id", "product_upc", "product_name")
    observations = {}

    for source_name, table in (
        ("summary", staging_lot_summaries),
        ("detail", staging_lot_details),
    ):
        fields = ("lot_id", "auction_id", *shared_fields)

        # Add additional fields unique to the detail source table.
        if source_name == "detail":
            fields += ("product_id", "product_model")

        stmt = select(
            *(table.c[field] for field in fields)
        ).where(
            # Excluded auctions based on the overlapping auctions 
            # found in previous audit.
            table.c.auction_id.not_in(excluded_auction_ids)
        )

        rows = conn.execute(stmt).mappings()

        try:
            observations[source_name] = [dict(row) for row in rows]
        finally:
            rows.close()

    return observations

# ----------------------------------------------------------------------
# _PRODUCT_AUDIT_VALUE
# ----------------------------------------------------------------------

def _product_audit_value(value):
    """For this audit only, treat NULL/blank text as missing; trim text."""

    if isinstance(value, str):
        return value.strip() or None
    
    return value

# ----------------------------------------------------------------------
# AUDIT_PRODUCT_FIELDS
# ----------------------------------------------------------------------

def audit_product_fields(monthly_results, *, sample_limit=3):
    """Profile coverage, distinct-lot reuse and associations across databases.

    Keep endpoints separate. Repetition counts distinct lot IDs, not duplicate
    endpoint/month observations. Relationships describe observed associations,
    not proof that records are the same product or contain errors.
    """
    results = {}

    for source_name in ("summary", "detail"):
        fields = ("inventory_id", "product_upc", "product_name")

        # Add additional fields unique to the detail source table.
        if source_name == "detail":
            fields += ("product_id", "product_model")

        # Start with an array of 3 one-element tuples containing fields to compare.
        groups_to_audit = [(field,) for field in fields]

        # Add 2 more two-element tuples when using detail source table.
        # Fields in question are unique to the detail source table.
        if source_name == "detail":
            groups_to_audit += [
                ("product_id", "product_model"),
                ("product_name", "product_model"),
            ]

        source_results = []

        for group_fields in groups_to_audit:

            # Collect the other fields to compare related values with the group fields.
            related_fields = tuple(f for f in fields if f not in group_fields)

            value_groups = {}
            observation_count = 0
            missing_count = 0

            for database_name, database_results in monthly_results.items():

                observations = database_results["product_field_observations"]

                for row in observations[source_name]:
                    observation_count += 1

                    # Holds the row's field names and their corresponding values.
                    values = {f: _product_audit_value(row[f]) for f in fields}

                    # Holds the row's values for the group fields tuple being compared.
                    key = tuple(values[f] for f in group_fields)

                    if any(value is None for value in key):
                        missing_count += 1
                        continue

                    if key not in value_groups:

                        # Holds the accumulated data for this group of values.
                        value_groups[key] = {
                            "lot_ids": set(),
                            "auction_ids": set(),
                            "related_values": {f: set() for f in related_fields},
                            "examples": [],
                        }

                    # Get the inner group for the current value_groups key.
                    group = value_groups[key]

                    # Add the current row to the group's examples if it hasn't been 
                    # added before or does not exceed the sample limit.
                    if row["lot_id"] not in group["lot_ids"]:

                        if len(group["examples"]) < sample_limit:
                            group["examples"].append({
                                "database_name": database_name,
                                "lot_id": row["lot_id"],
                                "auction_id": row["auction_id"],
                                **values,
                            })

                    # Update the group's lot and auction ID sets with the current row's values.
                    group["lot_ids"].add(row["lot_id"])
                    group["auction_ids"].add(row["auction_id"])

                    # Update the group's related values with the current row's 
                    # values if they are not None.
                    for field in related_fields:
                        if values[field] is not None:
                            group["related_values"][field].add(values[field])

            # Helper function to describe and summarize a group's data for reporting purposes.
            def describe_group(key):

                group = value_groups[key]

                return {
                    # Pair the field names with their corresponding values from the group's key.
                    "value": dict(zip(group_fields, key)),
                    "distinct_lot_count": len(group["lot_ids"]),
                    "distinct_auction_count": len(group["auction_ids"]),
                    "related_value_counts": {
                        f: len(v) for f, v in group["related_values"].items()
                    },
                    "related_value_examples": {
                        f: sorted(v, key=str)[:sample_limit]
                        for f, v in group["related_values"].items()
                    },
                    "lot_examples": group["examples"],
                }

            # Identify which keys have multiple lot IDs associated with them.
            repeated_keys = [
                key for key, group in value_groups.items()
                if len(group["lot_ids"]) > 1
            ]
            repeated_keys.sort(key=lambda k: (-len(value_groups[k]["lot_ids"]), str(k)))

            associations = []

            # Identify which keys have multiple related values from the related fields.
            for field in related_fields:
                multiple_keys = [
                    key for key, group in value_groups.items()
                    if len(group["related_values"][field]) > 1
                ]
                multiple_keys.sort(key=lambda k: (
                    # Sort by the number of related values in descending order, 
                    # then by the key as a string.
                    -len(value_groups[k]["related_values"][field]), str(k)
                ))
                associations.append({
                    "related_field": field,
                    "values_with_multiple_associations": len(multiple_keys),
                    "examples": [describe_group(k) for k in multiple_keys[:sample_limit]],
                })

            source_results.append({
                "fields": list(group_fields),
                "observations": observation_count,
                "missing_observations": missing_count,
                "populated_observations": observation_count - missing_count,
                "distinct_values": len(value_groups),
                "values_on_multiple_lots": len(repeated_keys),
                "values_on_multiple_lots_and_auctions": sum(
                    len(value_groups[k]["auction_ids"]) > 1 for k in repeated_keys
                ),
                "repeated_value_examples": [
                    describe_group(k) for k in repeated_keys[:sample_limit]
                ],
                "associations": associations,
            })

        results[source_name] = source_results

    return results

# ----------------------------------------------------------------------
# AUDIT_UPCS_WITH_MULTIPLE_PRODUCT_IDS
# ----------------------------------------------------------------------
def audit_upcs_with_multiple_product_ids(
    monthly_results,
    *,
    sample_limit=5,
):
    """Compare product names for UPCs associated with multiple product IDs."""

    products_by_upc = {}

    for database_name, database_results in monthly_results.items():

        observations = database_results[
            "product_field_observations"
        ]

        # Use "detail" because product_id field is unique 
        # to the detail source table.
        detail_rows = observations["detail"]

        for row in detail_rows:
            upc = _product_audit_value(row["product_upc"])
            product_id = row["product_id"]
            product_name = _product_audit_value(
                row["product_name"]
            )

            if upc is None or product_id is None:
                continue

            # Initialize the UPC entry if it doesn't exist yet.
            if upc not in products_by_upc:
                products_by_upc[upc] = {}

            # Get the inner dictionary of products for this UPC.
            products = products_by_upc[upc]

            if product_id not in products:
                products[product_id] = {
                    "lot_ids": set(),
                    "auction_ids": set(),
                    "product_names": set(),
                }

            product = products[product_id]

            # Sets prevent repeated monthly observations from
            # counting the same lot or auction more than once.
            product["lot_ids"].add(row["lot_id"])
            product["auction_ids"].add(row["auction_id"])

            if product_name is not None:
                product["product_names"].add(product_name)

    multiple_id_upcs = [
        upc
        for upc, products in products_by_upc.items()
        if len(products) > 1
    ]

    # Show frequently occurring UPCs first.
    multiple_id_upcs.sort(
        key=lambda upc: (
            -sum(
                len(product["lot_ids"])
                for product in products_by_upc[upc].values()
            ),
            upc,
        )
    )

    return {
        "upcs_with_multiple_product_ids": len(multiple_id_upcs),
        "examples": [
            {
                "product_upc": upc,
                "products": [
                    {
                        "product_id": product_id,
                        "distinct_lot_count": len(
                            product["lot_ids"]
                        ),
                        "distinct_auction_count": len(
                            product["auction_ids"]
                        ),
                        "product_names": sorted(
                            product["product_names"]
                        ),
                    }
                    for product_id, product in sorted(
                        products_by_upc[upc].items()
                    )
                ],
            }
            for upc in multiple_id_upcs[:sample_limit]
        ],
    }
