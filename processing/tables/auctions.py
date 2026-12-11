import json
from pathlib import Path
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from database.staging_tables import (
    collection_runs as staging_runs,
    staging_auctions
)
from database.processed_tables import auctions as processed_auctions
from database.processed_tables import collection_runs as processed_runs

from processing.helpers.temporal import (
    HENDERSON_TIMEZONE,
    parse_utc_timestamp,
    validate_past_calendar_date,
    validate_timestamp_range,
    normalize_henderson_timestamp_fields,
)
from processing.helpers.validation import (
    verify_keys_match,
    validate_nonnull_positive_integers,
    validate_nonnull_boolean_fields,
    validate_nonnull_nonnegative_integers
)

from processing.helpers.normalize import (
    normalize_nonnull_text_fields,
)


# ----------------------------------------------------------------------
# FILTER_AUCTIONS_STANDARD
# ----------------------------------------------------------------------

def filter_auctions_standard(auctions):
    """Validate auction type IDs and retain standard auction types."""

    auctions_retained = []

    for row in auctions:
        auction_type_id = row["auction_type_id"]

        if type(auction_type_id) is not int or auction_type_id <= 0:
            raise ValueError(
                f"Auction {row['auction_id']}: "
                "auction_type_id must be a positive integer, "
                f"got {auction_type_id!r}"
            )

        if auction_type_id == 1:
            auctions_retained.append(row)

    return auctions_retained

# ----------------------------------------------------------------------
# VALIDATE_BUILDING_SCOPE
# ----------------------------------------------------------------------

def validate_building_scope(
    building_id: int,
    target_building_ids: str,
) -> int:
    """Require the building to belong to the run's JSON target-building list."""

    if type(building_id) is not int or building_id <= 0:
        raise ValueError(
            f"building_id must be a positive integer, got {building_id!r}"
        )

    try: 
        allowed_buildings = json.loads(target_building_ids)

    except (TypeError, ValueError) as exc:
        raise ValueError(
            "target_building_ids must contain a valid JSON list"
        ) from exc

    if (
        not isinstance(allowed_buildings, list)
        or not allowed_buildings
        or any(
            type(value) is not int or value <= 0
            for value in allowed_buildings
        )
    ):
        raise ValueError(
            "target_building_ids must be a nonempty JSON list "
            "of positive integers"
        )

    if building_id not in allowed_buildings:
        raise ValueError(
            f"building_id {building_id} is outside the collection "
            f"run's target buildings {allowed_buildings}"
        )

    return building_id

# ----------------------------------------------------------------------
# GET_BUILDING_SCOPE_BY_RUN
# ----------------------------------------------------------------------

def get_building_scope_by_run(source) -> dict[int, str]:
    """Map staging collection-run IDs to their JSON target-building lists."""

    stmt = select(
        staging_runs.c.collection_run_id,
        staging_runs.c.target_building_ids,
    )

    return {
        row["collection_run_id"]: row["target_building_ids"]
        for row in source.execute(stmt).mappings()
    }

# ----------------------------------------------------------------------
# PREPARE_AUCTION_VALUES
# ----------------------------------------------------------------------

