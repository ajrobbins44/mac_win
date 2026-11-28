from typing import Any
from collections import Counter

from sqlalchemy.engine import Connection
from sqlalchemy import (
    func,
    inspect,
    select,
    text
)

from processing.audit.general_audits import (
    combine_column_profiles,
    audit_column_profiles,
    audit_referential_integrity,
)

from processing.audit.helpers import (
    quote_identifier,
    collect_all_database_audits
)

from processing.constants import (
    STAGING_DATABASES,
    TABLES_TO_AUDIT
)

# ---------------------------------------------------------
# AUDIT_GENERAL_DATA
# ---------------------------------------------------------

def audit_general_data(conn, database_name):
    """Collect audit results and profile evidence from one staging database."""

    # Store the audit findings for one month under
    # a descriptive key with nested dictionaries or
    # arrays to hold its values.
    results = {
        "database_name": database_name,
        "table_inventory": [],
        "column_profiles": [],
        "referential_integrity": {},
    }

    # Inspect the physical database to discover its tables and columns.
    inspector = inspect(conn)

    # ------------------------------------------------------------------
    # 1. TABLE INVENTORY AND COLUMN PROFILE EVIDENCE
    # ------------------------------------------------------------------

    for table_name in TABLES_TO_AUDIT:

        # Raise an error if a required staging table is 
        # missing so an incomplete schema isn't mistaken 
        # for a successfully audited database.
        if not inspector.has_table(table_name):
            raise ValueError(
                f"Missing table in {database_name}: {table_name}"
            )

        # Table names cannot be supplied as bound SQL parameters.
        # Quote the identifier before including it in the SQL statement.
        quoted_table_name = quote_identifier(table_name)

        stmt = text(
            f"SELECT COUNT(*) FROM {quoted_table_name}"
        )

        row_count = conn.execute(stmt).scalar_one()

        # Extract the column names from inspector metadata
        # for audit_column_profiles().
        columns = [
            column["name"]
            for column in inspector.get_columns(table_name)
        ]

        # Append one dictionary for this table to the table inventory list.
        results["table_inventory"].append(
            {
                "database_name": database_name,
                "table_name": table_name,
                "row_count": row_count,
                "column_count": len(columns),
            }
        )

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
    # 2. REFERENTIAL INTEGRITY
    # ------------------------------------------------------

    # Identify missing parent records or incomplete endpoint
    # coverage.
    results["referential_integrity"] = (
        audit_referential_integrity(
            conn=conn,
            database_name=database_name,
        )
    )

    return results

# ----------------------------------------------------------------------
# AUDIT_GENERAL_ACROSS_DATABASES
# ----------------------------------------------------------------------

def audit_general_across_databases(databases=None):
    """Collect general audit findings and combine column profiles."""

    if databases is None:
        databases = STAGING_DATABASES

    monthly_results = collect_all_database_audits(
        databases=databases,
        audit_function=audit_general_data,
    )

    combined_profiles = combine_column_profiles(
        monthly_results
    )

    return {
        "databases": monthly_results,
        "column_profiles": combined_profiles,
    }

# ----------------------------------------------------------------------
# PRINT_GENERAL_AUDIT_SUMMARY
# ----------------------------------------------------------------------

def print_general_audit_summary(results):
    """Print table inventory, column profiles, and relationship checks."""

    monthly_results = results["databases"]
    column_profiles = results["column_profiles"]

    print(f"\n{'=' * 65}")
    print(
        f"GENERAL STAGING AUDIT ACROSS "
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
        print(f"  {table_name}: {row_count:,}")

    # ------------------------------------------------------------------
    # 2. COLUMN PROFILES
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
        matching_profiles = [
            profile
            for profile in column_profiles
            if profile["classification"] == classification
        ]

        print(
            f"\n  {classification.upper()}: "
            f"{len(matching_profiles)} columns"
        )

        # List every column, including fully populated variable columns.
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
    # 2A. MONTHLY CONSTANT DIFFERENCES
    # ------------------------------------------------------------------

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

        distinct_values = set(
            constant_values_by_database.values()
        )

        if len(distinct_values) <= 1:
            continue

        print(
            f"\n  CONSTANT VALUES DIFFER BY MONTH: "
            f"{profile['table_name']}."
            f"{profile['column_name']}"
        )

        for database_name, value in sorted(
            constant_values_by_database.items()
        ):
            print(f"    {database_name}: {value!r}")

    # ------------------------------------------------------------------
    # 2B. SCHEMA GAPS
    # ------------------------------------------------------------------

    for profile in column_profiles:
        missing_databases = profile["missing_from_databases"]

        if not missing_databases:
            continue

        database_names = ", ".join(sorted(missing_databases))

        print(
            f"\n  SCHEMA GAP: "
            f"{profile['table_name']}."
            f"{profile['column_name']}"
            f" absent in {database_names}"
        )

    # ------------------------------------------------------------------
    # 3. REFERENTIAL INTEGRITY
    # ------------------------------------------------------------------

    print("\n3. REFERENTIAL INTEGRITY AND RECORD COVERAGE")

    integrity_totals = Counter()

    for database_name, database_results in monthly_results.items():
        integrity_results = database_results[
            "referential_integrity"
        ]

        for check_name, issue_count in integrity_results.items():

            if check_name == "database_name":
                continue

            integrity_totals[check_name] += issue_count

            if issue_count:
                print(
                    f"  {database_name}: "
                    f"{check_name} = {issue_count:,}"
                )

    print("\n  Combined relationship counts:")

    for check_name, issue_count in sorted(
        integrity_totals.items()
    ):
        print(f"    {check_name}: {issue_count:,}")

    if not any(integrity_totals.values()):
        print("\n  No relationship/coverage issues found.")

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():

    results = audit_general_across_databases()
    print_general_audit_summary(results)

    print(
        f"\nCompleted general audits for "
        f"{len(results['databases'])} staging databases."
    )

if __name__ == "__main__":
    main()