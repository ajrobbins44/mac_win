from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import create_engine, inspect, select

from database.staging_tables import staging_auctions

from processing.constants import (
    STAGING_DATABASES,
    TABLES_TO_AUDIT,
    SHARED_LOT_FIELDS,
)

from processing.audit.database_audits import (
    audit_shared_lot_fields,
    sample_shared_field_disagreements,
    audit_referential_integrity,
    find_summaries_without_details,
    audit_bid_record_counts,
)

from processing.audit.cross_database_audits import (
    audit_column_profiles,
    combine_column_profiles,
    audit_auction_id_overlap,
)

# ------------------------------------------------------
# AUDIT_DATABASE
# ------------------------------------------------------

def audit_database(
    conn,
    database_name: str,
) -> dict:
    """Run database-level checks and collect evidence for cross-database audits.

    Use the caller's read-only connection. Return this database's results
    for later aggregation and reporting.
    """

    inspector = inspect(conn)

    # Store the audit findings for one month under 
    # a descriptive key with nested dictionaries or
    # arrays to hold its values.
    results = {
        "database_name": database_name,
        "table_inventory": [],
        "column_profiles": [],
        "shared_lot_fields": [],
        "referential_integrity": {},
        "bid_record_counts": {},
        "auction_identifiers": [],
    }

    # ------------------------------------------------------
    # 1. TABLE INVENTORY AND COLUMN PROFILE EVIDENCE
    # ------------------------------------------------------

    for table_name in TABLES_TO_AUDIT:

        # Fail explicitly if a required staging table is missing.
        # Otherwise, an incomplete schema could be mistaken for
        # a successfully audited database.
        if not inspector.has_table(table_name):
            raise ValueError(
                f"Missing table in {database_name}: {table_name}"
            )

        # Table names cannot be passed as ordinary SQL parameters.
        # SQLAlchemy's identifier preparer safely quotes the name.
        quoted_table_name = (
            conn.dialect.identifier_preparer.quote(table_name)
        )

        # COUNT(*) counts rows without loading them into Python.
        row_count = conn.exec_driver_sql(
            f"SELECT COUNT(*) FROM {quoted_table_name}"
        ).scalar_one()

        # Inspector returns metadata dictionaries. Extract the
        # column names for audit_column_profiles().
        columns = [
            column["name"]
            for column in inspector.get_columns(table_name)
        ]

        # Append one dictionary for this table to the table inventory list.
        results["table_inventory"].append({
            "database_name": database_name,
            "table_name": table_name,
            "row_count": row_count,
            "column_count": len(columns),
        })

        # Profile every column's NULL frequency, distinct values,
        # and classification (constant, variable, etc.).
        column_results = audit_column_profiles(
            conn=conn,
            database_name=database_name,
            table_name=table_name,
            columns=columns,
            row_count=row_count,
        )

        # Each helper function result is a list of dictionaries.
        # Extend adds each dictionary from the column_results list 
        # to the column_profiles list.
        results["column_profiles"].extend(column_results)

    # ------------------------------------------------------
    # 2. SHARED LOT FIELD CONSISTENCY
    # ------------------------------------------------------

    # Compare observations from the summary and detail
    # endpoints for lots present in both tables.
    #
    # Mismatches and asymmetric NULL values are reported
    # separately because they have different implications.
    results["shared_lot_fields"] = audit_shared_lot_fields(
        conn=conn,
        database_name=database_name,
        shared_fields=list(SHARED_LOT_FIELDS),
    )

    # ------------------------------------------------------
    # 2A. SHARED FIELD DISAGREEMENT DIAGNOSTICS
    # ------------------------------------------------------

    # Aggregate counts only identify how frequently shared 
    # fields disagree.
    #
    # Find actual conflicting values by identifying fields 
    # with at least one non-NULL value mismatch.

    # Extract field names that have at least one mismatch that needs a
    # follow-up query to retrieve sample rows for each mismatched field.
    mismatched_fields = [
        result["field_name"]
        for result in results["shared_lot_fields"]
        if int(result["mismatch_count"]) > 0
    ]

    results["shared_lot_fields_disagreement_samples"] = {}
    
    # Only list up to 10 examples per field to avoid overwhelming output.
    for field_name in mismatched_fields:
        samples = sample_shared_field_disagreements(
            conn,
            str(field_name),
            limit=10,
        )

        # Save samples inside the nested dictionary for the current field.
        results["shared_lot_fields_disagreement_samples"][field_name] = samples

    # ------------------------------------------------------
    # 3. REFERENTIAL INTEGRITY
    # ------------------------------------------------------

    # Identify missing parent records, incomplete endpoint
    # coverage, and conflicting auction IDs.
    #
    # A missing counterpart is not automatically a crawler
    # failure; interpretation occurs after auditing.
    results["referential_integrity"] = (
        audit_referential_integrity(
            conn=conn,
            database_name=database_name,
        )
    )

    # ------------------------------------------------------
    # 3A. INVESTIGATE MISSING LOT DETAILS
    # ------------------------------------------------------

    # The referential integrity audit reports how many lot
    # summaries lack corresponding detail records. 
    #
    # This diagnostic query retrieves the identifiers of
    # those summaries.
    #
    # No staging records are modified.

    # Retrieve the summaries that lack corresponding detail records
    # as a list of dictionaries for each summary.
    results["summaries_without_details"] = (
        find_summaries_without_details(conn)
    )

    # ------------------------------------------------------
    # 4. BID HISTORY CONSISTENCY
    # ------------------------------------------------------

    # Compare each successful bid-history response's
    # observed_bid_record_count against the actual number
    # of bid events stored for that lot.
    results["bid_record_counts"] = (
        audit_bid_record_counts(conn)
    )

    # ------------------------------------------------------
    # 5. AUCTION IDENTIFIERS
    # ------------------------------------------------------
    
    stmt = select(
        staging_auctions.c.auction_id,
        staging_auctions.c.auction_number,
    )

    results["auction_identifiers"] = [
        dict(row)
        for row in conn.execute(stmt).mappings()
    ]

    # Return the complete results dictionary for one monthly database audit.
    return results

