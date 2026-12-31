import json
from datetime import datetime, timedelta

import pytest
from scrapy.http import TextResponse

from macbid_scraper.items import LotBidStateItem
from macbid_scraper.spiders.macbid_bid_state_backfill import (
    MacbidBidStateBackfillSpider,
)


LOT_ID = 46191814
LAUNCH = "2026-01-13T02:35:33.598Z"
LAST_BID = "2026-01-15T22:53:49.110Z"
END = "2026-01-15T22:54:49.204Z"

# ---------------------------------------------------------
# MAKE_RESPONSE
# ---------------------------------------------------------

def make_response(payload):
    """Build a fake JSON response for testing purposes 
    without making an actual HTTP request.
    """

    return TextResponse(
        url=f"https://api.macdiscount.com/map-bid/ddb/lot/{LOT_ID}",
        status=200,
        body=json.dumps(payload).encode("utf-8"),
        encoding="utf-8",
    )

# ---------------------------------------------------------
# TEST_PARSE_LOT_BID_STATE_MAPS_ALL_FIELDS
# ---------------------------------------------------------

def test_parse_lot_bid_state_maps_all_fields(make_json_response):
    spider = MacbidBidStateBackfillSpider()

    # Receive a fake JSON response with all expected fields populated.
    response = make_json_response(
        url=f"https://api.macdiscount.com/map-bid/ddb/lot/{LOT_ID}",
        payload={
            "lot_id": LOT_ID,
            "date_launched": LAUNCH,
            "last_bid_time": LAST_BID,
            "end_time": END,
            "watchers_count": 13,
            "winning_bid_id": "INSTANT_WIN",
        },
    )

    # Fails if the parse callback yields no items or more than one item.
    [item] = list(
        # Expected lot ID is deliberately passed to the parser to ensure it 
        # matches the response lot ID.
        spider.parse_lot_bid_state(response, expected_lot_id=LOT_ID)
    )

    assert isinstance(item, LotBidStateItem)

    stored_fields = dict(item)

    # Use pop to remove the "response_collected_at_utc" field from 
    # a copy of the stored fields.
    collected_at = stored_fields.pop("response_collected_at_utc")

    assert stored_fields == {
        "lot_id": LOT_ID,
        "date_launched_source": LAUNCH,
        "last_bid_time_source": LAST_BID,
        "lot_end_time_source": END,
        "watchers_count_source": 13,

        # "is_instant_win" is derived from the "winning_bid_id" field
        # and is set to 1 if set to "INSTANT_WIN" in the response.
        "is_instant_win": 1,
    }

    parsed_collected_at = datetime.fromisoformat(collected_at)
    assert parsed_collected_at.utcoffset() == timedelta(0)
    assert collected_at.endswith("Z")

# ---------------------------------------------------------
# TEST_PARSE_LOT_BID_STATE_ACCEPTS_MISSING_OPTIONAL_FIELDS
# ---------------------------------------------------------

def test_parse_lot_bid_state_accepts_missing_optional_fields(make_json_response):
    spider = MacbidBidStateBackfillSpider()

    response = make_json_response(
    url=f"https://api.macdiscount.com/map-bid/ddb/lot/{LOT_ID}",
    payload={"lot_id": LOT_ID, "date_launched": LAUNCH},
)

    [item] = list(
        spider.parse_lot_bid_state(response, expected_lot_id=LOT_ID)
    )

    assert item["date_launched_source"] == LAUNCH
    assert item["last_bid_time_source"] is None
    assert item["lot_end_time_source"] is None
    assert item["watchers_count_source"] is None
    assert item["is_instant_win"] is None

# ---------------------------------------------------------
# TEST_PARSE_LOT_BID_STATE_KEEPS_ROW_WITHOUT_USABLE_LAUNCH
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "launch_fields",
    [
        {},
        {"date_launched": ""},
        {"date_launched": "not a timestamp"},
    ],
    ids=["missing-launch", "blank-launch", "invalid-launch"],
)
def test_parse_lot_bid_state_keeps_row_without_usable_launch(
    launch_fields, 
    make_json_response
):
    spider = MacbidBidStateBackfillSpider()

    response = make_json_response(
        url=f"https://api.macdiscount.com/map-bid/ddb/lot/{LOT_ID}",
        payload={"lot_id": LOT_ID, "watchers_count": 13, **launch_fields},
    )

    [item] = list(
        spider.parse_lot_bid_state(response, expected_lot_id=LOT_ID)
    )

    assert item["lot_id"] == LOT_ID
    assert item["date_launched_source"] is None
    assert item["watchers_count_source"] == 13