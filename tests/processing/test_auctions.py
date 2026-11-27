from pathlib import Path
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from database.processed_tables import auctions as processed_auctions
from database.staging_tables import (
    collection_runs as staging_runs,
    staging_auctions,
)
from processing.tables.auctions import (
    prepare_auction_values,
    import_auctions,
    verify_auction_import,
)
from processing.tables.collection_runs import import_collection_runs


SOURCE_PATH = Path("macbid_staging_02.sqlite")


@pytest.fixture
def auction_values():
    """Return a fresh auction with historical, valid source timestamps."""
    return {
        "auction_id": 100,
        "auction_number": "HEA2602-01-A1",
        "collection_run_id": 1,
        "response_collected_at_utc": "2026-10-29T22:24:20.553Z",
        "opening_date_source": "2026-01-25T03:00:00.000Z",
        "closing_date_source": "2026-02-01T22:00:00.000Z",
        "date_launched_source": "2026-01-25T21:35:54.000Z",
        "pickup_date_source": "Wednesday (02/04)",
        "abandon_date_source": "2026-02-04T00:00:00.000Z",
        "building_id": 24,
        "location_id": 54,
        "location_name": "Henderson - A",
        "auction_type_id": 1,
        "allow_transfers_source": 1,
        "free_transfers_source": 0,
        "stagger_close_seconds": 7,
        "extension_window_seconds": 120,
        "time_extension_seconds": 120,
    }


@pytest.fixture
def prepared_databases(databases):
    """Populate the source run and obtain its processed ID mapping."""
    staging_engine, processed_engine = databases

    with staging_engine.begin() as source:
        source.execute(
            staging_runs.insert().values(
                collection_run_id=1,
                started_at_utc="2026-10-29T22:24:19.399Z",
                ended_at_utc="2026-10-31T13:35:49.913Z",
                target_start_date="2026-02-01",
                target_end_date="2026-02-28",
                target_building_ids="[24]",
                scraper_version="1.0.0",
                schema_version="1.0.0",
                status="completed",
                status_reason="finished",
            )
        )

    with (
        staging_engine.connect() as source,
        processed_engine.begin() as target,
    ):
        run_id_map = import_collection_runs(source, target, SOURCE_PATH)

    return staging_engine, processed_engine, run_id_map

# ----------------------------------------------------------------------
# TEST_IMPORT_MAPS_FIELDS_AND_CONVERTS_TIMESTAMPS
# ----------------------------------------------------------------------

def test_import_maps_fields_and_converts_timestamps(
    prepared_databases,
    auction_values,
):
    """Check the stored values, including local date rollover and provenance."""
    staging_engine, processed_engine, run_id_map = prepared_databases

    with staging_engine.begin() as source:
        source.execute(staging_auctions.insert().values(**auction_values))

    with (
        staging_engine.connect() as source,
        processed_engine.begin() as target,
    ):
        count = import_auctions(
            source,
            target,
            SOURCE_PATH,
            run_id_map,
            excluded_auction_ids=set(),
        )
        verify_auction_import(
            source,
            target,
            SOURCE_PATH,
            excluded_auction_ids=set(),
        )

    with processed_engine.connect() as target:
        saved = target.execute(
            select(processed_auctions)
        ).mappings().one()

    assert count == 1
    assert saved["auction_id"] == 100
    assert saved["auction_number"] == "HEA2602-01-A1"
    assert saved["collection_run_id"] == run_id_map[1]
    assert saved["response_collected_at_utc"] == (
        auction_values["response_collected_at_utc"]
    )

    # UTC-to-Henderson conversion moves the opening to the previous day.
    assert saved["scheduled_open_at_local"] == (
        "2026-01-24T19:00:00.000-08:00"
    )
    assert saved["scheduled_close_at_local"] == (
        "2026-02-01T14:00:00.000-08:00"
    )
    assert saved["launched_at_local"] == (
        "2026-01-25T13:35:54.000-08:00"
    )

    # Preserve the converted source deadline without imposing a pickup window.
    assert saved["pickup_deadline_at_local"] == (
        "2026-02-03T16:00:00.000-08:00"
    )
    assert saved["building_id"] == 24
    assert saved["location_id"] == 54
    assert saved["auction_type_id"] == 1
    assert saved["allows_transfers"] == 1
    assert saved["has_free_transfers"] == 0
    assert saved["stagger_close_seconds"] == 7
    assert saved["extension_window_seconds"] == 120
    assert saved["time_extension_seconds"] == 120

    # Reading again confirms processing left the source value intact.
    with staging_engine.connect() as source:
        source_deadline = source.execute(
            select(staging_auctions.c.abandon_date_source)
        ).scalar_one()

    assert source_deadline == auction_values["abandon_date_source"]

# ----------------------------------------------------------------------
# TEST_EXCLUDED_AUCTION_IS_NOT_IMPORTED
# ----------------------------------------------------------------------

