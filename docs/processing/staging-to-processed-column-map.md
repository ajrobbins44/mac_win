# Staging to Processed Column Map

Remember to add verification vs validation distinction

Notes to document later: response collection timestamps always in utc. All other timestamps converted to Henderson time. Make sure validation/testing reflects winter's UTC offset and summer's UTC offset once data from both offsets are included in the processed db. 

## Collection runs

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| No staging column | `collection_runs.collection_run_id` | Generate | Complete | SQLite assigns the processed primary key. Use it for foreign keys in processed tables. |
| `collection_runs.collection_run_id` | `collection_runs.source_collection_run_id` | Copy | Complete | Preserve the run ID from the staging file. Together with `source_db`, it identifies the original run. |
| No staging column | `collection_runs.source_db` | Generate | Complete | Use the input SQLite filename. Together with `source_collection_run_id`, it identifies the original run. |
| `collection_runs.started_at_utc` | `collection_runs.request_started_at_utc` | Copy after validation | Complete | Validate the UTC timestamp format before inserting. This records when the collection run began. |
| `collection_runs.ended_at_utc` | `collection_runs.request_ended_at_utc` | Copy after validation | Complete | Preserve `NULL` if no end time was recorded. Otherwise, validate the UTC format and check that the end is at or after the start. |
| `collection_runs.target_start_date` | `collection_runs.target_start_date` | Copy after validation | Complete | Validate the calendar date as `YYYY-MM-DD`. |
| `collection_runs.target_end_date` | `collection_runs.target_end_date` | Copy or correct | Validated | Validate the calendar date and date order. Apply the documented January scope correction to `2026-01-31` in processed. The original `2026-02-01` in staging records what the crawler used. |
| `collection_runs.target_building_ids` | — | Omit | — | The intended crawl scope is available in staging. Use `auctions.building_id` for the building recorded for each auction. |
| `collection_runs.scraper_version` | — | Omit | — | The collector version is available through the staging run reference. |
| `collection_runs.schema_version` | — | Omit | — | This describes the source staging schema and is available through the staging run reference. |
| `collection_runs.status` | `collection_runs.status` | Copy | Complete | Preserve the collector’s recorded run status. |
| `collection_runs.status_reason` | `collection_runs.status_reason` | Copy | Complete | Preserve the recorded reason, including `NULL` when no reason was recorded. |

## Auctions

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| `staging_auctions.auction_id` | `auctions.auction_id` | Copy after validation | Complete | Preserve the positive integer auction ID. Apply source-file scope exclusions before importing. For remaining duplicate IDs, the last imported observation updates the existing processed row. |
| `staging_auctions.auction_number` | `auctions.auction_number` | Copy after validation | Complete | Require nonempty text, trim surrounding whitespace, and enforce uniqueness. |
| `staging_auctions.collection_run_id` | `auctions.collection_run_id` | Remap | Complete | Use the current source file’s `run_id_map` to assign the processed collection-run ID. Preserve provenance for the selected auction observation. |
| `staging_auctions.response_collected_at_utc` | `auctions.response_collected_at_utc` | Copy after validation | Complete | Validate the UTC timestamp and preserve the original text, including milliseconds and trailing `Z`. |
| `staging_auctions.opening_date_source` | `auctions.scheduled_open_at_local` | Normalize | Complete | Validate the UTC timestamp and convert to `America/Los_Angeles`, retaining milliseconds and the numeric UTC offset. Require scheduled opening to precede the processing reference time. |
| `staging_auctions.closing_date_source` | `auctions.scheduled_close_at_local` | Normalize | Complete | Apply the same local-time conversion. Require closing at or after opening and before the processing reference time. Compare timezone-aware instants. |
| `staging_auctions.date_launched_source` | `auctions.launched_at_local` | Normalize | Complete | Validate the UTC timestamp and convert to Henderson time, retaining milliseconds and the numeric UTC offset. |
| `staging_auctions.pickup_date_source` | — | Omit | — | Preserve the display text in staging for reference when investigating deadline discrepancies. |
| `staging_auctions.abandon_date_source` | `auctions.pickup_deadline_at_local` | Normalize | Complete | Under the chosen interpretation that this represents a deadline instant, validate the UTC timestamp and convert to Henderson time. Preserve milliseconds and the numeric offset. Do not enforce a calculated three-/four-day pickup window. |
| `staging_auctions.building_id` | `auctions.building_id` | Copy after validation | Complete | Require a positive integer and check membership in the linked staging collection run’s target building list. |
| `staging_auctions.location_id` | `auctions.location_id` | Copy after validation | Complete | Require a positive integer. Retain to distinguish locations within the Henderson building. Defer cross-building mapping checks unless collection expands to multiple buildings. |
| `staging_auctions.location_name` | — | Omit | — | Preserve in staging for reference. May support location-mapping investigations if collection expands to multiple buildings. |
| `staging_auctions.auction_type_id` | `auctions.auction_type_id` | Copy after validation | Complete | Require a positive integer identifier. Treat as categorical when preparing model inputs. |
| `staging_auctions.allow_transfers_source` | `auctions.allows_transfers` | Normalize | Complete | Accept only documented Boolean representations and store integer `0` or `1`. Reject missing or unrecognized values while the processed field is required. |
| `staging_auctions.free_transfers_source` | `auctions.has_free_transfers` | Normalize | Complete | Apply the same Boolean normalization. Preserve independently from transfer availability; investigate combinations before assuming a logical dependency. |
| `staging_auctions.stagger_close_seconds` | `auctions.stagger_close_seconds` | Copy after validation | Complete | Require a nonnegative integer representing seconds. Retain as timing context; currently constant at `7`. |
| `staging_auctions.extension_window_seconds` | `auctions.extension_window_seconds` | Copy after validation | Complete | Require a nonnegative integer representing seconds. Retain separately from extension duration; currently constant at `120`. |
| `staging_auctions.time_extension_seconds` | `auctions.time_extension_seconds` | Copy after validation | Complete | Require a nonnegative integer representing seconds. Retain as extension-duration context; currently constant at `120`. |
| `staging_auctions.online_only_source` | — | Omit | — | Constant `0` across audited inputs; no identified processing or predictive use. Preserve in staging. |
| `staging_auctions.members_only_source` | — | Omit | — | Constant `0` across audited inputs; provides no distinction among collected auctions. Preserve in staging. |
| `staging_auctions.non_taxable_source` | — | Omit | — | Constant `0` across audited inputs; total purchase-cost calculations are outside the current scope. Preserve in staging. |
| `staging_auctions.immediate_settle_source` | — | Omit | — | Constant `0` across audited inputs; no established processing or predictive use. Preserve in staging. |
| `staging_auctions.lot_fee_override_source` | — | Omit | — | Constant text `'3'` across audited inputs. Meaning remains unconfirmed and no current use has been established. Preserve in staging. |
| `staging_auctions.buyers_premium_override_source` | — | Omit | — | NULL in every audited row. Do not interpret absence of an override as absence of a buyer’s premium. |
| `staging_auctions.total_lots_source` | — | Omit | — | NULL in every audited row. A collected-lot count can be derived separately after lot consolidation and completeness checks. |