"""Audit every configured staging file and print one report.

Run: python -m processing.audit.cross_database_audits
The original staging files are opened read-only. No data is changed.

Includes global column profiling, column classification, and
auction-ID overlap audits.
"""
from pathlib import Path
from typing import Any

from collections import Counter, defaultdict
from collections.abc import Mapping

from sqlalchemy.engine import Connection
from sqlalchemy import Integer, text

from sqlalchemy import (
    create_engine, 
    inspect, 
    select, 
    text,
)

from database.staging_tables import staging_auctions
from processing.constants import (
    STAGING_DATABASES, 
    TABLES_TO_AUDIT, 
    SHARED_LOT_FIELDS,
)
from processing.audit.database_audits import (
    audit_shared_lot_fields,
    sample_shared_field_disagreements, 
    find_summaries_without_details,
    audit_referential_integrity, 
    audit_bid_record_counts, 
)

# ---------------------------------------------------------
# QUOTE_IDENTIFIER
# ---------------------------------------------------------

def quote_identifier(identifier: str) -> str:
    """Return the identifier quoted for use in SQL queries."""
    
    # Uses the standard way to escape a quote within a quoted identifier.
    return '"' + identifier.replace('"', '""') + '"'

# ---------------------------------------------------------
# CLASSIFY_COLUMN
# ---------------------------------------------------------

def classify_column(
        row_count: int,
        non_null_count: int,
        distinct_non_null_count: int,
        null_count: int,
) -> str:
    """Classify column variability without treating NULL as a value.
    
    A column can have a single observed non-null value but still have
    missing data. This is different from a strictly constant column.
    """

    # Check for empty table first, in which case it
    # isn't a constant or variable.
    if row_count == 0:
        return "empty_table"

    # All rows exist, but every value in the column is NULL.
    elif non_null_count == 0:
        return "all_null"

    # Only 1 distinct non-null value observed.
    elif distinct_non_null_count == 1:
        # Check if there's complete coverage of the one non-null value.
        if non_null_count == row_count:
            return "strict_constant"
        # If not, the column is constant only when the value is present.
        return "constant_when_present"

    else:
        # More than one distinct non-null value observed.
        return "variable_with_nulls" if null_count > 0 else "variable"

# ---------------------------------------------------------
# AUDIT_COLUMN_PROFILES
# ---------------------------------------------------------

def audit_column_profiles(
        conn: Connection,
        database_name: str,
        table_name: str,
        columns: list,
        row_count: int,
)-> list[dict]:
    """Profile NULL coverage and distinct-value counts for every column.

    The audit is descriptive: it does not assume columns are constant.
    It returns one dictionary per column for later reporting.
    """
    
    audit_results = []

    quoted_table_name = quote_identifier(table_name)

    for column in columns:

        # Accept either names from SQLAlchemy inspect().get_columns()
        # after extraction, or PRAGMA table_info() tuples (name at index 1).
        if isinstance(column, str):
            column_name = column
        elif isinstance(column, Mapping):
            column_name = column["name"]
        else:
            column_name = column[1]
        quoted_column_name = quote_identifier(column_name)

        # COUNT(column) ignores NULL; COUNT(DISTINCT column) counts
        # distinct non-NULL values. Row count is supplied by the runner.
        result = conn.execute(
            text(
                f"""
                SELECT
                    COUNT({quoted_column_name}),
                    COUNT(DISTINCT {quoted_column_name})
                FROM {quoted_table_name}
                """
            )
        ).one()

        non_null_count = result[0]
        distinct_non_null_count = result[1]

        # Derive missingness without fetching the underlying data rows.
        null_count = row_count - non_null_count

        classification = classify_column(
            row_count=row_count,
            non_null_count=non_null_count,
            distinct_non_null_count=distinct_non_null_count,
            null_count=null_count,
        )

        # One representative value is enough to compare monthly constants.
        # Never fetch every distinct value from high-cardinality columns.
        constant_value = None
        if distinct_non_null_count == 1:
            constant_value = conn.execute(text(
                f"SELECT {quoted_column_name} FROM {quoted_table_name} "
                f"WHERE {quoted_column_name} IS NOT NULL LIMIT 1"
            )).scalar_one()

        audit_results.append(
            {
                "database_name": database_name,
                "table_name": table_name,
                "column_name": column_name,
                "row_count": row_count,
                "non_null_count": non_null_count,
                "null_count": null_count,
                "distinct_non_null_count": distinct_non_null_count,
                "classification": classification,
                "constant_value": constant_value,
            }
        )

    return audit_results

