import pytest
from sqlalchemy import func, select
from datetime import date

from database.connection import (
    create_staging_engine,
)
from database.staging_tables import (
    collection_runs,
    staging_auctions,
    staging_bid_events,
    staging_lot_bid_histories,
    staging_lot_details,
    staging_lot_summaries,
    staging_lot_bid_state,
)

from macbid_scraper.items import (
    AuctionRecordItem,
    LotBidHistoryItem,
    LotDetailItem,
    LotSummaryItem,
    BidEventItem,
    LotBidStateItem,
)
from macbid_scraper.pipelines import (
    StagingSQLitePipeline,
)
from database.staging_tables import metadata


def count_rows(connection, table) -> int:

    statement = (
        select(func.count())
        .select_from(table)
    )

    result = connection.scalar(statement)
    if result is None:
        raise RuntimeError(f"Failed to count rows in table {table.name}")

    return int(result)

import pytest


@pytest.fixture
def february_items():
    """Return staging Items for the February test auction."""

    collected_at = "2026-10-23T20:00:00.000Z"

    return {
        "start_date": date(2026, 2, 1),
        "end_date": date(2026, 2, 2),
        "auctions": [
            AuctionRecordItem(
                response_collected_at_utc=collected_at,
                auction_id=71841,
                auction_number="HEA2602-01-A1",
                opening_date_source="2026-01-23T03:00:00.000Z",
                closing_date_source="2026-02-01T22:00:00.000Z",
                pickup_date_source="Wednesday (02/04)",
                abandon_date_source="2026-02-04T05:00:00.000Z",
                date_launched_source="2026-01-23T21:35:58.000Z",
                location_id=54,
                building_id=24,
                location_name="Henderson - A",
                auction_type_id=1,
                allow_transfers_source=1,
                free_transfers_source=0,
                online_only_source=0,
                members_only_source=0,
                non_taxable_source=0,
                immediate_settle_source=0,
                stagger_close_seconds=7,
                extension_window_seconds=120,
                time_extension_seconds=120,
                lot_fee_override_source=3,
                buyers_premium_override_source=None,
                total_lots_source=None,
            ),
        ],
        "summaries": [
            LotSummaryItem(
                response_collected_at_utc=collected_at,
                lot_id=49027749,
                auction_id=71841,
                lot_number="2054M",
                inventory_id=66692769,
                product_upc="B0CQRKWS2R",
                date_created_source="2026-01-21T14:49:16.000Z",
                closed_date_source="2026-02-02T00:23:38.000Z",
                expected_close_date_source=(
                    "2026-02-02T00:23:38.000Z"
                ),
                current_location_id=54,
                is_transferable_source=1,
                is_shippable_source=0,
                is_partial_source=0,
                total_bids_source=6,
                winning_bid_amount_source=5,
                unique_bidders_source=4,
                product_name="Rose Home Fashion Area Rug",
                dimensions_text="8X10",
                quantity_source=0,
                is_pallet_source=0,
                retail_price_source=104.99,
                condition_name="OPEN BOX",
                category_name="Rugs",
            ),
        ],
        "details": [
            LotDetailItem(
                response_collected_at_utc=collected_at,
                lot_id=49027749,
                auction_id=71841,
                lot_number="2054M",
                product_id=17565454,
                auction_type_source="standard",
                instant_win_price_source=84,
                buyers_assurance_cost_source=7,
                product_model=None,
                size_text=None,
                box_count_source=1,
                is_tested_source=0,
                lot_status_source="PICKED UP",
                description_source=(
                    "Test fixture description for an area rug."
                ),
                update_text_source=None,
                partial_note_source="",
                tested_note_source="",
                damaged_note_source="",
                has_primary_image=1,
                detail_image_count=2,
                total_observed_image_count=3,
                inventory_id=66692769,
                product_upc="B0CQRKWS2R",
                date_created_source="2026-01-21T14:49:16.000Z",
                closed_date_source="2026-02-02T00:23:38.000Z",
                expected_close_date_source=(
                    "2026-02-02T00:23:38.000Z"
                ),
                current_location_id=54,
                is_transferable_source=1,
                is_shippable_source=0,
                is_partial_source=0,
                total_bids_source=6,
                winning_bid_amount_source=5,
                unique_bidders_source=4,
                product_name="Rose Home Fashion Area Rug",
                dimensions_text="8X10",
                retail_price_source=104.99,
                condition_name="OPEN BOX",
                category_name="Rugs",
            ),
        ],
        "histories": [
            LotBidHistoryItem(
                response_collected_at_utc=collected_at,
                lot_id=49027749,
                observed_bid_record_count=1,
            ),
        ],
        "bids": [
            BidEventItem(
                response_collected_at_utc=collected_at,
                bid_key="49027749:1",
                lot_id=49027749,
                bid_sequence=1,
                bid_amount_source=5,
                displayed_bid_source=5,
                bid_time_source="2026-02-02T05:21:27.602Z",
                lot_end_time_source="2026-02-02T05:23:38.000Z",
                is_matched_proxy=0,
                bid_type="manual",
                total_unique_bidder_count=1,
            ),
        ],
        "bid_states": [
            LotBidStateItem(
                lot_id=49027749,
                response_collected_at_utc=collected_at,
                date_launched_source="2026-01-24T02:35:36.536Z",
                last_bid_time_source="2026-02-02T05:22:43.332Z",
                lot_end_time_source="2026-02-02T05:23:38.000Z",
                watchers_count_source=8,
                is_instant_win=0,
            ),
        ],
    }