# ----------------------------------------------------------------------
# AUDIT_ALL_DATABASES
# ----------------------------------------------------------------------

def audit_all_databases(databases=None):
    """Collect monthly evidence and calculate cross-database results."""

    if databases is None:
        databases = STAGING_DATABASES

    if not databases:
        raise ValueError("No staging databases configured")

    monthly_results = {}
    seen_paths = set()

    # ------------------------------------------------------------------
    # 1. COLLECT EVIDENCE FROM EACH DATABASE
    # ------------------------------------------------------------------

    for database_name, database_path in databases.items():
        path = Path(database_path).resolve()

        if not path.is_file():
            raise FileNotFoundError(
                f"Staging database not found: {path}"
            )

        # Avoid counting the same file twice under different report labels.
        if path in seen_paths:
            raise ValueError(
                f"Input file configured more than once: {path}"
            )

        seen_paths.add(path)

        # Open the source file read-only.
        database_uri = path.as_uri()

        engine = create_engine(
            f"sqlite:///{database_uri}?mode=ro&uri=true"
        )

        try:
            with engine.connect() as conn:
                monthly_results[database_name] = audit_database(
                    conn=conn,
                    database_name=database_name,
                )

        finally:
            engine.dispose()

    # ------------------------------------------------------------------
    # 2. CLASSIFY COLUMNS ACROSS ALL DATABASES
    # ------------------------------------------------------------------

    # Reuse the profile evidence already collected above.
    combined_profiles = combine_column_profiles(monthly_results)

    # ------------------------------------------------------------------
    # 3. FIND AUCTION IDS PRESENT IN MULTIPLE DATABASES
    # ------------------------------------------------------------------

    auctions_by_database = {}

    for database_name, database_results in monthly_results.items():
        auctions_by_database[database_name] = (
            database_results["auction_identifiers"]
        )

    auction_overlaps = audit_auction_id_overlap(
        auctions_by_database
    )

    # Store cross-database findings once, alongside the monthly evidence.
    return {
        "databases": monthly_results,
        "column_profiles": combined_profiles,
        "auction_id_overlap": auction_overlaps,
    }

