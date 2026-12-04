# Data Dictionary

**Last Updated:** December 01, 2026
**Status:** Initial post-collection schema planning
**Schema Version:** 0.1

## Purpose

This data dictionary documents the fields currently expected to be retained in the project’s SQLite database. It records each field’s intended name, SQLite storage type, whether it's a derived or original field, nullability, constraints, and analytical meaning.

The [data field inventory](../compliance/data-field-inventory.md) documents all fields observed in the source responses, including fields that will not be retained. This data dictionary is limited to fields currently planned for storage.

## A work in progress

This document doesn't represent the final database schema at this time. The current definitions are based on API response samples and preliminary research findings.

The tables may therefore be expanded, reorganized, or revised over the next several weeks.

## Conventions

### SQLite storage data types

Data recovered from the API is initially decoded into Python objects. When the data is inserted into SQLite, the `sqlite3` module automatically binds supported Python data types to SQLite storage classes. For example, Python integers are stored as INTEGER, strings as TEXT, floats as REAL, byte data as BLOB, and None as NULL.

SQLite does not have storage classes that map directly to other Python data types - including booleans, dates, datetimes, and fixed-precision decimal values. These values must therefore be represented using one of SQLite’s supported storage classes. The following table defines how these logical data types are represented within the project database.

### Table `General Storage Conventions`

| Logical value | SQLite type | Storage convention |
|---|---|---|
| Identifier | `INTEGER` or `TEXT` | Use `INTEGER` for numeric identifiers whose formatting has no meaning. Use TEXT when the identifier contains letters or when its exact character sequence, including leading zeros, must be preserved. |
| Boolean | `INTEGER` | Store `0` for false and `1` for true. Use `NULL` when the value is missing or unknown, rather than incorrectly interpreting a missing value as false. |
| Money | `INTEGER` | Store whole-number monetary amounts in the unit specified by the Monetary Value Conventions table. Monetary column names must end in `_dollars` or `_cents`. Always round fractional amounts rather than silently truncating them. |
| Count | `INTEGER` | Store nonnegative whole numbers. Preserve valid source counts without rescaling. Treat negative or fractional values as validation issues. |
| Duration | `INTEGER` | Store whole-number durations in the unit identified by the column suffix, such as `_seconds` or `_milliseconds`. Durations must be nonnegative. Fields measuring a difference between two times may contain negative values when their meaning allows it. |
| Nonmonetary decimal | `REAL` | Store noncurrency values that may contain fractional components, such as ratios, rates, and nonmonetary averages. Document the scale for each field, especially whether percentages use `0–1` (rates) or `0–100` (ratios). |
| Timestamp | `TEXT` | 	Normalize to UTC and store as ISO 8601 text using a fixed format and precision, such as YYYY-MM-DDTHH:MM:SS.sssZ. Interpret source timestamps using building location's respective time zone. |
| Calendar date | `TEXT` | 	Store valid calendar dates as YYYY-MM-DD. Don't add a time or apply a time zone conversion. |
| Category | `TEXT` | Preserve the source label unless a transformation standardizes it. Document rules for whitespace, capitalization, aliases, and unrecognized values. |
| Missing value | `SQL NULL` | Store missing values as NULL, regardless of the column’s declared type. Do not substitute zero, an empty string, or "unknown" unless it has a distinct meaning. |

### Table: `Monetary Value Conventions`