@pytest.fixture
def september_items():
    """Return staging Items for the September test auction."""

    collected_at = "2026-10-23T20:00:00.000Z"

    return {
        "start_date": date(2026, 9, 1),
        "end_date": date(2026, 9, 1),
        "auctions": [
            AuctionRecordItem(
                response_collected_at_utc=collected_at,
                auction_id=92473,
                auction_number="HEA2609-01-A2",
                opening_date_source="2026-08-28T03:00:00.000Z",
                closing_date_source="2026-09-01T22:00:00.000Z",
                pickup_date_source="Friday (09/04)",
                abandon_date_source="2026-09-04T00:00:00.000Z",
                date_launched_source="2026-08-28T20:35:30.000Z",
                location_id=54,
                building_id=24,
                location_name="Henderson - A",
                auction_type_id=1,
                allow_transfers_source=1,
                free_transfers_source=1,
                online_only_source=0,
                members_only_source=0,
                non_taxable_source=0,
                immediate_settle_source=0,
                stagger_close_seconds=7,
                extension_window_seconds=120,
                time_extension_seconds=120,
                lot_fee_override_source=3,
                buyers_premium_override_source=None,
                total_lots_source=None,
            ),
        ],
        "summaries": [
            LotSummaryItem(
                response_collected_at_utc=collected_at,
                lot_id=62499568,
                auction_id=92473,
                lot_number="5021F",
                inventory_id=85860806,
                product_upc="B0FG782TFG",
                date_created_source="2026-08-19T18:46:40.000Z",
                closed_date_source="2026-09-01T21:57:39.000Z",
                expected_close_date_source=(
                    "2026-09-01T22:57:39.000Z"
                ),
                current_location_id=54,
                is_transferable_source=1,
                is_shippable_source=0,
                is_partial_source=0,
                total_bids_source=2,
                winning_bid_amount_source=2,
                unique_bidders_source=2,
                product_name="Jivifao Kids Gymnastics Bar",
                dimensions_text="\u200e41 x 14.5 x 7 inches",
                quantity_source=0,
                is_pallet_source=0,
                shipping_height_source=None,
                shipping_width_source=None,
                shipping_length_source=None,
                shipping_weight_source=None,
                case_packed_qty_source=None,
                retail_price_source=139.99,
                condition_name="LIKE NEW",
    
                # Endpoint 2 returned a null category.
                category_name=None,
            ),
        ],
        "details": [
            LotDetailItem(
                response_collected_at_utc=collected_at,
                lot_id=62499568,
                auction_id=92473,
                lot_number="5021F",
                product_id=46823419,
                auction_type_source="standard",
                instant_win_price_source=29,
                buyers_assurance_cost_source=7,
                product_model=None,
                size_text=None,
                box_count_source=1,
                is_tested_source=0,
                lot_status_source="PICKED UP",
                description_source=(
                    "Test fixture description for a gymnastics bar."
                ),
                update_text_source=None,
                partial_note_source="",
                tested_note_source="",
                damaged_note_source="",
                has_primary_image=1,
                detail_image_count=0,
                total_observed_image_count=1,
                inventory_id=85860806,
                product_upc="B0FG782TFG",
                date_created_source="2026-08-19T18:46:40.000Z",
                closed_date_source="2026-09-01T21:57:39.000Z",
                expected_close_date_source=(
                    "2026-09-01T22:57:39.000Z"
                ),
                current_location_id=54,
                is_transferable_source=1,
                is_shippable_source=0,
                is_partial_source=0,
                total_bids_source=2,
                winning_bid_amount_source=2,
                unique_bidders_source=2,
                product_name="Jivifao Kids Gymnastics Bar",
                dimensions_text="\u200e41 x 14.5 x 7 inches",
                retail_price_source=139.99,
                condition_name="LIKE NEW",
    
                # Endpoint 3 supplied a category even though
                # Endpoint 2 returned null.
                category_name="Sports & Outdoors",
            ),
        ],
        "histories": [
            LotBidHistoryItem(
                response_collected_at_utc=collected_at,
                lot_id=62499568,
                observed_bid_record_count=2,
            ),
        ],
        "bids": [
            BidEventItem(
                response_collected_at_utc=collected_at,
                bid_key="62499568:1",
                lot_id=62499568,
                bid_sequence=1,
                bid_amount_source=1,
                displayed_bid_source=1,
                bid_time_source="2026-09-02T02:26:15.752Z",
                lot_end_time_source="2026-09-02T02:57:39.000Z",
                is_matched_proxy=0,
                bid_type="manual",
                total_unique_bidder_count=1,
            ),
            BidEventItem(
                response_collected_at_utc=collected_at,
                bid_key="62499568:2",
                lot_id=62499568,
                bid_sequence=2,
                bid_amount_source=2,
                displayed_bid_source=2,
                bid_time_source="2026-09-02T02:52:31.515Z",
                lot_end_time_source="2026-09-02T02:57:39.000Z",
                is_matched_proxy=0,
                bid_type="manual",
                total_unique_bidder_count=2,
            ),
        ],
        "bid_states": [
            LotBidStateItem(
                lot_id=62499568,
                response_collected_at_utc=collected_at,
                date_launched_source="2026-08-29T01:35:01.132Z",
                last_bid_time_source="2026-09-02T02:52:31.515Z",
                lot_end_time_source="2026-09-02T02:57:39.000Z",
                watchers_count_source=4,
                is_instant_win=0,
            ),
        ],
    }