# ---------------------------------------------------------
# COMBINE_COLUMN_PROFILES
# ---------------------------------------------------------

def combine_column_profiles(all_results):
    """Classify each physical column across every input, not month by month.

    Distinct counts cannot be added: the same value can occur in many files.
    Monthly counts plus each monthly constant's value are sufficient to prove
    whether a column is globally constant. For variable columns we report
    bounds for distinct counts rather than inventing an exact global count.
    """
    grouped = defaultdict(dict)
    for database_name, results in all_results.items():
        for profile in results["column_profiles"]:
            key = (profile["table_name"], profile["column_name"])
            grouped[key][database_name] = profile

    combined = []
    for (table_name, column_name), monthly in sorted(grouped.items()):
        profiles = list(monthly.values())
        rows = sum(p["row_count"] for p in profiles)
        non_null = sum(p["non_null_count"] for p in profiles)
        present = [p for p in profiles if p["non_null_count"] > 0]
        constants = {p["constant_value"] for p in present
                     if p["distinct_non_null_count"] == 1}
        # If any month is variable, the union is necessarily variable too.
        is_constant = (bool(present)
                       and all(p["distinct_non_null_count"] == 1 for p in present)
                       and len(constants) == 1)
        classification = classify_column(
            row_count=rows, non_null_count=non_null,
            distinct_non_null_count=0 if not present else (1 if is_constant else 2),
            null_count=rows - non_null,
        )
        lower = max([p["distinct_non_null_count"] for p in profiles] + [len(constants)])
        upper = sum(p["distinct_non_null_count"] for p in profiles)
        if is_constant:
            lower = upper = 1
        missing = sorted(set(all_results) - set(monthly))
        combined.append({
            "table_name": table_name, "column_name": column_name,
            "row_count": rows, "non_null_count": non_null,
            "null_count": rows - non_null,
            "classification": classification,
            "constant_value": next(iter(constants)) if is_constant else None,
            "distinct_count_lower_bound": lower,
            "distinct_count_upper_bound": upper,
            "missing_from_databases": missing,  
            "monthly_profiles": monthly,
        })
    return combined

# ---------------------------------------------------------
# AUDIT_AUCTION_ID_OVERLAP
# ---------------------------------------------------------

def audit_auction_id_overlap(auctions_by_database: dict[str, list]):

    sources_by_auction_id = {}

    for database_name, auctions in auctions_by_database.items():
        for auction in auctions:
            auction_id = auction["auction_id"]

            # Either gets the existing sources for this auction_id 
            # or creates a new empty dict.
            sources = sources_by_auction_id.setdefault(auction_id, {})

            # Populate the nested dictionary with the database name as the key
            # and the auction number as the value.
            sources[database_name] = auction["auction_number"]

    return {
        auction_id: sources
        for auction_id, sources in sorted(sources_by_auction_id.items())
        if len(sources) > 1
    }

# ----------------------------------------------------------------------
# AUDIT_DATABASE
# ----------------------------------------------------------------------

