# Staging to Processed Column Map

Remember to add verification vs validation distinction

Notes to document later: response collection timestamps always in utc. All other timestamps converted to Henderson time. Make sure validation/testing reflects winter's UTC offset and summer's UTC offset once data from both offsets are included in the processed db. 

## Collection runs

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| No staging column | `collection_runs.collection_run_id` | Generate | Complete | SQLite assigns the processed primary key. Use it for foreign keys in processed tables. |
| `collection_runs.collection_run_id` | `collection_runs.source_collection_run_id` | Copy | Complete | Preserve the run ID from the staging file. Together with `source_db`, it identifies the original run. |
| No staging column | `collection_runs.source_db` | Generate | Complete | Use the input SQLite filename. Together with `source_collection_run_id`, it identifies the original run. |
| `collection_runs.started_at_utc` | `collection_runs.request_started_at_local` | Normalize | Complete | Validate the source UTC timestamp and convert to America/Los_Angeles. Store ISO 8601 text with milliseconds and the numeric UTC offset. This records when the collection run began. |
| `collection_runs.ended_at_utc` | `collection_runs.request_ended_at_local` | Normalize | Complete | Preserve `NULL` if no end time was recorded. Otherwise, validate the source UTC timestamp, require end at or after start using timezone-aware instants, and convert to Henderson time with milliseconds and the numeric offset. |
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
| `staging_auctions.response_collected_at_utc` | `auctions.response_collected_at_local` | Normalize | Complete | Validate the source UTC timestamp. Use its parsed datetime as the reference for auction timestamp validation, then convert to Henderson time for storage with milliseconds and the numeric offset. |
| `staging_auctions.opening_date_source` | `auctions.scheduled_open_at_local` | Normalize | Complete | Validate the UTC timestamp and convert to `America/Los_Angeles`, retaining milliseconds and the numeric UTC offset. For completed auctions, require opening at or before closing and closing strictly before this auction response’s collection time. |
| `staging_auctions.closing_date_source` | `auctions.scheduled_close_at_local` | Normalize | Complete | Apply the same local-time conversion. Require closing at or after opening and strictly before this auction response’s collection time. Compare timezone-aware instants in UTC. Preserve separately from actual and expected lot closing times. |
| `staging_auctions.date_launched_source` | `auctions.launched_at_local` | Normalize | Complete | Validate the UTC timestamp and convert to Henderson time, retaining milliseconds and the numeric UTC offset. |
| `staging_auctions.pickup_date_source` | — | Omit | — | Preserve pickup display text in staging as calendar-day information with no explicit time or timezone. Its month/day matched the source abandonment date in 661 of 662 audited observations. Auction 71071 remains unresolved. Do not infer an exact cutoff hour or calculate replacement dates from a fixed three-calendar-day window. |
| `staging_auctions.abandon_date_source` | `auctions.abandon_date` | Extract source calendar date | Planned | Validate the source’s UTC-formatted timestamp, then preserve its written year, month, and day without timezone conversion. Store as `YYYY-MM-DD TEXT` representing the reported abandonment calendar date, with no timezone or confirmed cutoff hour. Keep the parsed date object through validation; call `.isoformat()` for storage. Require it to precede the Henderson collection date. Preserve auction 71071’s source date and document the disagreement with pickup text. |
| `staging_auctions.building_id` | `auctions.building_id` | Copy after validation | Complete | Require a positive integer and check membership in the linked staging collection run’s target building list. |
| `staging_auctions.location_id` | `auctions.location_id` | Copy after validation | Complete | Require a positive integer. Retain to distinguish locations within the Henderson building. Defer cross-building mapping checks unless collection expands to multiple buildings. |
| `staging_auctions.location_name` | — | Omit | — | Preserve in staging for reference. May support location-mapping investigations if collection expands to multiple buildings. |
| `staging_auctions.auction_type_id` | — | Filter before omitting | Planned | Require a positive integer and retain only type `1` for standard-auction scope. Reuse retained auction IDs to filter lots, bid histories, and bid events. Omit this field from processed storage and model inputs; preserve it in staging. |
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

## Auction Lots

### Identifiers and Provenance

*"Both" means the field exists in `staging_lot_summaries` and `staging_lot_details`*

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| Both: `lot_id` | `auction_lots.lot_id` | Copy after validation | Complete | Preserve the positive integer lot ID. Consolidate both endpoints into one row per lot. |
| Both: `auction_id` | `auction_lots.auction_id` | Copy after validation | Complete | Require agreement where both records exist and reference a retained processed auction. Apply auction-scope exclusions to its lots. |
| Both: `lot_number` | `auction_lots.lot_number` | Copy after validation | Complete | Require nonempty text and preserve leading zeros. Check agreement between sources. |
| Both: `collection_run_id` | — | Omit | — | Omit lot-level collection-run references from processed storage. Access parent auction provenance through `auction_id`. Preserve summary/detail run references in staging; these may differ from each other and from the parent auction’s run. |
| Both: `response_collected_at_utc` | — | Validate before omitting | Complete | Use each contributing endpoint’s validated collection timestamp to check its populated actual lot close, then omit from processed storage. Preserve original timestamps in staging. The parent auction’s collection timestamp describes its own response and must not replace the lot timestamp during validation. |

