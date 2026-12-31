from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from database.staging_tables import (
    staging_lot_summaries, 
    staging_lot_details,
    staging_auctions,
) 
from database.processed_tables import auctions as processed_auctions
from database.processed_tables import auction_lots as processed_auction_lots

from processing.helpers.temporal import (
    normalize_henderson_timestamp_fields,
    parse_utc_timestamp,
    validate_closing_timestamp,
)

from processing.helpers.validation import (
    validate_nonnull_positive_integers,
    validate_nullable_positive_integers,
    validate_nonnull_boolean_fields,
    validate_nullable_nonnegative_integers,
    validate_nonnull_nonnegative_integers,
)

from processing.helpers.normalize import (
    normalize_nonnull_text_fields,
    normalize_nullable_text_fields,
    normalize_nonnull_cents_fields,
    normalize_nullable_cents_fields,
)

#----------------------------------------------------------------------
# VALIDATE_LOT_IDENTIFIER_AGREEMENT
#----------------------------------------------------------------------

def validate_lot_identifier_agreement(existing_values, incoming_values):
    """Ensure that the lot_number and auction_id match between existing and incoming values."""

    for field in ("lot_number", "auction_id"):
        existing_value = existing_values.get(field)
        incoming_value = incoming_values.get(field)

        if existing_value != incoming_value:
            raise ValueError(
                f"Mismatch in {field}: "
                f"existing={existing_value!r}, incoming={incoming_value!r}"
            )

# ----------------------------------------------------------------------
# FIND_ELIGIBLE_AUCTION_IDS
# ----------------------------------------------------------------------

def find_eligible_auction_ids(source, target, excluded_auction_ids):
    """Return the set of auction IDs eligible for lot import."""

    # Source is eligible if it is a standard auction type 
    # and not found in the excluded set.
    eligible_stmt = select(staging_auctions.c.auction_id).where(
        staging_auctions.c.auction_type_id == 1,
        staging_auctions.c.auction_id.not_in(excluded_auction_ids),
    )

    eligible_auction_ids = set(source.execute(eligible_stmt).scalars())

    # Confirm eligible parents are already imported into the 
    # processed auctions table.
    if eligible_auction_ids:
        imported_parent_ids = set(target.execute(
            select(processed_auctions.c.auction_id)
            .where(
                processed_auctions.c.auction_id.in_(eligible_auction_ids)
            )
        ).scalars())

        # Every eligible auction must already exist in processed
        # before its lots are imported.
        missing_parents = eligible_auction_ids - imported_parent_ids

        if missing_parents:
            raise ValueError(
                "Eligible auctions missing from processed: "
                f"{sorted(missing_parents)[:5]}"
            )
        
    return eligible_auction_ids  

# ----------------------------------------------------------------------
# PREPARE_AUCTION_LOT_VALUES
# ----------------------------------------------------------------------

def prepare_auction_lot_values(row):
    """Validate and transform one staging auction lot into processed values."""

    identifiers = validate_nonnull_positive_integers(
        row,
        (
            "lot_id",
            "auction_id",
        ),
    )

    nullable_identifiers = validate_nullable_positive_integers(
        row,
        ("current_location_id",),
    )

    # product_id exists only in detail rows.
    nullable_identifiers["product_id"] = None

    if "product_id" in row:
        nullable_identifiers.update(
            validate_nullable_positive_integers(
                row,
                ("product_id",),
            )
        )

    # Values must be a valid string
    text_values = normalize_nonnull_text_fields(
        row,
        ("lot_number",),
    )

    # Values may be a valid string or None
    nullable_text_values = normalize_nullable_text_fields(
        row,
        (
            "product_name",
            "product_upc",
            "condition_name"
        )
    )

    # Must be parsed into a datetime for comparison with closing timestamp
    reference_time = parse_utc_timestamp(
        row["response_collected_at_utc"],
        "response_collected_at_utc",
    )

    # Check if the closed_date_source is not None before validating it
    # by ensuring it precedes the reference_time when it is collected.
    if row["closed_date_source"] is not None:
        validate_closing_timestamp(
            row,
            close_field="closed_date_source",
            reference_time=reference_time,
        )

    local_timestamps = normalize_henderson_timestamp_fields(row,
        [
            "expected_close_date_source",
            "closed_date_source",
        ],
    )

    boolean_values = validate_nonnull_boolean_fields(
        row,
        (
            "is_transferable_source",
            "is_partial_source",
        ),
    )

    numeric_values = validate_nonnull_nonnegative_integers(
        row,
        ("total_bids_source",),
    )

    nullable_numeric_values = validate_nullable_nonnegative_integers(
        row,
        ("unique_bidders_source",)
    )

    monetary_values = normalize_nonnull_cents_fields(
        row,
        ("retail_price_source",),
    )

    nullable_monetary_values = normalize_nullable_cents_fields (
        row,
        ("winning_bid_amount_source",),
    )

    return {
        **identifiers,
        **nullable_identifiers,
        **text_values,
        **nullable_text_values,
        "product_id": nullable_identifiers["product_id"],
        "expected_close_at_local": local_timestamps[
            "expected_close_date_source"
        ],
        "actual_close_at_local": local_timestamps[
            "closed_date_source"
        ],
        "is_transferable": boolean_values["is_transferable_source"],
        "is_partial": boolean_values["is_partial_source"],

        # Exclude final counts from earlier predictions
        "total_bids_count": numeric_values["total_bids_source"],
        "unique_bidders_count": nullable_numeric_values["unique_bidders_source"],

        # The prediction target
        "winning_bid_amount_cents": nullable_monetary_values["winning_bid_amount_source"],

        # MUST DO CONFLICT RESOLUTION FIRST
        "retail_price_cents": monetary_values["retail_price_source"],
    }

