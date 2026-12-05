
# Validation and Normalization Rules

| Data or concern | Normalization rule | Validation rule |
|---|---|---|
| **Source missing values** | Convert documented source placeholders for missing data to SQL `NULL`. Preserve legitimate zeros and false values. | Required fields must not be `NULL`. Optional fields may be `NULL`. Do not assume every empty string or placeholder has the same meaning across fields. |
| **Identifiers** | Convert numeric identifiers to `INTEGER` when their formatting has no meaning. Preserve identifiers requiring exact character sequences as `TEXT`. | Required identifiers must be present. Source IDs defined as positive integers must be greater than zero. Do not round fractional values into valid identifiers. |
| **Booleans** | Convert recognized source representations to integer `0` or `1` using an explicit mapping. Preserve missing values as `NULL` when allowed. | Accept only `0`, `1`, or permitted `NULL` values after normalization. Flag unrecognized source values instead of treating them as false. |
| **Money** | Convert each monetary field to the unit specified in the Monetary Value Conventions table. Use decimal arithmetic and round half up when conversion requires rounding. | The normalized value must be an integer. Enforce field-specific bounds, including whether zero or negative amounts are allowed. Column suffixes must match the stored unit: `_dollars` or `_cents`. |
| **Counts** | Convert valid whole-number representations to integers without changing their magnitude. | Counts must be nonnegative integers. Reject fractional and negative counts; do not round them into valid counts. |
| **Elapsed durations** | Convert to the unit named by the column, such as `_seconds` or `_milliseconds`, using a documented rounding rule if needed. | Values must be nonnegative integers. Missing values are allowed only where the field permits them. |
| **Time differences** | Calculate using the subtraction order defined for the field and store in the named unit. | Positive, zero, and negative values are allowed where the field definition supports them. Check that the sign agrees with the defined subtraction order. |
| **Nonmonetary decimals** | Convert valid numeric representations to `REAL`. Convert percentage-based rates to the chosen scale consistently—for example, 15% to `0.15` if stored as a proportion. | Values must be finite numbers and satisfy field-specific bounds. Do not impose a universal `0–1` limit on ratios or rates. |
| **Timestamps** | Parse using the documented source format and time zone, convert to UTC, and store using one fixed format and precision, such as `YYYY-MM-DDTHH:MM:SS.sssZ`. | Values must represent valid timestamps. Flag timestamps whose time zone cannot be established. Check chronological relationships where required by the field definitions. |
| **Calendar dates** | Parse documented source formats and store as `YYYY-MM-DD`, without adding a time or converting time zones. | Values must represent actual calendar dates. Validate date order where applicable. |
| **Categories** | Apply documented rules for whitespace, capitalization, aliases, and source priority. | Check standardized values against an allowed set when one exists. Flag unrecognized values for review rather than assigning an unrelated category. |
| **Other text** | Preserve source text unless a field-specific transformation is documented. | Enforce required values and any defined format restrictions. Do not apply blanket transformations that could change identifiers or descriptive content. |

## Rules for building the processed database

| Concern | Rule |
|---|---|
| **Source traceability** | Each imported collection run must retain its source database filename and source collection run ID. The pair `(source_db, source_collection_run_id)` must be unique. |
| **Collection run ID mapping** | Assign processed collection run IDs and use the resulting source-to-processed mapping when assigning `collection_run_id` to dependent records. Do not assume IDs from separate staging databases are globally unique. |
| **Record uniqueness** | Enforce the documented key for each processed table. Detect duplicate source records and apply a documented resolution rule before insertion. |
| **Referential integrity** | Every required foreign key must reference an existing processed record. Validate relationships after import. |
| **Summary/detail consolidation** | Match lot summary and detail records using the documented lot key. Retain lots that have only one of these records, leaving unavailable optional fields as `NULL`. |
| **Conflicting source fields** | Compare overlapping summary and detail values. Resolve differences using field-specific source-priority rules and report conflicts. Do not apply one source preference to every field automatically. |
| **Derived fields** | Document each field’s inputs, calculation, unit, and handling of missing inputs. Validate the result against its definition. |
| **Record accounting** | Reconcile source records with processed records, merges, exclusions, and failures. Every in-scope lot must be accounted for, including lots with missing related records. |
| **Validation failures** | Report the source database, record identifier, field, problematic value, and reason. Do not silently discard records or replace invalid values with plausible defaults. |
| **Import acceptance** | Stop the affected import when a failure would break required keys, relationships, or required field rules. Optional invalid values may become `NULL` only when a documented field rule permits that treatment and the issue is reported. |

## Time-Specific Rules

| Concern | Rule |
|---|---|
| Source timestamps | Require valid `YYYY-MM-DDTHH:MM:SS.sssZ` text. |
| Parsing | Return an aware UTC `datetime` for comparisons. |
| Collection timestamps | Store the validated original UTC string. |
| Auction/lot timestamps | Convert to `America/Los_Angeles`; store full text with milliseconds and a numeric offset. |
| Completed auction range | Require `opening <= closing < response collection time`. |
| Actual lot close | When populated, require `actual close < response collection time`. |
| Expected lot close | Preserve separately; do not automatically require it to precede actual close or collection. |
| Missing optional timestamps | Preserve as `None`/SQL `NULL`; reject invalid populated values. |
| Calendar dates | Validate real dates; compare expected/actual closing days after Henderson conversion. |