| Monetary value | Example processed fields | SQLite type | Storage convention |
|---|---|---|---|
| Individual bid amount | `bid_amount_dollars` | `INTEGER` | Store as whole dollars because MAC.BID bidding occurs in one-dollar increments. |
| Displayed bid amount | `displayed_bid_dollars` | `INTEGER` | Store as whole dollars after confirming that the value has no fractional component. |
| Winning bid amount | `winning_bid_amount_dollars` | `INTEGER` | Store the final accepted bid as whole dollars. This is the primary model outcome. |
| Predicted winning bid | `predicted_bid_dollars` | `INTEGER` | Store the user-facing prediction as whole dollars after applying the documented rounding rule. |
| Prediction interval bounds | `prediction_lower_dollars`, `prediction_upper_dollars` | `INTEGER` | Store user-facing interval limits as whole dollars after applying the documented rounding rules. |
| Retail or reference price | `retail_price_cents` | `INTEGER` | Convert dollars to integer cents. For example, `104.99` becomes `10499`. |
| Instant-win price | `instant_win_price_cents` | `INTEGER` | Convert to integer cents, even if currently observed values contain no fractional dollars. |
| Fixed fee or additional cost | `buyers_assurance_cost_cents`, confirmed flat-fee fields | `INTEGER` | Convert to integer cents because fees may contain or produce fractional-dollar values. |
| Calculated final customer price | `predicted_final_price_cents`, `observed_final_price_cents` | `INTEGER` | Store in cents because premiums, fees, and taxes may produce fractional-dollar totals. |
| Percentage or rate | Confirmed premium or tax-rate fields | `REAL` or documented scaled `INTEGER` | Do not treat rates as currency. Store according to a separately documented rate convention after confirming whether the source uses a fraction or percentage. |
| Unresolved monetary-looking source value | `lot_fee_override_source`, `buyers_premium_override_source` | Source-preserving staging type | Do not convert until the field’s meaning and unit have been verified. An override might be a flat dollar amount, percentage, or another configuration value. |
| Monetary model diagnostic | `mae_dollars`, if stored | `REAL` | Continuous evaluation statistics may use fractional dollars because they are measurements, not valid bid increments. |
| Missing monetary value | Any nullable monetary column | `NULL` | Preserve missing values as `NULL`; never substitute zero unless the source explicitly reports zero. |

## Validation and transformations

Some fields must be validated and/or transformed before being inserted into SQLite. Validation ensures that a field value follows the expected rules. Transformations change values into the representation selected for the database, such as converting dollar amounts into integer cents so it's bound as an INTEGER rather than a REAL. 

After these steps are complete, the sqlite3 module automatically binds that value to the corresponding SQLite storage class. These validation and transformation rules help preserve data integrity and ensure that values are stored consistently throughout the database.

| Field | API value | Python after parsing | Transformation | SQLite type |
|---|---|---|---|---|
| `auction_id` | `71841` | `int` | None | `INTEGER` |
| `auction_number` | `"HEA2602-01-A1"` | `str` | None | `TEXT` |
| `is_shippable` | `0` | `int` | Validate and convert to Boolean | `INTEGER` |
| `retail_price_cents` | `104.99` | `float` | Decimal dollars → integer cents | `INTEGER` |
| `bid_at_source_utc` | ISO timestamp | `str` | Validate and normalize | `TEXT` |
| `total_lots` | `null` | `None` | None | `NULL` in an `INTEGER` column |

## Database Schema

### Table: `collection_runs`

One row represents one successful data collection run.

| Important column | SQLite type | Purpose |
|---|---|---|
| `collection_run_id` | `INTEGER` | Primary key |
| `started_at_utc` | `TEXT` | Collection run began timestamp |
| `completed_at_utc` | `TEXT` | Collection run completed timestamp |
| `target_start_date` | `TEXT` | Earliest authorized auction date (`YYYY-MM-DD`) |
| `target_end_date` | `TEXT` | Latest authorized auction date (`YYYY-MM-DD`) |
| `target_building_ids` | `TEXT` | Documented location scope |
| `scraper_version` | `TEXT` | Web scraper version used during run |
| `schema_version` | `TEXT` | Database schema version used during run |
| `status` | `TEXT` | `running`, `completed`, `stopped`, or `failed` |
| `status_reason` | `TEXT` | Reason for interruption (rate limiting, no data found, etc.) |


###  Table: `auctions`

One row represents one auction. The stored data is shared by all items in the auction.

