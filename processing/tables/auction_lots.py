from sqlalchemy import select
from database.staging_tables import staging_lot_summaries, staging_lot_details

from processing.helpers.temporal import (
    normalize_henderson_timestamp_fields,
    parse_utc_timestamp,
    validate_closing_timestamp,
)

# ----------------------------------------------------------------------
# PREPARE_AUCTION_LOT__VALUES
# ----------------------------------------------------------------------

def prepare_auction_lot_values(
    row,
    *,
    processed_run_id,
):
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

    return {
        "collection_run_id": processed_run_id,
        "expected_close_at_local": local_timestamps[
            "expected_close_date_source"
        ],
        "actual_close_at_local": local_timestamps[
            "closed_date_source"
        ],

    }
    
# ----------------------------------------------------------------------
# IMPORT_AUCTION_LOTS
# ----------------------------------------------------------------------

def import_auction_lots(
    source, 
    target, 
    run_id_map, 
    excluded_auction_ids,
):

    summary_stmt = select(staging_lot_summaries).where(
        staging_lot_summaries.c.auction_id.not_in(excluded_auction_ids)
    ) 

    detail_stmt = select(staging_lot_details).where(
        staging_lot_details.c.auction_id.not_in(excluded_auction_ids)
    )        

    for row in source.execute(summary_stmt).mappings():
        pass

    for row in source.execute(detail_stmt).mappings():
        pass
 