@pytest.mark.parametrize(
    "month, fixture_name",
    [
        (2, "february_items"),
        (9, "september_items"),
    ],
    ids=["february", "september"],
)

def test_staging_pipeline_stores_each_item_type(
    tmp_path,
    pipeline_spider,
    request,
    month,
    fixture_name,
):
    """Confirm each Item type is stored in its monthly staging database."""

    # Retrieve the test Items and collection dates.
    monthly_items = request.getfixturevalue(fixture_name)

    # Configure the spider's collection window.
    spider = pipeline_spider
    spider.start_date = monthly_items["start_date"]
    spider.end_date = monthly_items["end_date"]

    # Determine the target database month.
    month = spider.start_date.month
    
    # Create a separate temporary database for this test case.
    db_path = (
        tmp_path / f"test_staging_{month:02d}.sqlite"
    )

    # Initialize the database using your staging schema.
    initialization_engine = create_staging_engine(db_path)

    try:
        metadata.create_all(initialization_engine)
    finally:
        initialization_engine.dispose()

    # Configure the pipeline for the selected month.
    pipeline = StagingSQLitePipeline(
        database_paths={month: db_path},
        scraper_version="test",
        schema_version="test",
    )

    # Set the spider's date range before opening the pipeline.
    spider = pipeline_spider

    spider.start_date = date(2026, month, 1)
    spider.end_date = date(2026, month, 1)

    pipeline.open_spider(spider)

    collected_at = "2026-10-23T20:00:00.000Z"

    fixture_data = request.getfixturevalue(fixture_name)
    auction_items = fixture_data["auctions"]
    summary_items = fixture_data["summaries"]
    detail_items = fixture_data["details"]
    history_items = fixture_data["histories"]
    bid_items = fixture_data["bids"]
    bid_state_items = fixture_data["bid_states"]

    # Flatten the monthly fixture into processing order.
    items = [
        *monthly_items["auctions"],
        *monthly_items["summaries"],
        *monthly_items["details"],
        *monthly_items["histories"],
        *monthly_items["bids"],
        *monthly_items["bid_states"],
    ]

    # Process every Item twice. The second pass simulates duplicate
    # Scrapy output and tests ON CONFLICT DO NOTHING.
    for _ in range(2):
        for item in items:
            returned_item = pipeline.process_item(item, spider)

            assert returned_item is item

    # Mark test collection run completed and release its engine
    pipeline.on_close_spider(
        spider=spider,
        reason="finished",
    )

    # Verify the stored records.
    verification_engine = create_staging_engine(db_path)

    try:
        with verification_engine.connect() as connection:

            # There should be exactly one collection run.
            run = connection.execute(
                select(collection_runs)
            ).mappings().one()

            assert run["status"] == "completed"
            run_id = run["collection_run_id"]

            # Each entry identifies a fixture list, its table,
            # and the primary key used to match items to stored rows.
            table_checks = (
                ("auctions", staging_auctions, "auction_id"),
                ("summaries", staging_lot_summaries, "lot_id"),
                ("details", staging_lot_details, "lot_id"),
                ("histories", staging_lot_bid_histories, "lot_id"),
                ("bids", staging_bid_events, "bid_key"),
                ("bid_states", staging_lot_bid_state, "lot_id"),
            )

            # These fields arrive as numbers but are stored as TEXT.
            numeric_fields_stored_as_text = {
                ("auctions", "lot_fee_override_source"),
                ("summaries", "winning_bid_amount_source"),
                ("summaries", "retail_price_source"),
                ("details", "instant_win_price_source"),
                ("details", "buyers_assurance_cost_source"),
                ("details", "winning_bid_amount_source"),
                ("details", "retail_price_source"),
            }

            for fixture_key, table, key_field in table_checks:
                expected_items = monthly_items[fixture_key]
                stored_rows = connection.execute(
                    select(table)
                ).mappings().all()

                # Each fixture item was processed twice, but should
                # have produced only one row.
                assert len(stored_rows) == len(expected_items), table.name

                stored_by_key = {
                    row[key_field]: row for row in stored_rows
                }
                expected_keys = {item[key_field] for item in expected_items}
                assert set(stored_by_key) == expected_keys, table.name

                for item in expected_items:
                    key = item[key_field]
                    stored = stored_by_key[key]

                    # The pipeline assigns the run ID, not the fixture.
                    assert stored["collection_run_id"] == run_id, (
                        table.name, key, "collection_run_id"
                    )

                    for field, item_value in item.items():
                        if field == "collection_run_id":
                            continue

                        expected_value = item_value
                        if (
                            (fixture_key, field) in numeric_fields_stored_as_text
                            and type(item_value) in (int, float)
                        ):
                            expected_value = str(item_value)

                        assert field in stored, (table.name, key, field)
                        assert stored[field] == expected_value, (
                            f"{table.name}[{key!r}].{field}: "
                            f"expected {expected_value!r}, "
                            f"got {stored[field]!r}"
                        )

    finally:
        verification_engine.dispose()