def test_excluded_auction_is_not_imported(
    prepared_databases,
    auction_values,
):
    """Import only the eligible auction and verify the filtered coverage."""
    staging_engine, processed_engine, run_id_map = prepared_databases

    excluded = {
        **auction_values,
        "auction_id": 101,
        "auction_number": "HEA2602-02-A1",
    }

    with staging_engine.begin() as source:
        source.execute(
            staging_auctions.insert(),
            [auction_values, excluded],
        )

    with (
        staging_engine.connect() as source,
        processed_engine.begin() as target,
    ):
        count = import_auctions(
            source,
            target,
            SOURCE_PATH,
            run_id_map,
            excluded_auction_ids={101},
        )
        verify_auction_import(
            source,
            target,
            SOURCE_PATH,
            excluded_auction_ids={101},
        )

    with processed_engine.connect() as target:
        saved_ids = target.execute(
            select(processed_auctions.c.auction_id)
        ).scalars().all()

    assert count == 1
    assert saved_ids == [100]

# ----------------------------------------------------------------------
# TEST_REIMPORT_UPDATES_EXISTING_AUCTION
# ----------------------------------------------------------------------

def test_reimport_updates_existing_auction(
    prepared_databases,
    auction_values,
):
    """Refresh an existing auction without inserting another row."""
    staging_engine, processed_engine, run_id_map = prepared_databases

    with staging_engine.begin() as source:
        source.execute(staging_auctions.insert().values(**auction_values))

    with (
        staging_engine.connect() as source,
        processed_engine.begin() as target,
    ):
        import_auctions(
            source,
            target,
            SOURCE_PATH,
            run_id_map,
            excluded_auction_ids=set(),
        )

    with staging_engine.begin() as source:
        source.execute(
            staging_auctions.update()
            .where(staging_auctions.c.auction_id == 100)
            .values(location_id=80, location_name="Henderson - B")
        )

    with (
        staging_engine.connect() as source,
        processed_engine.begin() as target,
    ):
        import_auctions(
            source,
            target,
            SOURCE_PATH,
            run_id_map,
            excluded_auction_ids=set(),
        )

    with processed_engine.connect() as target:
        # one() also catches accidental duplicate inserts.
        saved = target.execute(
            select(processed_auctions)
        ).mappings().one()

    assert saved["auction_id"] == 100
    assert saved["location_id"] == 80
    assert saved["collection_run_id"] == run_id_map[1]

# ----------------------------------------------------------------------
# TEST_PREPARATION_REJECTS_INVALID_FIELDS
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "field, invalid_value",
    [
        ("auction_number", "   "),
        ("auction_number", None),

        ("auction_id", 0),
        ("building_id", 0),
        ("location_id", -1),
        ("auction_type_id", 0),

        ("allow_transfers_source", 2),
        ("allow_transfers_source", None),
        ("allow_transfers_source", "1"),
        ("free_transfers_source", -1),

        ("stagger_close_seconds", -1),
        ("extension_window_seconds", 1.5),
        ("time_extension_seconds", True),

        ("opening_date_source", "invalid timestamp"),
        ("closing_date_source", "invalid timestamp"),
        ("date_launched_source", "invalid timestamp"),
        ("abandon_date_source", "invalid timestamp"),
        ("response_collected_at_utc", "invalid timestamp"),
    ],
)

def test_preparation_rejects_invalid_fields(
    auction_values,
    field,
    invalid_value,
):
    """Reject invalid source values before attempting database insertion."""

    auction_values[field] = invalid_value

    with pytest.raises(ValueError, match=field):
        prepare_auction_values(
            auction_values,
            processed_run_id=10,
            target_building_ids="[24]",
            reference_time=datetime(
                2026, 11, 1, tzinfo=timezone.utc
            ),
        )

# ----------------------------------------------------------------------
# TEST_PREPARATION_TRIMS_AUCTION_NUMBER
# ----------------------------------------------------------------------

def test_preparation_trims_auction_number(auction_values):
    """Trim the processed number without modifying the source dictionary."""

    auction_values["auction_number"] = "  HEA2602-01-A1  "

    prepared = prepare_auction_values(
        auction_values,
        processed_run_id=10,
        target_building_ids="[24]",
        reference_time=datetime(
            2026, 11, 1, tzinfo=timezone.utc
        ),
    )

    assert prepared["auction_number"] == "HEA2602-01-A1"
    assert auction_values["auction_number"] == "  HEA2602-01-A1  "


# ----------------------------------------------------------------------
# TEST_PREPARATION_ACCEPTS_ZERO_TIMING_VALUES
# ----------------------------------------------------------------------