| Column | SQLite type | Origin | Source or formula | Nullable | Key or constraint | Description |
|---|---|---|---|---:|---|---|
| `auction_id` | `INTEGER` | Original | `id` | No | Primary key | Numeric auction identifier. |
| `auction_number` | `TEXT` | Original | `auction_number` | No | Unique | Alphanumeric auction identifier. |
| `auction_opening_date` | `TEXT` | Derived | `opening_date` | Yes | "YYYY-MM-DD" | Scheduled auction opening date. |
| `auction_closing_date` | `TEXT` | Derived | `closing_date` | Yes | "YYYY-MM-DD" | Scheduled auction closing date. |
| `pickup_date_text` | `TEXT` | Original | `pickup_date` | Yes | Provisional | Pickup date formatted as day of the week (MM/DD). |
| `abandon_date` | `TEXT` | Derived | `abandon_date` | Yes | "YYYY-MM-DD" | Reported deadline associated with abandoned purchases. |
| `scheduled_duration_days` | `INTEGER` | Derived | Closing date minus opening date | Yes | — | Scheduled duration of the auction. |
| `launch_to_close_seconds` | `INTEGER` | Derived | Closing time minus launch time | Yes | — | Time from launch until scheduled closing. |
| `building_id` | `INTEGER` | Original | `building_id` | No | Indexed | Warehouse identifier used to define project scope. |
| `location_id` | `INTEGER` | Original | `location_id` | No | — | The item's location. One building_id can have many location_id's attached to it. |
| `location_name` | `TEXT` | Original | `location_name` | No | — | Readable version of warehouse and auction group. |
| `auction_type_id` | `INTEGER` | Original | `auction_type_id` | Yes | — | Numeric auction-type identifier. |
| `allows_transfers` | `INTEGER` | Original | `allow_transfers` | Yes | Boolean check | Whether transfers are allowed in general. |
| `allows_free_transfers` | `INTEGER` | Original | `free_transfers` | Yes | Boolean check | Whether transfers are free in general. |
| `is_online_only` | `INTEGER` | Original | `online_only` | Yes | Boolean check | Whether the auction is online-only. |
| `is_members_only` | `INTEGER` | Original | `members_only` | Yes | Boolean check | Whether participation is restricted to members. |
| `is_non_taxable` | `INTEGER` | Original | `non_taxable` | Yes | Boolean check | Whether the auction is designated as non-taxable. |
| `is_immediate_settlement` | `INTEGER` | Original | `immediate_settle` | Yes | Boolean check | Whether immediate settlement is enabled. |
| `stagger_close_seconds` | `INTEGER` | Original | `stagger_close_seconds` | Yes | Nonnegative | Interval between scheduled lot closings. |
| `extension_window_seconds` | `INTEGER` | Original | `extension_window_seconds` | Yes | Nonnegative | Time window in which a late bid triggers an extension. |
| `time_extension_seconds` | `INTEGER` | Original | `time_extension_seconds` | Yes | Nonnegative | Duration added when an extension is triggered. |
| `lot_fee_override_cents` | `INTEGER` | Original | `lot_fee_override × 100` | Yes | Units require validation | Auction-level lot-fee override. |
| `reported_total_lots` | `INTEGER` | Original | `total_lots` | Yes | Nonnegative | Total lot count reported by the API. |
| `observed_lot_count` | `INTEGER` | Derived | Count of retrieved unique lot IDs | Yes | Nonnegative | Number of distinct lots actually retrieved for the auction. |
| `collection_run_id` | `INTEGER` | Operational | Collector | No | Foreign key | Collection run that created or most recently refreshed the record. |
| `collected_at_utc` | `TEXT` | Operational | Collector clock | No | ISO 8601 timestamp | Time this auction response was collected. |

`buyers_premium_override` cannot be added until figuring out whether the source value represents a currency amount, boolean, or some other class.

## Table: `auction_lots`

One row represents one auction lot item. While many of the same fields can be fetched from items[], using the single-item checkpoint fetches additional lot-specific fields. 

