"""
Prepare recovery work for staging summaries without detail records.
"""

import json
from pathlib import Path
from sqlalchemy import create_engine, select

from database.staging_tables import staging_auctions

from processing.audit.database_audits import (
    find_summaries_without_details,
)
from processing.constants import STAGING_DATABASE_PATHS

# Databases with missing details flagged in cross database audit
STAGING_DATABASES_MISSING_DETAILS = {
    "month_01": STAGING_DATABASE_PATHS[1],
    "month_05": STAGING_DATABASE_PATHS[5],
}

# ----------------------------------------------------------------------
# FIND_MISSING_DETAILS
# ----------------------------------------------------------------------

def find_missing_details(databases) -> list[dict[str, str | int]]:
    """Return identifiers needed to recover details across selected databases."""

    recovery_records = []

    for database_name, database_path in databases.items():
        path = Path(database_path).resolve()

        if not path.is_file():
            raise FileNotFoundError(
                f"Staging database not found: {path}"
            )

        engine = create_engine(
            f"sqlite:///{path.as_uri()}?mode=ro&uri=true"
        )

        try:
            with engine.connect() as source:
                # missing_details contains all relevant details (except auction_number) 
                # needed to recover missing lot details.
                missing_details = find_summaries_without_details(
                    source
                )

                # Retrieve all auction_numbers mapped to their corresponding
                # auction_id values from the staging_auctions table
                stmt = select(
                    staging_auctions.c.auction_id,
                    staging_auctions.c.auction_number,
                )
                auction_numbers = {
                    row["auction_id"]: row["auction_number"]
                    for row in source.execute(stmt).mappings()
                }

                for missing_detail in missing_details:
                    auction_id = missing_detail["auction_id"]

                    if auction_id not in auction_numbers:
                        raise ValueError(
                            f"{database_name}: no auction record "
                            f"found for auction_id {auction_id}"
                        )

                    recovery_records.append(
                        {
                            "database_name": database_name,
                            "source_db": path.name,
                            "auction_id": auction_id,
                            "auction_number": auction_numbers[auction_id],
                            "lot_id": missing_detail["lot_id"],
                            "lot_number": missing_detail["lot_number"],
                            "source_collection_run_id": (
                                missing_detail["collection_run_id"]
                            ),
                        }
                    )

        finally:
            engine.dispose()

    return recovery_records


# ----------------------------------------------------------------------
# SAVE_RECOVERY_LIST
# ----------------------------------------------------------------------

def save_recovery_list(records, output_path):
    """Save recovery identifiers needed to request missing details."""

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Avoid accidentally replacing an earlier recovery list.
    with output_path.open("x", encoding="utf-8") as output_file:
        json.dump(
            records,
            output_file,
            indent=2,
            ensure_ascii=False,
        )

    return output_path

# ----------------------------------------------------------------------
# RECORD_RECOVERY_OUTCOME
# ----------------------------------------------------------------------

def record_recovery_outcome(record, *, status, reason=None):
    """Create a result entry for a completed or failed recovery attempt."""

    # This records an outcome; it does not itself prove a row was saved.
    # Use "recovered" only after the staging write has succeeded.
    return {
        **record,
        "status": status,
        "reason": reason,
    }

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():
    """Prepare a recovery list without modifying staging databases."""

    # Only include databases flagged for missing details in audit.
    recovery_records = find_missing_details(
        STAGING_DATABASES_MISSING_DETAILS
    )

    print(
        f"Found {len(recovery_records):,} summaries "
        f"without detail records."
    )

    if not recovery_records:
        return

    output_path = Path(
        "runtime/recovery/missing_lot_details.json"
    )

    saved_path = save_recovery_list(
        recovery_records,
        output_path,
    )

    print(f"Recovery list saved to: {saved_path.resolve()}")

if __name__ == "__main__":
    main()