def test_preparation_accepts_zero_timing_values(auction_values):
    """Timing rules allow zero; they do not require today's constants."""

    timing_fields = (
        "stagger_close_seconds",
        "extension_window_seconds",
        "time_extension_seconds",
    )

    for field in timing_fields:
        auction_values[field] = 0

    prepared = prepare_auction_values(
        auction_values,
        processed_run_id=10,
        target_building_ids="[24]",
        reference_time=datetime(
            2026, 11, 1, tzinfo=timezone.utc
        ),
    )

    for field in timing_fields:
        assert prepared[field] == 0


# ----------------------------------------------------------------------
# TEST_PREPARATION_REJECTS_BUILDING_OUTSIDE_RUN_SCOPE
# ----------------------------------------------------------------------

def test_preparation_rejects_building_outside_run_scope(
    auction_values,
):
    """A valid building ID must also belong to the run's target list."""

    auction_values["building_id"] = 27

    with pytest.raises(ValueError, match="outside"):
        prepare_auction_values(
            auction_values,
            processed_run_id=10,
            target_building_ids="[24]",
            reference_time=datetime(
                2026, 11, 1, tzinfo=timezone.utc
            ),
        )


# ----------------------------------------------------------------------
# TEST_PREPARATION_VALIDATES_SCHEDULE
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "opening, closing, expected_error",
    [
        (
            "2026-02-02T03:00:00.000Z",
            "2026-02-01T22:00:00.000Z",
            "closing_date_source precedes opening_date_source",
        ),
        (
            "2026-11-02T03:00:00.000Z",
            "2026-11-03T22:00:00.000Z",
            "opening_date_source must be before",
        ),
        (
            "2026-01-25T03:00:00.000Z",
            "2026-11-01T00:00:00.000Z",
            "closing_date_source must be before",
        ),
    ],
)
def test_preparation_validates_schedule(
    auction_values,
    opening,
    closing,
    expected_error,
):
    """Check reversed dates, future opening, and closing at the cutoff."""

    auction_values.update(
        opening_date_source=opening,
        closing_date_source=closing,
    )

    with pytest.raises(ValueError, match=expected_error):
        prepare_auction_values(
            auction_values,
            processed_run_id=10,
            target_building_ids="[24]",
            reference_time=datetime(
                2026, 11, 1, tzinfo=timezone.utc
            ),
        )


# ----------------------------------------------------------------------
# TEST_PREPARATION_USES_SUMMER_OFFSET
# ----------------------------------------------------------------------

def test_preparation_uses_summer_offset(auction_values):
    """Use Henderson daylight-saving time for summer timestamps."""

    auction_values.update(
        opening_date_source="2026-06-01T03:00:00.000Z",
        closing_date_source="2026-06-08T22:00:00.000Z",
        date_launched_source="2026-06-01T21:35:54.000Z",
        abandon_date_source="2026-06-11T00:00:00.000Z",
    )

    prepared = prepare_auction_values(
        auction_values,
        processed_run_id=10,
        target_building_ids="[24]",
        reference_time=datetime(
            2026, 11, 1, tzinfo=timezone.utc
        ),
    )

    assert prepared["scheduled_open_at_local"] == (
        "2026-05-31T20:00:00.000-07:00"
    )
    assert prepared["scheduled_close_at_local"] == (
        "2026-06-08T15:00:00.000-07:00"
    )
    assert prepared["launched_at_local"] == (
        "2026-06-01T14:35:54.000-07:00"
    )
    assert prepared["pickup_deadline_at_local"] == (
        "2026-06-10T17:00:00.000-07:00"
    )
# ----------------------------------------------------------------------
# TEST_MISSING_RUN_MAPPING_PREVENTS_IMPORT
# ----------------------------------------------------------------------

def test_missing_run_mapping_prevents_import(
    prepared_databases,
    auction_values,
):
    """Reject an auction when its staging run has no processed ID mapping."""
    staging_engine, processed_engine, _ = prepared_databases

    with staging_engine.begin() as source:
        source.execute(staging_auctions.insert().values(**auction_values))

    with pytest.raises(ValueError, match="no processed mapping"):
        with (
            staging_engine.connect() as source,
            processed_engine.begin() as target,
        ):
            import_auctions(
                source,
                target,
                SOURCE_PATH,
                {},
                excluded_auction_ids=set(),
            )

# ----------------------------------------------------------------------
# TEST_VERIFICATION_DETECTS_MISSING_AUCTION
# ----------------------------------------------------------------------

def test_verification_detects_missing_auction(
    prepared_databases,
    auction_values,
):
    """Detect a source auction that has not reached processed."""
    staging_engine, processed_engine, _ = prepared_databases

    with staging_engine.begin() as source:
        source.execute(staging_auctions.insert().values(**auction_values))

    with pytest.raises(ValueError, match="1 missing"):
        with (
            staging_engine.connect() as source,
            processed_engine.begin() as target,
        ):
            verify_auction_import(
                source,
                target,
                SOURCE_PATH,
                excluded_auction_ids=set(),
            )