| Column | SQLite type | Origin | Source or formula | Nullable | Key or constraint | Description |
|---|---|---|---|---:|---|---|
| `lot_id` | `INTEGER` | Original | `id` | No | Primary key | Numeric lot identifier. |
| `auction_id` | `INTEGER` | Original | `auction_id` | No | Foreign key | Auction containing the lot. |
| `lot_number` | `TEXT` | Original | `lot_number` | No | Unique with `auction_id` | Alphanumeric lot identifier. |
| `product_id` | `INTEGER` | Original | `product_id` | Yes | Indexed | Potential catalog-level identifier for repeated products. |
| `inventory_id` | `INTEGER` | Original | `inventory_id` | Yes | — | Identifier for the physical inventory record. |
| `current_location_id` | `INTEGER` | Original | `current_location_id` | Yes | — | Current location associated with the lot. The value can differ from its auctions.location_id value. |
| `lot_closed_expected_utc` | `TEXT` | Original | `expected_close_date` | Yes | Under validation | Expected closing time reported by the item endpoint. |
| `lot_closed_actual_utc` | `TEXT` | Original | `closed_date` | Yes | Under validation | Actual closing time reported by the item endpoint. |
| `bid_history_end_at_source_utc` | `TEXT` | Original | Bid-history `lot_end_time` | Yes | Under validation | End time reported by the bid-history endpoint. |
| `product_name` | `TEXT` | Original | `product_name` | Yes | — | Product name used internally for product matching. |
| `product_model` | `TEXT` | Original | `model` | Yes | — | Product model when available. |
| `product_identifier` | `TEXT` | Original | `upc` | Yes | Indexed | Source product identifier; stored as text because values may be nonnumeric. |
| `category_name` | `TEXT` | Original | `category` or `category_name` | Yes | — | Standardized product category. |
| `condition_name` | `TEXT` | Original | `condition_name` | Yes | — | Structured condition category. |
| `dimensions_text` | `TEXT` | Original | `dimensions` | Yes | Provisional | Unparsed source dimensions. |
| `size_text` | `TEXT` | Original | `size` | Yes | Provisional | Unparsed source size. |
| `quantity` | `INTEGER` | Original | `quantity` | Yes | Requires validation | Item quantity reported by the auction-items endpoint. |
| `box_count` | `INTEGER` | Original | `boxes` | Yes | Nonnegative | Number of boxes reported for the lot. |
| `retail_price_cents` | `INTEGER` | Original | `retail_price × 100` | Yes | Nonnegative | Reported retail price. |
| `instant_win_price_cents` | `INTEGER` | Original | `instant_win_price × 100` | Yes | Nonnegative | Immediate-purchase price when available. |
| `buyers_assurance_cost_cents` | `INTEGER` | Original | `buyers_assurance_cost × 100` | Yes | Nonnegative | Reported buyer-assurance cost. |
| `winning_bid_amount_cents` | `INTEGER` | Target | `winning_bid_amount × 100` | Yes | Nonnegative | Final winning bid amount and principal prediction target. |
| `reported_total_bid_count` | `INTEGER` | Original | `total_bids` | Yes | Nonnegative | Final bid count reported by the item endpoint. |
| `reported_unique_bidder_count` | `INTEGER` | Original | `unique_bidders` | Yes | Nonnegative | Final unique-bidder count reported by the item endpoint. |
| `is_transferable` | `INTEGER` | Original | `is_transferrable` | Yes | Boolean check | Whether the lot can be transferred. Can only be true if auctions.allows_transfers is true. |
| `is_shippable` | `INTEGER` | Original | `is_shippable` | Yes | Boolean check | Whether shipping is available. |
| `is_pallet` | `INTEGER` | Original | `is_pallet` | Yes | Boolean check | Whether the lot is a pallet. |
| `is_partial` | `INTEGER` | Original | `is_partial` | Yes | Boolean check | Whether the lot is identified as partial or incomplete. |
| `is_tested` | `INTEGER` | Original | `is_tested` | Yes | Boolean check | Whether the item was tested. |
| `is_as_is` | `INTEGER` | Derived | Predefined description rule | Yes | Boolean check | Whether approved source text explicitly identifies the item as “As-Is.” |
| `has_partial_note` | `INTEGER` | Derived | Nonempty `partial_note` | Yes | Boolean check | Whether a partial-item note was present. |
| `has_tested_note` | `INTEGER` | Derived | Nonempty `tested_note` | Yes | Boolean check | Whether a testing note was present. |
| `has_damage_note` | `INTEGER` | Derived | Nonempty `damaged_note` | Yes | Boolean check | Whether a damage note was present. |
| `observed_bid_record_count` | `INTEGER` | Derived | Count of retrieved bid records | Yes | Nonnegative | Number of bid events returned by the bid-history endpoint. |
| `bid_count_difference` | `INTEGER` | Derived | Reported bid count minus observed bid records | Yes | — | Difference between the two bid-count measures. |
| `winning_to_retail_ratio` | `REAL` | Derived | Winning bid divided by retail price | Yes | Nonnegative | Final bid as a proportion of reported retail price. |
| `discount_rate` | `REAL` | Derived | `1 - winning_to_retail_ratio` | Yes | — | Proportion below reported retail price. |
| `collection_run_id` | `INTEGER` | Operational | Collector | No | Foreign key | Collection run associated with the record. |
| `collected_at_utc` | `TEXT` | Operational | Collector clock | No | ISO 8601 timestamp | Time the lot response was collected. |

