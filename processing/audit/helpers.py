from pathlib import Path

from sqlalchemy.engine import Connection
from sqlalchemy import (
    create_engine,
    func,
    select,
)
from processing.constants import STAGING_DATABASES

# ---------------------------------------------------------
# QUOTE_IDENTIFIER
# ---------------------------------------------------------

def quote_identifier(identifier: str) -> str:
    """Return the identifier quoted for use in SQL queries."""
    
    # Uses the standard way to escape a quote within a quoted identifier.
    return '"' + identifier.replace('"', '""') + '"'

# ---------------------------------------------------------
# COUNT_UNMATCHED
# ---------------------------------------------------------

def count_unmatched(
    conn: Connection,
    child,
    parent,
    child_key: str,
    parent_key: str,
) -> int:
    """Count child rows lacking a parent with the specified key."""

    statement = (
        select(func.count())
        .select_from(
            child.outerjoin(
                parent,
                child.c[child_key] == parent.c[parent_key],
            )
        )
        .where(parent.c[parent_key].is_(None))
    )

    return conn.execute(statement).scalar_one()

# ----------------------------------------------------------------------
# COLLECT_ALL_DATABASE_AUDITS
# ----------------------------------------------------------------------

def collect_all_database_audits(
    databases,
    audit_function,
) -> dict:
    """Open every staging database in read-only and run the provided audit function."""

    if not databases:
        raise ValueError("No staging databases configured")

    # Validate every input before beginning the audits.
    resolved_databases = {}
    seen_paths = set()

    for database_name, database_path in databases.items():
        path = Path(database_path).resolve()

        if not path.is_file():
            raise FileNotFoundError(
                f"Staging database not found: {path}"
            )

        if path in seen_paths:
            raise ValueError(
                f"Input file configured more than once: {path}"
            )

        seen_paths.add(path)
        resolved_databases[database_name] = path

    all_results = {}

    for database_name, path in resolved_databases.items():
        database_uri = path.as_uri()

        engine = create_engine(
            f"sqlite:///{database_uri}?mode=ro&uri=true"
        )

        try:
            with engine.connect() as conn:
                database_results = audit_function(
                    conn=conn,
                    database_name=database_name,
                )

                all_results[database_name] = database_results

        finally:
            engine.dispose()

    return all_results