def audit_database(conn, database_name):
    """Collect audit results and profile evidence from one staging database."""

    results: dict[str, Any] = {
        "table_inventory": [],
        "column_profiles": [],
    }

    # Inspect the physical database to discover its tables and columns.
    inspector = inspect(conn)
    available_tables = set(inspector.get_table_names())

    # ------------------------------------------------------------------
    # 1. TABLE INVENTORY AND COLUMN PROFILE EVIDENCE
    # ------------------------------------------------------------------

    for table_name in TABLES_TO_AUDIT:

        if table_name not in available_tables:
            raise ValueError(
                f"{database_name}: missing required table {table_name}"
            )

        columns = inspector.get_columns(table_name)

        # Table names cannot be supplied as bound SQL parameters.
        # Quote the identifier before including it in the SQL statement.
        quoted_table_name = quote_identifier(table_name)

        stmt = text(
            f"SELECT COUNT(*) FROM {quoted_table_name}"
        )

        row_count = conn.execute(stmt).scalar_one()

        results["table_inventory"].append(
            {
                "table_name": table_name,
                "row_count": row_count,
                "column_count": len(columns),
            }
        )

        # Collect this database's evidence once. The cross-database
        # function will use it to determine overall column classifications.
        column_profiles = audit_column_profiles(
            conn=conn,
            database_name=database_name,
            table_name=table_name,
            columns=columns,
            row_count=row_count,
        )

        # extend() adds each profile to the existing list.
        # append() would instead add the entire list as one nested element.
        results["column_profiles"].extend(column_profiles)

    # ------------------------------------------------------------------
    # 2. SHARED LOT FIELD CONSISTENCY
    # ------------------------------------------------------------------

    shared_field_results = audit_shared_lot_fields(
        conn=conn,
        database_name=database_name,
        shared_fields=list(SHARED_LOT_FIELDS),
    )

    results["shared_lot_fields"] = shared_field_results

    # Retrieve examples only for fields with conflicting non-NULL values.
    # Fields with only asymmetric NULLs remain represented in the counts.
    disagreement_samples = {}

    for field_result in shared_field_results:

        if field_result["mismatch_count"] == 0:
            continue

        field_name = field_result["field_name"]

        if not isinstance(field_name, str):
            raise ValueError(
                f"Expected a shared field name, got {field_name!r}"
            )

        samples = sample_shared_field_disagreements(
            conn=conn,
            field_name=field_name,
            limit=5,
        )

        disagreement_samples[field_name] = samples

    results["shared_lot_fields_disagreement_samples"] = (
        disagreement_samples
    )

    # ------------------------------------------------------------------
    # 3. RELATIONSHIPS AND BID COUNTS
    # ------------------------------------------------------------------

    results["referential_integrity"] = audit_referential_integrity(
        conn=conn,
        database_name=database_name,
    )

    results["bid_record_counts"] = audit_bid_record_counts(
        conn=conn,
    )

    results["summaries_without_details"] = (
        find_summaries_without_details(conn)
    )

    # ------------------------------------------------------------------
    # 4. AUCTION IDENTIFIERS FOR CROSS-DATABASE COMPARISON
    # ------------------------------------------------------------------

    # Collect identifiers here while the database connection is open.
    # Overlap checking happens after all databases have been read.
    stmt = select(
        staging_auctions.c.auction_id,
        staging_auctions.c.auction_number,
    )

    auction_identifiers = []

    for row in conn.execute(stmt).mappings():
        auction_identifiers.append(dict(row))

    results["auction_identifiers"] = auction_identifiers

    return results


# ----------------------------------------------------------------------
# AUDIT_ALL_DATABASES
# ----------------------------------------------------------------------

def audit_all_databases(databases=None):
    """Collect each database's results, then perform cross-database checks."""

    # Use the project configuration unless the caller supplies a mapping.
    # Supplying a mapping is useful for tests or auditing selected months.
    if databases is None:
        databases = STAGING_DATABASES

    if not databases:
        raise ValueError("No staging databases configured")

    all_results = {}
    seen_paths = set()

    # ------------------------------------------------------------------
    # 1. COLLECT RESULTS FROM EACH DATABASE
    # ------------------------------------------------------------------

    for database_name, database_path in databases.items():
        path = Path(database_path).resolve()

        # Check existence before connecting so a missing input is reported
        # clearly rather than being mistaken for an empty database.
        if not path.is_file():
            raise FileNotFoundError(
                f"Staging database not found: {path}"
            )

        # Prevent the same input file from being counted under two labels.
        if path in seen_paths:
            raise ValueError(
                f"Input file configured more than once: {path}"
            )

        seen_paths.add(path)

        # mode=ro opens the staging file read-only.
        # uri=true tells SQLAlchemy to interpret SQLite URI options.
        database_uri = path.as_uri()

        engine = create_engine(
            f"sqlite:///{database_uri}?mode=ro&uri=true"
        )

        try:
            with engine.connect() as conn:
                database_results = audit_database(
                    conn=conn,
                    database_name=database_name,
                )

                # Store this database's entire results dictionary under
                # its report label, such as "month_01".
                all_results[database_name] = database_results

        finally:
            # Release pooled connections even if an audit raises an error.
            engine.dispose()

    # ------------------------------------------------------------------
    # 2. COMBINE COLUMN PROFILE EVIDENCE
    # ------------------------------------------------------------------

    combined_column_profiles = combine_column_profiles(all_results)

    # ------------------------------------------------------------------
    # 3. CHECK AUCTION IDS ACROSS DATABASES
    # ------------------------------------------------------------------

    auctions_by_database = {}

    for database_name, database_results in all_results.items():
        auctions_by_database[database_name] = (
            database_results["auction_identifiers"]
        )

    auction_overlaps = audit_auction_id_overlap(
        auctions_by_database
    )

    # ------------------------------------------------------------------
    # 4. RETURN MONTHLY EVIDENCE AND CROSS-DATABASE RESULTS
    # ------------------------------------------------------------------

    return {
        "databases": all_results,
        "column_profiles": combined_column_profiles,
        "auction_id_overlap": auction_overlaps,
    }