## Table: `bid_history`

One row represents one bid occurrence returned by the public bid-history endpoint.

The API’s anonymous bidder label is used transiently while calculating bidder-based features but is not retained in this table.

| Column | SQLite type | Origin | Source or formula | Nullable | Key or constraint | Description |
|---|---|---|---|---:|---|---|
| `bid_history_id` | `INTEGER` | Operational | Locally generated | No | Primary key | Surrogate key for the stored bid event. |
| `lot_id` | `INTEGER` | Original | `lot_id` | No | Foreign key | Lot associated with the bid. |
| `source_position` | `INTEGER` | Operational | Position in API array | No | Nonnegative | Original response position for audit purposes. |
| `bid_sequence` | `INTEGER` | Derived | Chronological order after sorting | No | Unique with `lot_id` | One-based chronological sequence within the lot. |
| `bid_amount_cents` | `INTEGER` | Original | `bid_amount × 100` | No | Nonnegative | Bid amount returned for the event. |
| `displayed_bid_cents` | `INTEGER` | Original | `displayedBid × 100` | Yes | Nonnegative | Publicly displayed bid following the event. |
| `bid_at_source_utc` | `TEXT` | Original | `bid_time` | No | Under timestamp validation | Bid timestamp reported by the API. |
| `lot_end_at_source_utc` | `TEXT` | Original | `lot_end_time` | Yes | Under timestamp validation | Lot end time repeated in the bid-history response. |
| `bid_type` | `TEXT` | Original | `bidType` | Yes | Controlled category | Bid mechanism, such as `manual`. |
| `is_matched_proxy` | `INTEGER` | Original | `isMatchedProxy` | Yes | Boolean check | Whether the event is marked as a matched proxy event. |
| `milliseconds_before_end` | `INTEGER` | Derived | Lot end time minus bid time | Yes | — | Time remaining when the bid occurred. |
| `milliseconds_since_previous_bid` | `INTEGER` | Derived | Current bid time minus preceding bid time | Yes | Nonnegative | Gap between consecutive returned bid records. |
| `bid_increment_cents` | `INTEGER` | Derived | Current displayed bid minus previous displayed bid | Yes | — | Change in displayed price from the previous event. |

## Table: `lot_checkpoint_features`

One row represents the state of one lot at one predefined prediction checkpoint.