### Shared product and auction fields

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| Both: `inventory_id` | — | Omit | — | Unique across all observations over a six-month timespan within each endpoint, with no repeated-product links identified. `lot_id` already identifies each lot, and no additional use has been established. |
| Both: `product_upc` | `auction_lots.product_upc` | Normalize and retain | Complete | Retain for candidate repeated-product grouping across auctions. Store as text, preserving letters and leading zeros; trim surrounding whitespace and apply documented source-priority and missing-value rules. Values may be alphanumeric product codes rather than conventional UPCs. A shared code does not guarantee identical products. |
| Both: `product_name` | `auction_lots.product_name` | Normalize and retain | Complete | Retain descriptive information for potential text features and review of product-ID/code matches. Trim surrounding whitespace, preserve meaningful text, and apply documented source-priority and missing-value rules. Audits show naming variation within product groups, so don't require exact name agreement or treat names as unique identifiers. |
| Both: `date_created_source` | — | Omit | — | Internal record-creation timestamp; no established processing dependency or prediction-time use. Preserve in staging. |
| Both: `closed_date_source` | `auction_lots.actual_close_at_local` | Normalize and resolve | Complete | Retain actual lot closing separately from auction closing. Apply a documented summary/detail source priority; compare each populated source close against its own response collection time. Convert valid timestamps to Henderson time with milliseconds and numeric offset. Preserve permitted NULLs; never substitute the parent auction close. Source priority remains pending. Exclude from earlier-time predictors. |
| Both: `expected_close_date_source` | `auction_lots.expected_close_at_local` | Normalize and resolve | Complete | Retain separately from actual lot and parent auction closing. Convert to Henderson time with milliseconds and numeric offset; preserve permitted NULLs. Finalize summary/detail source priority. Audit whether expected and actual closes share the same Henderson calendar date; differences are findings, not automatic rejections. Establish historical availability before predictor use. |
| Both: `current_location_id` | `auction_lots.current_location_id` | Copy after validation and resolution | Complete | Retain for future investigation. Require a positive integer when present, preserve `NULL`, and apply documented source-priority and fallback rules. Keep separate from auction location; do not infer building membership from this ID. *Exclude from model inputs until its meaning and availability at prediction time are established.* |
| Both: `is_transferable_source` | `auction_lots.is_transferable` | Normalize | Complete | Normalize documented Boolean values to `0/1`. |
| Both: `is_shippable_source` | — | Omit | — | Strict constant `0` across audited inputs. Preserve in staging. |
| Both: `is_partial_source` | `auction_lots.is_partial` | Normalize | Complete | Normalize Boolean values and investigate consistency with the detail partial note. |
| Both: `total_bids_source` | `auction_lots.total_bids_count` | Copy after validation | Complete | Require a nonnegative integer. Final outcome/QA field, so **exclude final bid count from earlier-time predictors.** |
| Both: `winning_bid_amount_source` | `auction_lots.winning_bid_amount_cents` | Normalize | Complete | Validate and convert monetary values consistently. Establish NULL/zero/unsold handling. **Is the prediction target.** |
| Both: `unique_bidders_source` | `auction_lots.unique_bidders_count` | Copy after validation | Complete | Require a nonnegative integer when present. **Exclude final unique bidders count from earlier-time predictors.** |
| Both: `dimensions_text` | `auction_lots.dimensions_text` | Normalize and retain | Planned | Store nullable text. Trim surrounding whitespace, normalize blank values to NULL, and apply documented source-priority rules. Preserve stated units, measurement labels, and descriptive text. Formats vary; do not infer missing units, measurement axes, or numeric dimensions. Defer measurement extraction and model use until interpretation rules are established. |
| Both: `retail_price_source` | `auction_lots.retail_price_cents` | Normalize and resolve | Planned | Normalize valid dollar amounts to integer cents. Prefer the detail value when present; otherwise use the summary value. Preserve zero as a valid amount. Do not automatically select the maximum. |
| Both: `condition_name` | `auction_lots.condition_name` | Normalize | Complete | Trim and standardize established label variants while preserving meaningful condition distinctions. |
| Both: `category_name` | `auction_lots.category_name` | Normalize and resolve | Planned | Investigate disagreements and possible taxonomy differences before selecting the canonical category. |

### Summary-only fields

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| `staging_lot_summaries.quantity_source` | Candidate: `auction_lots.quantity` | Investigate | Pending audit | Establish whether this means units in the lot and validate its allowed range. |
| `staging_lot_summaries.is_pallet_source` | — | Omit | — | Omit from the standard-auction processed dataset. Determine eligibility using the parent auction’s type, not this flag. Preserve the flag in staging for any consistency checks. |
| `staging_lot_summaries.shipping_height_source` | — | Omit | — | Constant zero when present; no usable measurement established. |
| `staging_lot_summaries.shipping_width_source` | — | Omit | — | Constant zero when present; no usable measurement established. |
| `staging_lot_summaries.shipping_length_source` | — | Omit | — | Constant zero when present; no usable measurement established. |
| `staging_lot_summaries.shipping_weight_source` | — | Omit | — | Constant zero when present; no usable measurement established. |
| `staging_lot_summaries.case_packed_qty_source` | — | Omit | — | Constant zero when present; no meaningful quantity information established. |