def prepare_auction_values(
    row,
    *,
    processed_run_id,
    target_building_ids,
):
    """Validate/normalize and transform one staging auction into processed values."""

    # Values must be a valid string
    text_values = normalize_nonnull_text_fields(
        row,
        ("auction_number",),
    )

    # Parse the timestamp string into datetime object in UTC. 
    reference_time = parse_utc_timestamp(
        row["response_collected_at_utc"], 
        "response_collected_at_utc"
    )
    
    # Validate that the auction is complete using the date 
    # collected as the reference point in time.
    validate_timestamp_range(
        row,
        start_field="opening_date_source",
        end_field="closing_date_source",
        reference_time=reference_time,
    )

    local_timestamps = normalize_henderson_timestamp_fields(
        row,
        (
            "response_collected_at_utc",
            "opening_date_source",
            "closing_date_source",
            "date_launched_source",
        ),
    )

    abandon_date = parse_utc_timestamp(
        row["abandon_date_source"],
        "abandon_date_source",
    ).date()

    # Validate that the auction's abandon date is in the past 
    # relative to the reference time. reference_time is converted
    # to a date in the Henderson timezone for this comparison internally.
    validate_past_calendar_date(
        abandon_date,
        field="abandon_date_source",
        reference_time=reference_time,
    )

    identifiers = validate_nonnull_positive_integers(
        row,
        (
            "auction_id",
            "building_id",
            "location_id",
        ),
    )

    validate_building_scope(
        building_id=identifiers["building_id"],
        target_building_ids=target_building_ids,
    )

    boolean_values = validate_nonnull_boolean_fields(
        row,
        (
            "allow_transfers_source",
            "free_transfers_source",
        ),
    )

    timing_values = validate_nonnull_nonnegative_integers(
        row,
        (
            "stagger_close_seconds",
            "extension_window_seconds",
            "time_extension_seconds",
        ),
    )

    return {
        "auction_id": identifiers["auction_id"],
        "auction_number": text_values["auction_number"],
        "collection_run_id": processed_run_id,

        "response_collected_at_local": local_timestamps[
            "response_collected_at_utc"
        ],
        "scheduled_open_at_local": local_timestamps[
            "opening_date_source"
        ],
        "scheduled_close_at_local": local_timestamps[
            "closing_date_source"
        ],
        "launched_at_local": local_timestamps[
            "date_launched_source"
        ],

        "abandon_date": abandon_date.isoformat(),

        "building_id": identifiers["building_id"],
        "location_id": identifiers["location_id"],

        "allows_transfers": boolean_values["allow_transfers_source"],
        "has_free_transfers": boolean_values["free_transfers_source"],

        # Unpack directly, since the validated timing fields already 
        # have their processed names.
        **timing_values,
    }

# ----------------------------------------------------------------------
# IMPORT_AUCTIONS
# ----------------------------------------------------------------------

def import_auctions(
    source,
    target,
    database_path,
    run_id_map,
    *,
    excluded_auction_ids,
):
    """Read eligible staging auctions and upsert their processed values."""

    source_db = Path(database_path).name
    imported_count = 0

    building_scope_by_run = get_building_scope_by_run(source)

    stmt = (
        select(staging_auctions)
        .where(
            staging_auctions.c.auction_id.not_in(
                excluded_auction_ids
            )
        )
        .order_by(staging_auctions.c.auction_id)
    )

    rows = source.execute(stmt).mappings()

    try:
        for row in rows:
            auction_id = row["auction_id"]
            source_run_id = row["collection_run_id"]

            try:
                if source_run_id not in run_id_map:
                    raise ValueError(
                        "no processed mapping for collection run "
                        f"{source_run_id}"
                    )

                auction_values = prepare_auction_values(
                    row,
                    processed_run_id=run_id_map[source_run_id],
                    target_building_ids=building_scope_by_run[
                        source_run_id
                    ]
                )

            except ValueError as exc:
                raise ValueError(
                    f"{source_db}, auction {auction_id}: {exc}"
                ) from exc

            # Preserve the auction's primary key when updating an existing row.
            update_values = {
                field: value
                for field, value in auction_values.items()
                if field != "auction_id"
            }

            upsert = insert(processed_auctions).values(
                **auction_values
            )

            upsert = upsert.on_conflict_do_update(
                index_elements=[processed_auctions.c.auction_id],
                set_=update_values,
            )

            target.execute(upsert)
            imported_count += 1

    finally:
        # Ensure the cursor is closed to avoid resource leaks.
        rows.close()

    return imported_count

# ----------------------------------------------------------------------
# VERIFY_AUCTION_IMPORT
# ----------------------------------------------------------------------
def verify_auction_import(
    source, 
    target, 
    database_path, 
    *, 
    excluded_auction_ids
):
    source_db = Path(database_path).name

    expected_ids = source.execute(
        select(staging_auctions.c.auction_id)
        .where(
            staging_auctions.c.auction_id.not_in(excluded_auction_ids)
        )
    ).scalars()

    actual_ids = target.execute(
        select(processed_auctions.c.auction_id)
        .join(
            processed_runs,
            processed_auctions.c.collection_run_id
            == processed_runs.c.collection_run_id,
        )
        .where(processed_runs.c.source_db == source_db)
    ).scalars()

    verify_keys_match(
        expected_ids,
        actual_ids,
        context=f"{source_db}: auctions",
    )