# ----------------------------------------------------------------------
# PRINT_ALL_DATABASE_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_all_database_audit_summary(results):
    """Print combined audit results, identifying sources of individual issues."""

    monthly_results = results["databases"]
    column_profiles = results["column_profiles"]

    print(
        f"\nSTAGING AUDIT ACROSS "
        f"{len(monthly_results)} DATABASES"
    )

    # ------------------------------------------------------------------
    # 1. TABLE ROW TOTALS
    # ------------------------------------------------------------------

    # Add each table's row counts across the monthly databases.
    # These are staging totals, so overlapping records are counted again.
    table_totals = Counter()

    for database_results in monthly_results.values():
        for table in database_results["table_inventory"]:
            table_name = table["table_name"]
            table_totals[table_name] += table["row_count"]

    print("\n1. TABLE ROW TOTALS (includes cross-file duplicates)")

    for table_name, row_count in sorted(table_totals.items()):
        print(f"  {table_name}: {row_count:,}")

    # ------------------------------------------------------------------
    # 2. COLUMN PROFILES ACROSS ALL INPUTS
    # ------------------------------------------------------------------

    print("\n2. COLUMN PROFILES ACROSS ALL INPUTS")

    classifications = (
        "empty_table",
        "all_null",
        "strict_constant",
        "constant_when_present",
        "variable_with_nulls",
        "variable",
    )

    constant_classifications = (
        "strict_constant",
        "constant_when_present",
    )

    for classification in classifications:

        # Select the profiles assigned to this global classification.
        matching_profiles = [
            profile
            for profile in column_profiles
            if profile["classification"] == classification
        ]

        print(
            f"\n  {classification.upper()}: "
            f"{len(matching_profiles)} columns"
        )

        for profile in matching_profiles:
            constant_value_text = ""

            if classification in constant_classifications:
                constant_value_text = (
                    f" | value: {profile['constant_value']!r}"
                )

            print(
                f"    {profile['table_name']}."
                f"{profile['column_name']}"
                f" | non-NULL: {profile['non_null_count']:,}"
                f"/{profile['row_count']:,}"
                f" | NULL: {profile['null_count']:,}"
                f"{constant_value_text}"
            )

    # A column can be constant within each month but have different values
    # between months. Show those differences explicitly.
    for profile in column_profiles:
        constant_values_by_database = {}

        for database_name, monthly_profile in (
            profile["monthly_profiles"].items()
        ):
            if monthly_profile["distinct_non_null_count"] == 1:
                constant_values_by_database[database_name] = (
                    monthly_profile["constant_value"]
                )

        distinct_constant_values = set(
            constant_values_by_database.values()
        )

        if len(distinct_constant_values) > 1:
            print(
                f"\n  CONSTANT VALUES DIFFER BY MONTH: "
                f"{profile['table_name']}."
                f"{profile['column_name']}"
            )

            for database_name, value in sorted(
                constant_values_by_database.items()
            ):
                print(f"    {database_name}: {value!r}")

    # An absent column is a schema difference, rather than a NULL value.
    for profile in column_profiles:
        missing_databases = profile["missing_from_databases"]

        if missing_databases:
            database_names = ", ".join(missing_databases)

            print(
                f"\n  SCHEMA GAP: "
                f"{profile['table_name']}."
                f"{profile['column_name']}"
                f" absent in {database_names}"
            )

    # ------------------------------------------------------------------
    # 3. SHARED LOT FIELD CONSISTENCY
    # ------------------------------------------------------------------

    print("\n3. SHARED LOT FIELD CONSISTENCY")

    shared_field_totals = defaultdict(Counter)

    count_fields = (
        "compared_lots",
        "match_count",
        "mismatch_count",
        "summary_only_count",
        "detail_only_count",
        "both_null_count",
    )

    issue_count_fields = (
        "mismatch_count",
        "summary_only_count",
        "detail_only_count",
    )

    # Combine each shared field's comparison counts across all databases.
    for database_results in monthly_results.values():
        for field_result in database_results["shared_lot_fields"]:
            field_name = field_result["field_name"]

            for count_field in count_fields:
                shared_field_totals[field_name][count_field] += (
                    field_result[count_field]
                )

    print(f"  Fields compared: {len(shared_field_totals)}")

    for field_name, counts in sorted(shared_field_totals.items()):

        has_issues = any(
            counts[count_field] > 0
            for count_field in issue_count_fields
        )

        if not has_issues:
            continue

        print(
            f"\n  {field_name}: "
            f"{counts['mismatch_count']:,} mismatches, "
            f"{counts['summary_only_count']:,} summary-only, "
            f"{counts['detail_only_count']:,} detail-only"
        )

        # Print at most five disagreement examples for this field across
        # all databases. Keep the database label beside each example.
        examples_printed = 0

        for database_name, database_results in monthly_results.items():
            samples_by_field = database_results[
                "shared_lot_fields_disagreement_samples"
            ]

            examples = samples_by_field.get(field_name, [])

            for example in examples:
                print(f"    {database_name}: {example}")
                examples_printed += 1

                if examples_printed >= 5:
                    break

            if examples_printed >= 5:
                break

    # ------------------------------------------------------------------
    # 4. RELATIONSHIPS AND BID COUNTS
    # ------------------------------------------------------------------

    print("\n4. RELATIONSHIPS AND BID COUNTS")

    integrity_totals = Counter()
    bid_count_totals = Counter()

    for database_name, database_results in monthly_results.items():

        integrity_results = database_results["referential_integrity"]

        for check_name, issue_count in integrity_results.items():

            # This entry identifies the source; it is not a numeric count.
            if check_name == "database_name":
                continue

            integrity_totals[check_name] += issue_count

            if issue_count:
                print(
                    f"  {database_name}: "
                    f"{check_name} = {issue_count:,}"
                )

        # Counter.update() adds the numeric values for matching keys.
        bid_results = database_results["bid_record_counts"]
        bid_count_totals.update(bid_results)

        mismatch_count = bid_results["bid_count_mismatches"]

        if mismatch_count:
            print(
                f"  {database_name}: "
                f"bid-count mismatches = {mismatch_count:,}"
            )

        # Show up to ten missing-detail records from each affected database.
        missing_details = database_results["summaries_without_details"]

        for missing_detail in missing_details[:10]:
            print(
                f"    {database_name}: "
                f"missing detail {missing_detail}"
            )

    print("\n  Combined relationship counts:")

    for check_name, issue_count in sorted(integrity_totals.items()):
        print(f"    {check_name}: {issue_count:,}")

    if not any(integrity_totals.values()):
        print("  No relationship/coverage issues found.")

    print(
        f"  Histories checked: "
        f"{bid_count_totals['histories_checked']:,}"
    )

    print(
        f"  Bid-count mismatches: "
        f"{bid_count_totals['bid_count_mismatches']:,}"
    )

    # ------------------------------------------------------------------
    # 5. CROSS-DATABASE AUCTION ID OVERLAP
    # ------------------------------------------------------------------

    print("\n5. CROSS-DATABASE AUCTION ID OVERLAP")

    overlaps = results["auction_id_overlap"]

    print(
        f"  Auction IDs present in multiple files: "
        f"{len(overlaps):,}"
    )

    for auction_id, sources in sorted(overlaps.items()):
        source_labels = []

        for database_name, auction_number in sorted(sources.items()):
            source_labels.append(
                f"{database_name} ({auction_number})"
            )

        source_description = ", ".join(source_labels)

        print(f"  {auction_id}: {source_description}")

if __name__ == "__main__":
    results = audit_all_databases()
    print_all_database_audit_summary(results)