# ----------------------------------------------------------------------
# PRINT_ALL_DATABASE_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_all_database_audit_summary(results):
    """Print combined findings, identifying databases with individual issues."""

    monthly_results = results["databases"]
    column_profiles = results["column_profiles"]

    print(f"\n{'=' * 65}")
    print(
        f"STAGING AUDIT ACROSS "
        f"{len(monthly_results)} DATABASES"
    )
    print("=" * 65)

    # ------------------------------------------------------------------
    # 1. TABLE ROW TOTALS
    # ------------------------------------------------------------------

    table_totals = Counter()

    for database_results in monthly_results.values():
        for table in database_results["table_inventory"]:
            table_name = table["table_name"]
            table_totals[table_name] += table["row_count"]

    print("\n1. TABLE ROW TOTALS")
    print("  Totals include records repeated across database files.")

    for table_name, row_count in sorted(table_totals.items()):
        print(f"  {table_name}: {row_count:,} rows")

    # ------------------------------------------------------------------
    # 2. COLUMN PROFILES ACROSS ALL DATABASES
    # ------------------------------------------------------------------

    print("\n2. COLUMN PROFILES ACROSS ALL DATABASES")
    print(f"  Table/column pairs profiled: {len(column_profiles):,}")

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

        matching_profiles = [
            profile
            for profile in column_profiles
            if profile["classification"] == classification
        ]

        print(
            f"\n  {classification.upper()}: "
            f"{len(matching_profiles):,} columns"
        )

        # Fully populated variable columns are counted above.
        # Individual listings focus on other classifications.
        if classification == "variable":
            continue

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

    # ------------------------------------------------------------------
    # 2A. CONSTANT VALUES THAT DIFFER BETWEEN DATABASES
    # ------------------------------------------------------------------

    # Monthly constants do not necessarily imply a global constant.
    # For example, January may contain only 0 and February only 1.
    print("\n  CONSTANT VALUES THAT DIFFER BETWEEN DATABASES")

    differing_constants_found = False

    for profile in column_profiles:
        constant_values_by_database = {}

        for database_name, monthly_profile in (
            profile["monthly_profiles"].items()
        ):
            if monthly_profile["distinct_non_null_count"] == 1:
                constant_values_by_database[database_name] = (
                    monthly_profile["constant_value"]
                )

        distinct_values = set(
            constant_values_by_database.values()
        )

        if len(distinct_values) <= 1:
            continue

        differing_constants_found = True

        print(
            f"    {profile['table_name']}."
            f"{profile['column_name']}:"
        )

        for database_name, value in sorted(
            constant_values_by_database.items()
        ):
            print(f"      {database_name}: {value!r}")

    if not differing_constants_found:
        print("    None")

    # ------------------------------------------------------------------
    # 2B. SCHEMA GAPS
    # ------------------------------------------------------------------

    # An absent column is different from a column containing NULL values.
    print("\n  COLUMNS MISSING FROM SOME DATABASES")

    schema_gaps_found = False

    for profile in column_profiles:
        missing_databases = profile["missing_from_databases"]

        if not missing_databases:
            continue

        schema_gaps_found = True
        database_names = ", ".join(sorted(missing_databases))

        print(
            f"    {profile['table_name']}."
            f"{profile['column_name']}"
            f" | absent in: {database_names}"
        )

    if not schema_gaps_found:
        print("    None")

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

    # Add each field's counts across the monthly databases.
    for database_results in monthly_results.values():
        for field_result in database_results["shared_lot_fields"]:
            field_name = field_result["field_name"]

            for count_field in count_fields:
                shared_field_totals[field_name][count_field] += (
                    int(field_result[count_field])
                )

    print(f"  Fields compared: {len(shared_field_totals):,}")

    shared_field_issues_found = False

    for field_name, counts in sorted(shared_field_totals.items()):

        has_issues = any(
            counts[count_field] > 0
            for count_field in issue_count_fields
        )

        if not has_issues:
            continue

        shared_field_issues_found = True

        print(
            f"\n  {field_name}:"
            f"\n    Compared lots: {counts['compared_lots']:,}"
            f"\n    Value mismatches: {counts['mismatch_count']:,}"
            f"\n    Summary-only values: {counts['summary_only_count']:,}"
            f"\n    Detail-only values: {counts['detail_only_count']:,}"
        )

        # Examples describe non-NULL value conflicts only.
        # Limit output to five examples per field across all databases.
        if counts["mismatch_count"] == 0:
            continue

        print("    Value mismatch examples:")

        examples_printed = 0
        example_limit = 5

        for database_name, database_results in monthly_results.items():
            samples_by_field = database_results[
                "shared_lot_fields_disagreement_samples"
            ]

            examples = samples_by_field.get(field_name, [])

            for example in examples:
                print(f"      {database_name}: {example}")
                examples_printed += 1

                if examples_printed >= example_limit:
                    break

            if examples_printed >= example_limit:
                break

        if examples_printed == 0:
            print("      No samples collected.")

    if not shared_field_issues_found:
        print("  No value mismatches or asymmetric NULLs found.")

    # ------------------------------------------------------------------
    # 4. REFERENTIAL INTEGRITY AND RECORD COVERAGE
    # ------------------------------------------------------------------

    print("\n4. REFERENTIAL INTEGRITY AND RECORD COVERAGE")

    integrity_totals = Counter()
    relationship_issues_found = False

    # Keep the source database visible for any nonzero issue counts.
    for database_name, database_results in monthly_results.items():
        integrity_results = database_results["referential_integrity"]

        for check_name, issue_count in integrity_results.items():

            if check_name == "database_name":
                continue

            issue_count = int(issue_count)
            integrity_totals[check_name] += issue_count

            if issue_count > 0:
                relationship_issues_found = True

                print(
                    f"  {database_name}: "
                    f"{check_name} = {issue_count:,}"
                )

    if not relationship_issues_found:
        print("  No relationship or coverage issues found.")

    print("\n  Combined counts:")

    for check_name, issue_count in sorted(integrity_totals.items()):
        print(f"    {check_name}: {issue_count:,}")

    # ------------------------------------------------------------------
    # 4A. SUMMARIES WITHOUT DETAILS
    # ------------------------------------------------------------------

    print("\n  MISSING LOT DETAIL EXAMPLES")

    missing_details_found = False
    missing_detail_limit = 10

    for database_name, database_results in monthly_results.items():
        missing_details = database_results["summaries_without_details"]

        if not missing_details:
            continue

        missing_details_found = True

        print(
            f"    {database_name}: "
            f"{len(missing_details):,} summaries without details"
        )

        for lot in missing_details[:missing_detail_limit]:
            print(
                f"      lot_id={lot['lot_id']}, "
                f"auction_id={lot['auction_id']}, "
                f"lot_number={lot['lot_number']}, "
                f"collection_run_id={lot['collection_run_id']}"
            )

        remaining_count = len(missing_details) - missing_detail_limit

        if remaining_count > 0:
            print(
                f"      {remaining_count:,} additional records "
                f"retained in the results."
            )

    if not missing_details_found:
        print("    None")

    # ------------------------------------------------------------------
    # 5. BID RECORD CONSISTENCY
    # ------------------------------------------------------------------

    print("\n5. BID RECORD CONSISTENCY")

    bid_count_totals = Counter()

    for database_name, database_results in monthly_results.items():
        bid_results = database_results["bid_record_counts"]

        # Counter.update() adds values belonging to the same count key.
        bid_count_totals.update(bid_results)

        mismatch_count = bid_results["bid_count_mismatches"]

        if mismatch_count > 0:
            print(
                f"  {database_name}: "
                f"{mismatch_count:,} bid-count mismatches"
            )

    print(
        f"  Histories checked: "
        f"{bid_count_totals['histories_checked']:,}"
    )

    print(
        f"  Bid-count mismatches: "
        f"{bid_count_totals['bid_count_mismatches']:,}"
    )

    # ------------------------------------------------------------------
    # 6. CROSS-DATABASE AUCTION ID OVERLAP
    # ------------------------------------------------------------------

    print("\n6. CROSS-DATABASE AUCTION ID OVERLAP")

    overlaps = results["auction_id_overlap"]

    print(
        f"  Auction IDs present in multiple databases: "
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

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():
    """Run the staging audits and print one combined report."""

    results = audit_all_databases()

    # Display combined findings, retaining database labels for issues.
    print_all_database_audit_summary(results)

    database_count = len(results["databases"])

    print(
        f"\nCompleted audits for "
        f"{database_count} staging databases."
    )

if __name__ == "__main__":
    main()

