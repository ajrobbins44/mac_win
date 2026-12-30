# MAC.BID API Endpoint Map

**Last verified:** 2026-12-30
**Base URL:** https://api.macdiscount.com
**Access:** The documented endpoints have been accessed without a user login or personal credentials. Endpoint 5 requires the literal request header `Authorization: anonymous`.

## Purpose

This document describes the API endpoints used to discover auctions and collect data for this project. It explains which identifiers each request requires, what information it returns, and any required headers.

The descriptions reflect observed behavior and are **not official MAC.BID API documentation.** Collection practices, privacy protections, and reviews of site policies are documented separately.

## Observed Behavior Summary

| Category | Observed behavior |
| --- | --- |
| Protocol | HTTPS |
| Response format | JSON |
| Authentication and access | Endpoints 1–4 were accessed without a login, cookie, API key, or authorization header. Endpoint 5 was accessed without a user login or personal credentials, but requires `Authorization: anonymous`. |
| Required request headers | No special application header was required for endpoints 1-4 during initial verification. Endpoint 5 requests without `Authorization: anonymous` produce a `401 Unauthorized` response. |
| Collector identification | Requests will include a project-specific `User-Agent` containing contact information. |
| CORS | `Access-Control-Allow-Origin: *` was observed during initial verification, but CORS settings weren't confirmed for every endpoint. |
| Success status | `200 OK` was observed. |
| Not-found response | `404 Not Found` with `Content-Type: application/json` was observed; an invalid auction lookup returned the JSON string `"Auction not found"`. |
| Rate limits | **Unknown.** A `429 Too Many Requests` response was never observed during initial verification, but this does not establish that no limit exists. |

## Endpoint map

Endpoints 3-5 use identifiers obtained from Endpoint 2 and can be requested independently.

| Endpoint | Starting value | Request used | Value obtained for the next step |
|---|---|---|---|
1 | String `auction_number` | `GET /auctions/{auction_number}?getItems=0` | Numeric `auction_id` and auction metadata |
| 2 | Numeric `auction_id` | `GET /auctions/{auction_id}?pg=…&ppg=…` | Auction metadata and paginated lot records, including numeric `lot_id` and string `lot_number` |
| 3 | String `auction_number` and string `lot_number` | `GET /auction/{auction_number}/lot/{lot_number}` | Detailed metadata for one lot |
| 4 |  Numeric `lot_id` | `GET /auctions/lot/{lot_id}/bid-history` | A bids array containing individual bid-event records for one lot |
| 5 | Numeric `lot_id` | `GET /map-bid/ddb/lot/{lot_id}` with `Authorization: anonymous` | A lot's final reported bid-state, including its launch timestamp, last bid timestamp, and total bids.

## Request examples

**Endpoint 1: Auction lookup** 
`curl "https://api.macdiscount.com/auctions/HEA2602-01-A1?getItems=0"`

Verify that a generated auction number exists, obtain its numeric auction ID, and
collect select auction-level metadata. Selected fields are stored in `staging_auctions`.

**Endpoint 2: Auction lots**
`curl "https://api.macdiscount.com/auctions/71841?pg=1&ppg=100"`

Retrieve auction metadata and a page of lots belonging to a verified auction.
Selected fields are stored in `staging_lot_summaries`.

**Pagination note:** This request returns the first page of up to 100 lots. 
Increment `pg` for each additional request, keeping `ppg=100`, until a successful
response contains less than 100 lots, including an empty page. This marks the
end of the auction's lot listing.

**Endpoint 3: Lot details** 
`curl "https://api.macdiscount.com/auction/HEA2602-01-A1/lot/2054M"`

Retrieve detailed metadata for one lot using its auction number and lot number.
Selected fields are stored in `staging_lot_details`.

**Endpoint 4: Bid history:**
`curl "https://api.macdiscount.com/auctions/lot/49027749/bid-history"`

Retrieve the lot's reported bid history. Each object in the response's `bids`
array is stored in `staging_bid_events`. The collection information and 
total observed bids are stored in `staging_lot_bid_histories`.

**Endpoint 5: Lot bid state**
`curl "https://api.macdiscount.com/map-bid/ddb/lot/47658465" -H "Authorization: anonymous"` 

Retrieve one bid-state snapshot for each closed lot, including its launch timestamp, 
last bid timestamp, and total bids. Selected fields are stored in `staging_lot_bid_state`.