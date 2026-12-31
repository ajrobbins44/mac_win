import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

from scrapy.http import Request, TextResponse

from macbid_scraper.items import AuctionRecordItem


AUCTION_ID = 71841
AUCTION_NUMBER = "HEA2602-01-A1"
OPENING_DATE = "2026-01-23T03:00:00.000Z"

# ---------------------------------------------------------
# MAKE_CANDIDATE
# ---------------------------------------------------------

def make_candidate():
    return {
        "auction_number": AUCTION_NUMBER,
        "candidate_close_date": "2026-02-01",
        "prefix": "HEA",
        "suffix": "A1",
    }

# ---------------------------------------------------------
# TEST_AUCTION_LOOKUP_YIELDS_RECORD_AND_FIRST_LOT_PAGE
# ---------------------------------------------------------

def test_auction_lookup_yields_record_and_first_lot_page(
    historical_spider, 
    make_json_response
):
    spider = historical_spider
    spider.start_date = date(2026, 2, 1)
    spider.end_date = date(2026, 2, 1)
    spider.target_building_ids = {24}

    response = make_json_response(
        url=f"https://api.macdiscount.com/auctions/{AUCTION_NUMBER}?getItems=0",
        status=200,
        payload={
            "id": AUCTION_ID,
            "auction_number": AUCTION_NUMBER,
            "opening_date": OPENING_DATE,
            "closing_date": "2026-02-01T22:00:00.000Z",
            "building_id": 24,
            "location_id": 54,
            "location_name": "Henderson - A",
            "is_open": 0,
            "items": [],
        },
    )

    results = list(spider.parse_candidate(response, candidate=make_candidate()))

    assert len(results) == 2
    auction, follow_up = results

    assert isinstance(auction, AuctionRecordItem)
    assert auction["auction_id"] == AUCTION_ID
    assert auction["auction_number"] == AUCTION_NUMBER
    assert auction["opening_date_source"] == OPENING_DATE

    assert isinstance(follow_up, Request)
    url = urlsplit(follow_up.url)
    assert url.path == f"/auctions/{AUCTION_ID}"
    assert parse_qs(url.query)["pg"] == ["1"]
    assert follow_up.callback == spider.parse_auction_page

# ---------------------------------------------------------
# TEST_AUCTION_LOOKUP_IGNORES_NOT_FOUND_CANDIDATE
# ---------------------------------------------------------

def test_auction_lookup_ignores_not_found_candidate(
    historical_spider,
    make_json_response,
):
    response = make_json_response(
        url=f"https://api.macdiscount.com/auctions/{AUCTION_NUMBER}?getItems=0",
        status=404,
        payload={"message": "Not found"},
    )

    results = list(
        historical_spider.parse_candidate(response, candidate=make_candidate())
    )

    assert results == []