# ----------------------------------------------------------------------
# PREPARE_RETAIL_PRICE_COMPARISON
# ----------------------------------------------------------------------

def prepare_retail_price_comparison(
    *,
    summary_price_cents,
    detail_price_cents,
) -> dict[str, int | None]:
    """Compare normalized retail prices when both are present."""

    if summary_price_cents is None or detail_price_cents is None:
        return {
            "has_retail_price_conflict": 0,
            "retail_price_difference_cents": None,
        }

    difference = detail_price_cents - summary_price_cents

    return {
        "has_retail_price_conflict": int(difference != 0),
        "retail_price_difference_cents": difference,
    }

# ----------------------------------------------------------------------
# IMPORT_AUCTION_LOTS
# ----------------------------------------------------------------------

def import_auction_lots(
    source,
    target,
    database_path,
    *,
    excluded_auction_ids,
    preferred_source="detail",
):
    """Consolidate eligible staging auction lots into the processsed table."""

    if preferred_source not in ("summary", "detail"):
        raise ValueError("preferred_source must be 'summary' or 'detail'")

    source_db = Path(database_path).name
    imported_count = 0

    # Determine which auctions are eligible for lot import.
    eligible_auction_ids = find_eligible_auction_ids(
        source,
        target,
        excluded_auction_ids,
    )

    if not eligible_auction_ids:
        print(f"{source_db}: no eligible auctions for lot import")
        return imported_count # returns 0 if no eligible auctions

    # Read the fallback source first (summary if preferred is detail, or vice versa) to ensure that
    # preferred source values will overwrite fallback values in the final processed row.
    source_tables = (
        (
            ("summary", staging_lot_summaries),
            ("detail", staging_lot_details),
        )
        if preferred_source == "detail"
        else (
            ("detail", staging_lot_details),
            ("summary", staging_lot_summaries),
        )
    )

    lot_values_by_id = {}

    # ------------------------------------------------------------------
    # 1. PREPARE AND CONSOLIDATE SOURCE OBSERVATIONS
    # ------------------------------------------------------------------

    # Read the fallback source first, then the preferred source.
    # Non-None preferred values overwrite fallback values for the same lot.
    for source_name, table in source_tables:
        stmt = (
            select(table)
            .where(
                table.c.auction_id.in_(eligible_auction_ids)
            )
            .order_by(table.c.lot_id)
        )

        rows = source.execute(stmt).mappings()

        try:
            for row in rows:

                # Only needed for the error message below
                source_lot_id = row["lot_id"]

                try:
                    lot_values = prepare_auction_lot_values(row)

                except ValueError as exc:
                    raise ValueError(
                        f"{source_db}, {source_name}, "
                        f"lot {source_lot_id}: {exc}"
                    ) from exc

                lot_id = lot_values["lot_id"]

                if lot_id not in lot_values_by_id:
                    # No second observation is available for comparison yet.
                    lot_values.update(
                        prepare_retail_price_comparison(
                            summary_price_cents=None,
                            detail_price_cents=None,
                        )
                    )

                    # Save the first prepared observation of this lot.
                    lot_values_by_id[lot_id] = lot_values

                else:
                    existing_values = lot_values_by_id[lot_id]

                    # Validate that the lot_number and auction_id match between
                    # the existing and incoming values.
                    validate_lot_identifier_agreement(
                        existing_values,
                        lot_values,
                    )

                    # Identify each source's normalized price before merging.
                    if source_name == "detail":
                        summary_price = existing_values["retail_price_cents"]
                        detail_price = lot_values["retail_price_cents"]
                    else:
                        summary_price = lot_values["retail_price_cents"]
                        detail_price = existing_values["retail_price_cents"]

                    lot_values.update(
                        prepare_retail_price_comparison(
                            summary_price_cents=summary_price,
                            detail_price_cents=detail_price,
                        )
                    )

                    # Replace fallback values with non-None preferred values.
                    # Keep fallback values whenever the preferred source is None.
                    existing_values.update({
                        field: value
                        for field, value in lot_values.items()
                        if value is not None
                    })

        finally:
            # Ensure the cursor is closed to avoid resource leaks.
            rows.close()

    # ------------------------------------------------------------------
    # 2. UPSERT ONE PROCESSED ROW PER LOT
    # ------------------------------------------------------------------

    for lot_id, lot_values in sorted(lot_values_by_id.items()):

        # Preserve the lot's primary key when updating an existing row.
        update_values = {
            field: value
            for field, value in lot_values.items()
            if field != "lot_id"
        }

        upsert = insert(processed_auction_lots).values(
            **lot_values
        )
        
        upsert = upsert.on_conflict_do_update(
            index_elements=[processed_auction_lots.c.lot_id],
            set_=update_values,
        )

        target.execute(upsert)
        imported_count += 1

    return imported_count