from sqlalchemy import select
from database.staging_tables import staging_lot_summaries, staging_lot_details

from processing.helpers.temporal import (
    normalize_utc_timestamp,
    normalize_henderson_timestamp_fields,
)

# ----------------------------------------------------------------------
# PREPARE_AUCTION_LOT__VALUES
# ----------------------------------------------------------------------

def prepare_auction_values(
    row,
    *,
    processed_run_id,
    reference_time,
):

    response_collected_at_utc = normalize_utc_timestamp(
        row["response_collected_at_utc"], 
        "response_collected_at_utc"
    )

    local_timestamps = normalize_henderson_timestamp_fields(row,
        [
            "expected_close_at_local",
            "actual_clost_at_local",
        ],
    )


    return {
        "response_collected_at_utc": response_collected_at_utc,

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
 