### Detail-only fields

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| `staging_lot_details.product_id` | `auction_lots.product_id` | Copy after validation | Complete | Retain the source catalog identifier for product-group comparisons. Require a positive integer when present and preserve missing values as `NULL`. Audits show that multiple product IDs can share a product code and overlapping names; do not assume each ID represents a distinct variant or interpret its numeric magnitude as meaningful. |
| `staging_lot_details.auction_type_source` | — | Omit | — | Omit the type label from the standard-auction processed dataset. Use the parent auction’s type `1` for eligibility and preserve this label in staging to verify the observed `standard` mapping across databases. |
| `staging_lot_details.instant_win_price_source` | Candidate monetary field | Investigate | Pending audit | Establish meaning, coverage, and availability at prediction time before retaining. |
| `staging_lot_details.buyers_assurance_cost_source` | Candidate monetary field | Investigate | Pending audit | Establish meaning and whether it depends on the final outcome before permitting predictor use. |
| `staging_lot_details.product_model` | — | Omit | — | Populated in only 6 of 418,201 detail observations within a six-month timespan. Coverage is insufficient for the current modeling and product-matching scope. |
| `staging_lot_details.size_text` | To be decided | Investigate | Pending audit | Establish whether it represents size variants, dimensions, or another concept. |
| `staging_lot_details.box_count_source` | Candidate: `auction_lots.box_count` | Investigate | Pending audit | Establish semantics and validate the integer range. |
| `staging_lot_details.is_tested_source` | `auction_lots.is_tested` | Normalize | Planned | Normalize Boolean values and preserve unknowns; compare with testing notes. |
| `staging_lot_details.lot_status_source` | To be decided | Investigate | Pending audit | Post-auction operational field. Consider QA/outcome use; exclude from earlier-time predictors. |
| `staging_lot_details.description_source` | Derived fields to be decided | Derive, then consider omission | Pending audit | Identify useful product/condition signals before deciding whether processed text is necessary. |
| `staging_lot_details.update_text_source` | Derived fields to be decided | Investigate | Pending audit | Examine content and update timing before deriving predictors. |
| `staging_lot_details.partial_note_source` | Derived partial-condition fields | Investigate | Pending audit | Compare with `is_partial_source`; establish explicit extraction rules. |
| `staging_lot_details.tested_note_source` | Derived testing fields | Investigate | Pending audit | Compare with `is_tested_source`; distinguish untested from missing information. |
| `staging_lot_details.damaged_note_source` | Candidate: `auction_lots.is_damaged` | Derive | Planned | Define positive and negative evidence. Missing or empty text alone must not automatically establish “undamaged.” |
| `staging_lot_details.has_primary_image` | To be decided | Investigate | Pending audit | Use global variability and coverage to decide retention. |
| `staging_lot_details.detail_image_count` | Candidate image-count field | Investigate | Pending audit | Validate nonnegative counts and determine which images are included. |
| `staging_lot_details.total_observed_image_count` | Candidate image-count field | Investigate | Pending audit | Compare with detail-image count and primary-image presence before selecting redundant fields. |

### Derived fields

| Staging source | Processed destination | Decision | Implementation | Rule |
|---|---|---|---|---|
| `staging_auctions.opening_date_source`; Both `expected_close_date_source` | `auction_lots.scheduled_duration_seconds` | Derive | Planned | Match the lot to its auction by `auction_id`. Calculate the selected lot expected close minus the auction opening using timezone-aware datetimes converted to UTC. Assume the auction opening applies to its lots. Require a positive duration and preserve fractional seconds when present. Do not substitute actual close. Instant-win expected-close values may not represent the original schedule and require separate checkpoint eligibility rules. |
| Both retail-price observations | `auction_lots.has_retail_price_conflict` | Derive | Planned | `1` when both amounts are valid and present but differ after monetary normalization. `0` means no observed conflict, not necessarily agreement. |
| Both retail-price observations | `auction_lots.retail_price_difference_cents` | Derive | Planned | Calculate normalized detail cents minus summary cents when both are present; otherwise store `NULL`. Positive means detail is higher, negative means summary is higher, and zero means agreement. Initially retain for QA rather than checkpoint predictors. |
| Presence of summary row | Candidate: `auction_lots.has_summary_record` | Derive | Proposed | Record endpoint coverage if unresolved gaps remain. QA field, not an initial predictor. |
| Presence of detail row | Candidate: `auction_lots.has_detail_record` | Derive | Proposed | Record endpoint coverage if unresolved gaps remain after recovery. QA field, not an initial predictor. |