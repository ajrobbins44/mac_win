from sqlalchemy.engine import Connection
from sqlalchemy import (
    Integer,
    func,
    select,
)

from database.staging_tables import (
    staging_lot_bid_histories,
    staging_bid_events,
)

from processing.constants import(
    STAGING_DATABASES,
)

# ---------------------------------------------------------
# AUDIT_BID_RECORD_COUNTS
# ---------------------------------------------------------

def audit_bid_record_counts(
    conn: Connection,
) -> dict[str, int]:
    """Compare each history response's bid count with saved event rows.

    A successfully collected empty bids[] array has expected count zero.
    This audit only evaluates lots with a history row; bid events lacking
    histories are reported by the referential integrity audit.
    """

    histories = staging_lot_bid_histories
    bids = staging_bid_events

    # Reduce many bid-event rows to one observed count per lot_id.
    # The subquery can then be LEFT JOINed to the one-row-per-lot histories.
    bid_counts = (
        select(
            bids.c.lot_id,
            func.count().label("stored_bid_count"),
        )
        .group_by(bids.c.lot_id)
        .subquery()
    )

    # A history with no event rows has no matching subquery row.
    # COALESCE interprets that missing aggregate as zero saved bids.
    stored_count = func.coalesce(
        bid_counts.c.stored_bid_count, 0
    )

    # Compare expected and stored counts for every history.
    # CAST(boolean AS INTEGER) maps a mismatch to 1 and a match to 0;
    # SUM counts mismatched histories. COALESCE handles an empty table.
    statement = (
        select(
            func.count().label("histories_checked"),
            func.coalesce(
                func.sum(
                    func.cast(
                        func.coalesce(
                            histories.c.observed_bid_record_count
                            != stored_count,
                            False,
                        ),
                        Integer,
                    )
                ),
                0,
            ).label("count_mismatches"),
        )
        .select_from(
            histories.outerjoin(
                bid_counts,
                histories.c.lot_id == bid_counts.c.lot_id,
            )
        )
    )

    row = conn.execute(statement).one()

    return {
        "histories_checked": int(row.histories_checked),
        "bid_count_mismatches": int(row.count_mismatches),
    }
