import sqlite3
from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path

# ---------------------------------------------------------
# CURRENT_UTC_TIMESTAMP
# ---------------------------------------------------------

def current_utc_timestamp() -> str:
    """Return the current UTC time in ISO 8601 format.
    Used to assign the response_collected_at_utc field.
    """

    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )

# ---------------------------------------------------------
# GET_STAGING_LOT_IDS
# ---------------------------------------------------------

def get_staging_lot_ids(database_path) -> list[int]:
    """Return distinct lot IDs from staging summaries and details."""

    path = Path(database_path).resolve()

    if not path.is_file():
        raise FileNotFoundError(
            f"Staging database not found: {path}"
        )

    database_uri = path.as_uri() + "?mode=ro"

    with closing(
        sqlite3.connect(database_uri, uri=True)
    ) as conn:
        rows = conn.execute(
            """
            SELECT lot_id
            FROM staging_lot_summaries

            UNION

            SELECT lot_id
            FROM staging_lot_details

            ORDER BY lot_id
            """
        ).fetchall()

    return [row[0] for row in rows]