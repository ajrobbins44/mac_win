from datetime import date
from pathlib import Path

from config import (
    STAGING_DATABASE_PATHS,
)

STAGING_DATABASES = {
    "month_01": STAGING_DATABASE_PATHS[1],
    "month_02": STAGING_DATABASE_PATHS[2],
    "month_03": STAGING_DATABASE_PATHS[3],
    "month_04": STAGING_DATABASE_PATHS[4],
    "month_05": STAGING_DATABASE_PATHS[5],
    "month_06": STAGING_DATABASE_PATHS[6],
    "month_07": STAGING_DATABASE_PATHS[7],
    "month_08": STAGING_DATABASE_PATHS[8],
}

STAGING_DATABASES_PARTIAL = {
    "month_01": STAGING_DATABASE_PATHS[1],
}

"""
RECOVERY_PILOT_PATH = Path(
    "/Users/AmberRobbins/mac_win/runtime/recovery/pilot/"
    "macbid_staging_01.sqlite"
)

STAGING_DATABASES = {
    **STAGING_DATABASES,
    "month_01": RECOVERY_PILOT_PATH,
}
"""

EXCLUDED_AUCTION_DATES = {
    "macbid_staging_01.sqlite": date(2026, 2, 1),
}

TABLES_TO_AUDIT = (
    "staging_auctions",
    "staging_lot_summaries",
    "staging_lot_details",
    "staging_lot_bid_histories",
    "staging_bid_events",
    "staging_lot_bid_state",
)

TABLES_TO_PROCESS_PARTIAL = (
    "staging_auctions",
)

# Fields shared by staging_lot_summaries and staging_lot_details.
# Excludes lot_id because it is the join key, not a comparison field.
SHARED_LOT_FIELDS = (
    "auction_id",
    "lot_id",
    "lot_number",
    "inventory_id",
    "product_upc",
    "date_created_source",
    "closed_date_source",
    "expected_close_date_source",
    "current_location_id",
    "is_transferable_source",
    "is_shippable_source",
    "is_partial_source",
    "total_bids_source",
    "winning_bid_amount_source",
    "unique_bidders_source",
    "product_name",
    "dimensions_text",
    "retail_price_source",
    "condition_name",
    "category_name",
)

LOT_AUCTION_FIELD_COMPARISONS = (
    {
        "name": "actual_close_vs_auction_close",
        "lot_tables": (
            "staging_lot_summaries",
            "staging_lot_details",
        ),
        "lot_field": "closed_date_source",
        "auction_field": "closing_date_source",
        "comparison_type": "timestamp",
    },
    {
        "name": "expected_close_vs_auction_close",
        "lot_tables": (
            "staging_lot_summaries",
            "staging_lot_details",
        ),
        "lot_field": "expected_close_date_source",
        "auction_field": "closing_date_source",
        "comparison_type": "timestamp",
    },
    {
        "name": "lot_location_vs_auction_location",
        "lot_tables": (
            "staging_lot_summaries",
            "staging_lot_details",
        ),
        "lot_field": "current_location_id",
        "auction_field": "location_id",
        "comparison_type": "equality",
    },
    {
        "name": "lot_type_vs_auction_type",
        "lot_tables": (
            "staging_lot_details",
        ),
        "lot_field": "auction_type_source",
        "auction_field": "auction_type_id",
        "comparison_type": "category_mapping",
    },
)