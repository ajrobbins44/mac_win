
## Validation and Normalization Rules

### Identifiers

| Concern | Rule |
|---|---|
| Storage | Store numeric source IDs as SQLite INTEGER. Store alphanumeric identifiers and identifiers with meaningful leading zeros as TEXT. |
| Numeric validation | Require positive integers for source IDs such as auction_id and lot_id. Reject missing, fractional, zero, negative, and Boolean values. |
| Text validation | Require nonempty text for identifiers such as auction_number and lot_number. Trim surrounding whitespace and preserve leading zeros and meaningful characters. |
| Primary keys | Preserve source auction_id and lot_id as the corresponding processed primary keys. Generate processed collection-run IDs separately. |
| Uniqueness | Enforce uniqueness only where established. lot_number is not globally unique; auction_id must be repeatable in auction_lots because an auction contains multiple lots. |
| Source agreement | Match summary and detail observations by lot_id. Require their auction_id and normalized lot_number values to agree before consolidation. Do not resolve identifier disagreements using source preference. |
| Consolidation | Produce one processed row per eligible lot_id, including lots available from only one endpoint. Repeated observations of the same lot are not separate lots. |
| Parent relationships | Each processed lot must reference a retained processed auction through auction_id. Apply the same auction eligibility and scope exclusions to associated lots and bidding records. |
| Reruns | Update an existing record using its primary key rather than inserting a duplicate. |
| Import verification | Compare expected eligible staging keys with processed keys for the import. Report missing and unexpected keys; matching counts alone are insufficient. |

### Provenance

| Concern | Rule |
|---|---|
| Source database | Store the input staging SQLite filename as collection_runs.source_db. |
| Source collection run | Preserve the staging run ID as collection_runs.source_collection_run_id. The pair (source_db, source_collection_run_id) must be unique. |
| Processed collection run | Generate a processed collection_run_id. Use the current source file’s run_id_map to translate staging run references into processed references. |
| Auction provenance | Store the mapped collection_run_id on each processed auction so its selected source observation can be located. |
| Lot provenance | Omit lot-level collection-run references from processed storage. Retain lot_id and auction_id to support locating the corresponding staging observations. Parent auction provenance identifies the auction observation, not necessarily the lot endpoint runs. |
| Endpoint differences | Preserve summary and detail provenance separately in staging. Do not require their run IDs or response collection times to match. |
| Collection timestamps | Keep original UTC collection timestamps in staging. Where retained in processed tables, convert to Henderson time with milliseconds and a numeric offset, and use a _local destination name. |
| Validation before omission | Use each lot endpoint’s collection timestamp to validate its populated actual closing time before omitting the collection timestamp from processed storage. |
| Source selection | Document preferred-source, fallback, and conflict rules for consolidated fields. Retaining a processed value does not erase the supporting staging observations. |
| Traceability limits | When overlapping source files or multiple observations make the contributing source ambiguous, record the selection in the mapping or processing report. Do not assume parent auction provenance identifies every contributing lot observation. |
| Error reporting | Include the source database, endpoint/table, record identifier, and reason in processing validation errors. |
| Source preservation | Keep staging observations unchanged when normalizing, consolidating, excluding, or correcting processed records. Document any approved corrections. |

### Timestamps

| Concern | Rule |
|---|---|
| Source validation | Require the documented source UTC timestamp format and a valid date and time. Use the format check and datetime.fromisoformat() together. |
| Time-zone awareness | Parse source timestamps into timezone-aware datetime objects before comparisons or conversion. |
| Instant comparisons | Express both datetimes in UTC when comparing instants or calculating elapsed time. |
| Collection timestamp storage | Preserve original UTC collection timestamps in staging. Where retained in processed storage, convert to America/Los_Angeles with milliseconds and the numeric UTC offset; use a _local column name. |
| Auction and lot timestamp storage | Convert retained auction and lot event timestamps to America/Los_Angeles. Store ISO 8601 text with milliseconds and the numeric UTC offset; use _local column names. |
| Precision | Retain exactly three fractional-second digits in stored timestamps using timespec="milliseconds". |
| Missing values | Preserve None as SQL NULL for optional fields. Reject invalid populated timestamps and missing required timestamps. |

### Calendar dates

| Concern | Rule |
|---|---|
| Storage | Store as SQLite TEXT in YYYY-MM-DD format. |
| Validation | Require an actual calendar date, not just a matching text pattern. |
| Source timestamp | If the source encodes the date as a timestamp, validate that timestamp before extracting its date. |
| Time-zone conversion | Extract the calendar date using the field’s documented interpretation. For abandon_date, preserve the source calendar date without Henderson conversion. |
| Missing values | Preserve NULL when permitted. Reject invalid populated values rather than replacing them with a guessed date. |
| Corrections | Do not calculate replacement dates from a general pickup policy or another field without a confirmed correction rule. |
| Meaning | A calendar date does not establish an exact deadline hour. Do not add midnight or an end-of-day cutoff. |
| Disagreements | Preserve the selected source value and document unresolved discrepancies. |

## Design Rules

### Prediction Time Features and Eligibility

| Concern | Rule |
|---|---|
| Information availability | Use a value as a predictor only when its availability at or before the prediction checkpoint is established. A value’s presence in a historical response does not establish when it became available. |
| Outcome information | Exclude actual closing time, actual duration, final winning bid, final bid totals, and other eventual outcomes from earlier-time predictors for that lot. Retain them where needed for labels, eligibility checks, or retrospective analysis. |
| Bid-event cutoff | Calculate checkpoint features using only usable bid events timestamped at or before the checkpoint. Exclude later events. |
| Schedule interpretation | Establish which fields represent bidding start and scheduled lot close before calculating durations or checkpoints. Do not assume auction launch equals bidding start or that auction close equals scheduled lot close. |
| Schedule updates | Use the schedule known at the checkpoint. Do not substitute a final updated closing schedule unless its availability at that checkpoint is established. |
| Duration definitions | Document the start, end, unit, and missing-value handling for each duration. Distinguish scheduled duration, elapsed time, scheduled time remaining, and actual duration. |
| Active-lot eligibility | Generate a prediction only when the lot meets the documented checkpoint requirements and has not already closed. A retrospective actual-close check may determine eligibility without making actual close a predictor. |
| Historical product features | Use only earlier completed sales whose outcomes would have been available by the checkpoint. Do not include the current lot’s outcome or later sales. |
| Derived-feature calculations | Calculate features from the final selected, normalized source values. Keep checkpoint-dependent values in the checkpoint feature-building stage rather than repeating them as static lot attributes. |
| Unconfirmed explanations | Do not infer an instant-win purchase or another closing reason solely because actual close precedes scheduled close. Require supporting source evidence. |