def test_staging_pipeline_stores_lot_bid_state(tmp_path, pipeline_spider):
    """Test that the staging pipeline correctly stores a lot bid state item in the database. 
    The lot bid state item is a late addition to the staging pipeline, so this test is ensures
    that it is correctly stored in the database while separate from other staging tables.
    """

    db_path = tmp_path / "staging_test.sqlite"
    engine = create_staging_engine(db_path)

    # Create just the two tables this test needs.
    try:
        collection_runs.metadata.create_all(
            engine,
            tables=[collection_runs, staging_lot_bid_state],
        )
    finally:
        engine.dispose()

    pipeline = StagingSQLitePipeline(
        database_paths={pipeline_spider.start_date.month: db_path},
        scraper_version="test",
        schema_version="test",
    )
    pipeline.open_spider(pipeline_spider)

    item = LotBidStateItem(
        lot_id=46191814,
        response_collected_at_utc="2026-12-18T19:00:00.000Z",
        date_launched_source="2026-01-13T02:35:33.598Z",
        watchers_count_source=13,
        is_instant_win=0,
    )

    try:
        assert pipeline.process_item(item, pipeline_spider) is item

        with pipeline.require_engine().connect() as conn:
            row = conn.execute(
                select(staging_lot_bid_state)
            ).mappings().one()

        assert row["lot_id"] == 46191814
        assert row["date_launched_source"] == "2026-01-13T02:35:33.598Z"
        assert row["collection_run_id"] == pipeline.require_collection_run_id()
        assert row["watchers_count_source"] == 13
        assert row["is_instant_win"] == 0
        assert row["last_bid_time_source"] is None
    finally:
        pipeline.on_close_spider(pipeline_spider, reason="finished")