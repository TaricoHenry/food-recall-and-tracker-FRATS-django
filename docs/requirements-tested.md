# Requirements and the tests that prove them

Written by `tests/matrix.py` from a test run, so don't edit it by hand. A row passes only if every test listed for it passed.

**205 of 205 pass.** Another 6 are measured on a running copy, listed at the end.

## Functional requirements

| ID | What must be true | Result | Tests |
| --- | --- | --- | --- |
| FR-001 | Two products can't share a SKU | Pass | `test_requirements.py` test_fr001_two_products_cannot_share_a_sku |
| FR-002 | A product saved with SKU, name, unit and storage notes is found by search | Pass | `test_requirements.py` test_fr002_a_saved_product_is_found_by_search |
| FR-003 | Each product says whether it needs an expiry date | Pass | `test_requirements.py` test_fr003_products_say_if_they_need_an_expiry_date |
| FR-004 | A saved supplier is found by search and can be chosen when receiving | Pass | `test_requirements.py` test_fr004_a_saved_supplier_can_be_found_and_chosen |
| FR-005 | Supplier, location and customer identifiers never change | Pass | `test_requirements.py` test_fr005_identifiers_survive_edits |
| FR-006 | A repeated SKU is refused and the existing product is shown | Pass | `test_requirements.py` test_fr006_the_existing_product_is_shown |
| FR-007 | Products and suppliers can be viewed and updated | Pass | `test_requirements.py` test_fr007_updates_show_next_time |
| FR-008 | Records in use can't be deleted, only made inactive, and stay in history | Pass | `test_requirements.py` test_fr008_records_in_use_become_inactive_not_deleted |
| FR-009 | Only designated staff under manager control can change records | Pass | `test_requirements.py` test_fr009_only_designated_staff_edit_records |
| FR-010 | Search finds products by part of a SKU or name, and suppliers by name | Pass | `test_requirements.py` test_fr010_partial_searches |
| FR-011 | A batch is its product, supplier and supplier batch code together | Pass | `test_requirements.py` test_fr011_one_code_from_two_suppliers_is_two_batches |
| FR-012 | Batch codes keep their leading zeros | Pass | `test_requirements.py` test_fr012_leading_zeros_are_kept |
| FR-013 | Every value entered on a receipt shows when it is opened again | Pass | `test_requirements.py` test_fr013_a_receipt_shows_everything_entered |
| FR-014 | Each receipt and movement names the user who recorded it | Pass | `test_requirements.py` test_fr014_receipts_and_movements_name_the_user |
| FR-015 | A repeat delivery adds a receipt to the existing batch | Pass | `test_requirements.py` test_fr015_a_repeat_delivery_joins_the_batch |
| FR-016 | A batch belongs to one product for good, and a product shows all its batches | Pass | `test_requirements.py` test_fr016_a_batch_keeps_its_product |
| FR-017 | Moving or splitting stock never makes a second batch | Pass | `test_requirements.py` test_fr017_moving_stock_never_makes_a_batch |
| FR-018 | Expiry and best before are two separate dates | Pass | `test_requirements.py` test_fr018_two_separate_dates |
| FR-019 | A dated product without an expiry date is held and listed for correction | Pass | `test_requirements.py` test_fr019_a_missing_expiry_date_holds_and_lists_the_batch |
| FR-020 | Only the delivered quantity enters stock, and the difference is noted | Pass | `test_requirements.py` test_fr020_eight_of_ten_delivered |
| FR-021 | A receipt with a missing detail is refused and the field is named | Pass | `test_requirements.py` test_fr021_each_missing_detail_is_named (7 cases) |
| FR-022 | Zero, negative and text quantities are refused | Pass | `test_requirements.py` test_fr022_bad_quantities_are_refused (6 cases) |
| FR-023 | A receipt makes one matching stock movement | Pass | `test_requirements.py` test_fr023_one_receipt_one_movement |
| FR-024 | Stock shows per location, product and batch, and the totals add up | Pass | `test_requirements.py` test_fr024_location_totals_equal_their_batches |
| FR-025 | One batch can be at several locations with a correct total | Pass | `test_requirements.py` test_fr025_one_batch_at_two_locations |
| FR-026 | Authorised staff transfer without approval, others can't | Pass | `test_requirements.py` test_fr026_transfers_need_the_role_but_no_approval |
| FR-027 | Sent stock leaves the source and is in transit until received | Pass | `test_requirements.py` test_fr027_sent_stock_is_in_transit |
| FR-028 | Only the confirmed quantity becomes available | Pass | `test_requirements.py` test_fr028_eight_of_ten_confirmed |
| FR-029 | A manager must settle transfer differences and damage, with a reason | Pass | `test_requirements.py` test_fr029_a_manager_settles_differences_and_damage |
| FR-030 | Adjustments wait for an operations manager, and all seven values are kept | Pass | `test_requirements.py` test_fr030_adjustments_wait_for_the_manager |
| FR-031 | A correction leaves the original entry visible | Pass | `test_requirements.py` test_fr031_original_and_correction_both_show |
| FR-032 | Damaged stock stays traceable but unavailable, through disposal or return to the supplier | Pass | `test_requirements.py` test_fr032_damaged_stock_stays_traceable (2 cases) |
| FR-033 | Withholding lowers what is available, not the total | Pass | `test_requirements.py` test_fr033_withholding_lowers_available_only |
| FR-034 | Held stock needs an authorised transfer, and recalled stock can't move | Pass | `test_requirements.py` test_fr034_held_and_recalled_stock |
| FR-035 | Quarantine is released only by authorised staff, with reason and evidence, and not during a hold | Pass | `test_requirements.py` test_fr035_quarantine_release |
| FR-036 | Staff can adjust a quantity with a reason | Pass | `test_requirements.py` test_fr036_take_three_off |
| FR-037 | Every movement shows type, batch, quantity, origin, destination, date and user | Pass | `test_requirements.py` test_fr037_every_value_on_every_line |
| FR-038 | Balances are calculated from movements and reconcile exactly | Pass | `test_requirements.py` test_fr038_balances_reconcile |
| FR-039 | No movement can take a location below zero | Pass | `test_requirements.py` test_fr039_never_below_zero |
| FR-040 | The same movement submitted twice is recorded once, and the user is told | Pass | `test_requirements.py` test_fr040_repeats_count_once |
| FR-041 | A batch lists every movement, oldest first | Pass | `test_requirements.py` test_fr041_history_is_oldest_first |
| FR-042 | A saved customer has an identifier and is found by search | Pass | `test_requirements.py` test_fr042_a_saved_customer_is_found |
| FR-043 | An order keeps its customer, lines, quantities, date and status | Pass | `test_requirements.py` test_fr043_an_order_keeps_all_five_parts |
| FR-044 | Dispatched and outstanding quantities show separately | Pass | `test_requirements.py` test_fr044_six_of_ten_sent |
| FR-045 | Every order has its own number | Pass | `test_requirements.py` test_fr045_order_numbers_are_unique |
| FR-046 | Order status follows its dispatches | Pass | `test_requirements.py` test_fr046_status_follows_dispatches |
| FR-047 | Confirming reserves stock and a draft doesn't | Pass | `test_requirements.py` test_fr047_only_confirming_reserves |
| FR-048 | What is available is reserved and the rest shows as unallocated | Pass | `test_requirements.py` test_fr048_six_of_ten_reserved |
| FR-049 | Stock reserved for one order can't go to another | Pass | `test_requirements.py` test_fr049_no_double_reservation |
| FR-050 | Stock falls only when a dispatch is recorded | Pass | `test_requirements.py` test_fr050_only_dispatch_lowers_stock |
| FR-051 | Cancelling or reducing an order releases its stock | Pass | `test_requirements.py` test_fr051_reducing_and_cancelling_release |
| FR-052 | An order can be cancelled before dispatch | Pass | `test_requirements.py` test_fr052_cancel_before_dispatch |
| FR-053 | A completed dispatch can never be changed or removed | Pass | `test_requirements.py` test_fr053_a_dispatch_is_permanent |
| FR-054 | Returned stock is quarantined until a manager decides | Pass | `test_requirements.py` test_fr054_returns_are_quarantined |
| FR-055 | Orders are found by customer, number, status and date | Pass | `test_requirements.py` test_fr055_four_ways_to_find_an_order |
| FR-056 | Dispatch works on pending and partly sent orders, and is refused on cancelled and finished ones | Pass | `test_requirements.py` test_fr056_which_orders_can_be_dispatched |
| FR-057 | A dispatch keeps the batch, location and quantity actually sent | Pass | `test_requirements.py` test_fr057_what_was_really_sent_is_kept |
| FR-058 | Eligibility is checked again at dispatch | Pass | `test_requirements.py` test_fr058_held_after_reservation |
| FR-059 | Dated batches are offered earliest expiry first, then earliest received | Pass | `test_requirements.py` test_fr059_earliest_expiry_then_earliest_received |
| FR-060 | Undated batches are offered first in, first out | Pass | `test_requirements.py` test_fr060_first_in_first_out |
| FR-061 | Expired, held and recalled batches are never offered, accepted or substituted | Pass | `test_requirements.py` test_fr061_bad_batches_are_never_used |
| FR-062 | A passed expiry or best before date blocks dispatch and is named | Pass | `test_requirements.py` test_fr062_the_date_that_blocks_is_named |
| FR-063 | An order whose reserved batch passes its date is flagged for reallocation | Pass | `test_requirements.py` test_fr063_the_order_joins_the_reallocation_list (2 cases) |
| FR-064 | A shortage is refused and shown, and the available part can go | Pass | `test_requirements.py` test_fr064_six_from_a_location_with_five |
| FR-065 | Any staff member can flag a batch with a location and reason | Pass | `test_requirements.py` test_fr065_any_staff_member_can_flag |
| FR-066 | Flagging holds the batch at every location at once | Pass | `test_requirements.py` test_fr066_two_locations_held_at_once |
| FR-067 | Every attempt to dispatch a held batch is refused | Pass | `test_requirements.py` test_fr067_every_attempt_is_refused |
| FR-068 | A case shows who raised it, who decided, and where | Pass | `test_requirements.py` test_fr068_who_raised_and_who_decided |
| FR-069 | A flag without a batch, location or reason is refused | Pass | `test_requirements.py` test_fr069_incomplete_flags_are_refused |
| FR-070 | A hold that fails somewhere shows as pending attention | Pass | `test_requirements.py` test_fr070_a_failed_hold_needs_attention |
| FR-071 | Only an authorised, reviewed reversal lifts a recall, and the recall stays visible | Pass | `test_requirements.py` test_fr071_reversal |
| FR-072 | A batch is found by supplier, product or batch code | Pass | `test_requirements.py` test_fr072_find_a_batch_three_ways |
| FR-073 | A batch shows its supplier, product, stock per location and status | Pass | `test_requirements.py` test_fr073_batch_identity_and_stock |
| FR-074 | A trace lists every movement and transfer in order | Pass | `test_requirements.py` test_fr074_movements_in_order_with_transfers |
| FR-075 | A trace lists every customer supplied, with order, quantity, date and status | Pass | `test_requirements.py` test_fr075_three_known_customers |
| FR-076 | Orders still waiting are listed apart and never counted as supplied | Pass | `test_requirements.py` test_fr076_waiting_orders_are_not_supplied |
| FR-077 | A saved note shows the next time the batch is traced | Pass | `test_requirements.py` test_fr077_notes_come_back |
| FR-078 | A batch never sent shows no customers but still shows its stock | Pass | `test_requirements.py` test_fr078_never_sent_but_withheld |
| FR-079 | A recall report holds all seven parts | Pass | `test_requirements.py` test_fr079_all_seven_parts |
| FR-080 | Orders to reallocate have their own place on the dashboard and report | Pass | `test_requirements.py` test_fr080_orders_to_reallocate_are_apart |
| FR-081 | A report is reviewed first and must match the records to be confirmed | Pass | `test_requirements.py` test_fr081_review_then_confirm_only_if_it_matches |
| FR-082 | A recall report exports as a PDF that opens | Pass | `test_requirements.py` test_fr082_the_pdf_opens |
| FR-083 | Other reports export as CSV with separate columns | Pass | `test_requirements.py` test_fr083_csv_columns_are_separate |
| FR-084 | Reports export as Excel workbooks | Pass | `test_requirements.py` test_fr084_excel_workbooks_open |
| FR-085 | Every report shows who made it, when and with which criteria | Pass | `test_requirements.py` test_fr085_who_when_and_how |
| FR-086 | A report with missing records is marked incomplete and names what is missing | Pass | `test_requirements.py` test_fr086_missing_records_are_named |
| FR-087 | A failed export gives an error and never a success message | Pass | `test_requirements.py` test_fr087_failed_exports_say_so |
| FR-088 | Any role can be given to a user, for a location | Pass | `test_requirements.py` test_fr088_any_role_for_a_location (7 cases) |
| FR-089 | Everything needs a login | Pass | `test_requirements.py` test_fr089_everything_needs_a_login |
| FR-090 | Each user can do only what their role allows | Pass | `test_requirements.py` test_fr090_writes_outside_the_role_are_refused |
| FR-091 | Customer contact details are hidden from unauthorised users | Pass | `test_requirements.py` test_fr091_contact_details_stay_private |
| FR-092 | Only a manager confirms recalls, releases holds and settles discrepancies | Pass | `test_requirements.py` test_fr092_manager_decisions |
| FR-093 | A refused action says so clearly | Pass | `test_requirements.py` test_fr093_refusals_are_clear |
| FR-094 | Changes keep who, when, the old value and the new one | Pass | `test_requirements.py` test_fr094_old_and_new_values |
| FR-095 | A manager can review the history for their location | Pass | `test_requirements.py` test_fr095_a_manager_reviews_their_location |
| FR-096 | Nobody can change or delete history | Pass | `test_requirements.py` test_fr096_history_cannot_change |

## Use cases in the SRS

| ID | What must be true | Result | Tests |
| --- | --- | --- | --- |
| UC-01 main | Create, find and update a product and a supplier | Pass | `test_use_cases.py` test_uc01_main |
| UC-01 A1 | Missing information is named and nothing is saved | Pass | `test_use_cases.py` test_uc01_a1_missing_information |
| UC-01 A2 | A failed save is reported and the old record stays | Pass | `test_use_cases.py` test_uc01_a2_save_failure |
| UC-01 A3 | A record in use can't be deleted | Pass | `test_use_cases.py` test_uc01_a3_deleting_a_record_in_use |
| UC-01 A4 | A duplicate SKU shows the existing product | Pass | `test_use_cases.py` test_uc01_a4_duplicate_sku |
| UC-02 main | Receive and register a batch | Pass | `test_use_cases.py` test_uc02_main |
| UC-02 A1 | Missing receipt details are named | Pass | `test_use_cases.py` test_uc02_a1_missing_data |
| UC-02 A2 | The same delivery entered again is refused | Pass | `test_use_cases.py` test_uc02_a2_the_same_delivery_again |
| UC-02 A3 | A failed save adds no batch and no stock | Pass | `test_use_cases.py` test_uc02_a3_save_failure |
| UC-03 main | View a warehouse, then transfer, adjust and quarantine | Pass | `test_use_cases.py` test_uc03_main |
| UC-03 A1 | An unknown batch or location is reported | Pass | `test_use_cases.py` test_uc03_a1_unknown_batch_or_location |
| UC-03 A2 | An action that doesn't fit the recorded stock is explained | Pass | `test_use_cases.py` test_uc03_a2_more_than_there_is |
| UC-03 A3 | A missing reason is asked for | Pass | `test_use_cases.py` test_uc03_a3_missing_reason |
| UC-03 A4 | A transfer difference stays open until a manager settles it | Pass | `test_use_cases.py` test_uc03_a4_transfer_discrepancy |
| UC-03 A5 | An adjustment changes nothing until approved | Pass | `test_use_cases.py` test_uc03_a5_adjustment_waits |
| UC-03 A6 | Stock in transit isn't available at the destination | Pass | `test_use_cases.py` test_uc03_a6_in_transit |
| UC-03 A7 | Quarantine isn't released without reason, evidence and authority | Pass | `test_use_cases.py` test_uc03_a7_quarantine_release |
| UC-04 main | Draft and confirm an order | Pass | `test_use_cases.py` test_uc04_main |
| UC-04 A1 | An order for a product with no stock isn't created, and the product is named | Pass | `test_use_cases.py` test_uc04_a1_no_stock_at_all |
| UC-04 A2 | Missing order details are named | Pass | `test_use_cases.py` test_uc04_a2_missing_details |
| UC-04 A3 | Changing or deleting an order follows its status | Pass | `test_use_cases.py` test_uc04_a3_changes_follow_the_status |
| UC-04 A4 | A draft reserves nothing | Pass | `test_use_cases.py` test_uc04_a4_draft |
| UC-04 A5 | A partial reservation shows the balance | Pass | `test_use_cases.py` test_uc04_a5_partial_reservation |
| UC-04 A6 | Reserved stock isn't reserved twice | Pass | `test_use_cases.py` test_uc04_a6_already_reserved |
| UC-04 A7 | Cancelling releases stock | Pass | `test_use_cases.py` test_uc04_a7_a8_cancel_and_reduce |
| UC-04 A8 | Reducing releases the excess | Pass | `test_use_cases.py` test_uc04_a7_a8_cancel_and_reduce |
| UC-04 A9 | Returns wait in quarantine | Pass | `test_use_cases.py` test_uc04_a9_return |
| UC-05 main | Dispatch an order | Pass | `test_use_cases.py` test_uc05_main |
| UC-05 A1 | No batch chosen means no dispatch | Pass | `test_use_cases.py` test_uc05_a1_no_batch_chosen |
| UC-05 A2 | A recalled batch is blocked | Pass | `test_use_cases.py` test_uc05_a2_recalled |
| UC-05 A3 | Too little stock is reported and nothing is sent | Pass | `test_use_cases.py` test_uc05_a3_a8_shortage |
| UC-05 A4 | Batches are suggested in the right order | Pass | `test_use_cases.py` test_uc05_a4_suggested_order |
| UC-05 A5 | A passed date blocks the dispatch and is named | Pass | `test_use_cases.py` test_uc05_a5_passed_dates |
| UC-05 A6 | An order whose batch is no longer eligible is flagged | Pass | `test_use_cases.py` test_uc05_a6_reallocation |
| UC-05 A7 | A partial dispatch keeps the balance | Pass | `test_use_cases.py` test_uc05_a7_partial |
| UC-05 A8 | After a shortage the available part can be sent | Pass | `test_use_cases.py` test_uc05_a3_a8_shortage |
| UC-06 main | Flag, hold, notify, review and decide | Pass | `test_use_cases.py` test_uc06_main |
| UC-06 A1 | An unknown batch can't be flagged | Pass | `test_use_cases.py` test_uc06_a1_unknown_batch |
| UC-06 A2 | A missing reason stops the flag and the decision | Pass | `test_use_cases.py` test_uc06_a2_missing_reason |
| UC-06 A3 | A block that can't be applied is reported as not completed | Pass | `test_use_cases.py` test_uc06_a3_a_confirmed_recall_that_is_not_complete |
| UC-06 A4 | A failed hold is pending attention and can be tried again | Pass | `test_use_cases.py` test_uc06_a4_retry_the_hold |
| UC-06 A5 | A flag without a location is refused | Pass | `test_use_cases.py` test_uc06_a5_missing_location |
| UC-06 A6 | An unauthorised decision is denied | Pass | `test_use_cases.py` test_uc06_a6_unauthorised_decision |
| UC-06 A7 | A reversal is a separate record and the recall stays | Pass | `test_use_cases.py` test_uc06_a7_reversal |
| UC-07 main | Search, trace and add a note | Pass | `test_use_cases.py` test_uc07_main |
| UC-07 A1 | No matching batch is reported | Pass | `test_use_cases.py` test_uc07_a1_no_match |
| UC-07 A2 | Missing links mark the trace incomplete | Pass | `test_use_cases.py` test_uc07_a2_missing_links |
| UC-08 main | Generate, review, confirm and export a report | Pass | `test_use_cases.py` test_uc08_main |
| UC-08 A1 | Missing source data is named, not invented | Pass | `test_use_cases.py` test_uc08_a1_a4_incomplete |
| UC-08 A2 | A failed generation shows no success | Pass | `test_use_cases.py` test_uc08_a2_a6_generation_fails |
| UC-08 A3 | A failed export can be tried again | Pass | `test_use_cases.py` test_uc08_a3_a5_export_fails_then_works |
| UC-08 A4 | An incomplete report stays marked incomplete in the PDF | Pass | `test_use_cases.py` test_uc08_a1_a4_incomplete |
| UC-08 A5 | A failed export is reported | Pass | `test_use_cases.py` test_uc08_a3_a5_export_fails_then_works |
| UC-08 A6 | A failed generation leaves no report behind | Pass | `test_use_cases.py` test_uc08_a2_a6_generation_fails |
| UC-08 A7 | Outstanding orders are separate from supplied ones | Pass | `test_use_cases.py` test_uc08_a7_outstanding_is_separate |
| UC-09 main | Log in, act and review the history | Pass | `test_use_cases.py` test_uc09_main |
| UC-09 A1 | No action without a login | Pass | `test_use_cases.py` test_uc09_a1_login_first |
| UC-09 A2 | Unauthorised access is denied with a message | Pass | `test_use_cases.py` test_uc09_a2_denied |
| UC-09 A3 | Customer details are kept from unauthorised roles | Pass | `test_use_cases.py` test_uc09_a3_customer_details |
| UC-09 A4 | A change isn't saved if its history can't be | Pass | `test_use_cases.py` test_uc09_a4_no_history_no_change |
| UC-09 A5 | History can't be edited or deleted | Pass | `test_use_cases.py` test_uc09_a5_history_is_fixed |

## Error flows in the design document

| ID | What must be true | Result | Tests |
| --- | --- | --- | --- |
| Design 1 E1 | Receipt: missing field | Pass | `test_use_cases.py` test_uc02_a1_missing_data |
| Design 1 E2 | Receipt: bad quantity | Pass | `test_use_cases.py` test_design1_e2_bad_quantity |
| Design 1 E3 | Receipt: missing expiry date | Pass | `test_use_cases.py` test_design1_e3_missing_expiry_date |
| Design 1 E4 | Receipt: fewer units than ordered | Pass | `test_use_cases.py` test_design1_e4_fewer_units_than_ordered |
| Design 1 E5 | Receipt: save fails | Pass | `test_use_cases.py` test_uc02_a3_save_failure |
| Design 2 E1 | Order: no stock at the warehouse | Pass | `test_use_cases.py` test_uc04_a1_no_stock_at_all |
| Design 2 E2 | Order: incomplete | Pass | `test_use_cases.py` test_uc04_a2_missing_details |
| Design 2 E3 | Order: part available | Pass | `test_use_cases.py` test_uc04_a5_partial_reservation |
| Design 2 E4 | Order: stock already reserved | Pass | `test_use_cases.py` test_uc04_a6_already_reserved |
| Design 2 E5 | Order: draft | Pass | `test_use_cases.py` test_uc04_a4_draft |
| Design 2 E6 | Order: cancelled or reduced | Pass | `test_use_cases.py` test_uc04_a7_a8_cancel_and_reduce |
| Design 2 E7 | Order: dispatched part can't be deleted or changed | Pass | `test_requirements.py` test_fr053_a_dispatch_is_permanent |
| Design 3 E1 | Dispatch: finished order | Pass | `test_use_cases.py` test_design3_e1_finished_orders |
| Design 3 E2 | Dispatch: blocked batch | Pass | `test_use_cases.py` test_uc05_a2_recalled |
| Design 3 E3 | Dispatch: reserved batch unusable | Pass | `test_use_cases.py` test_uc05_a6_reallocation |
| Design 3 E4 | Dispatch: shortage | Pass | `test_use_cases.py` test_uc05_a3_a8_shortage |
| Design 3 E5 | Dispatch: sent twice | Pass | `test_use_cases.py` test_design3_e5_sent_twice |
| Design 3 E6 | Dispatch: transaction fails | Pass | `test_use_cases.py` test_design3_e6_transaction_fails |
| Design 4 E1 | Flag: no matching batch | Pass | `test_use_cases.py` test_uc06_a1_unknown_batch |
| Design 4 E2 | Flag: missing location or reason | Pass | `test_use_cases.py` test_uc06_a5_missing_location |
| Design 4 E3 | Flag: a hold fails | Pass | `test_use_cases.py` test_uc06_a4_retry_the_hold |
| Design 4 E4 | Flag: save fails | Pass | `test_use_cases.py` test_design4_e4_flag_save_fails |
| Design 5 E1 | Trace: no matching batch | Pass | `test_use_cases.py` test_uc07_a1_no_match |
| Design 5 E2 | Trace: never dispatched | Pass | `test_use_cases.py` test_design5_e2_never_dispatched |
| Design 5 E3 | Trace: missing links | Pass | `test_use_cases.py` test_uc07_a2_missing_links |
| Design 5 E4 | Trace: customer details concealed | Pass | `test_use_cases.py` test_design5_e4_customer_details_concealed |
| Design 6 E1 | Decision: no authority | Pass | `test_use_cases.py` test_uc06_a6_unauthorised_decision |
| Design 6 E2 | Decision: no reason | Pass | `test_use_cases.py` test_uc06_a2_missing_reason |
| Design 6 E3 | Decision: release with evidence | Pass | `test_use_cases.py` test_design6_e3_release |
| Design 6 E4 | Decision: reversal | Pass | `test_use_cases.py` test_uc06_a7_reversal |
| Design 6 E5 | Decision: save fails | Pass | `test_use_cases.py` test_design6_e5_decision_save_fails |
| Design 7 E1 | Report: missing data | Pass | `test_use_cases.py` test_uc08_a1_a4_incomplete |
| Design 7 E2 | Report: no longer matches | Pass | `test_use_cases.py` test_design7_e2_no_longer_matches |
| Design 7 E3 | Report: generation fails | Pass | `test_use_cases.py` test_uc08_a2_a6_generation_fails |
| Design 7 E4 | Report: export fails | Pass | `test_use_cases.py` test_uc08_a3_a5_export_fails_then_works |

## Business rules, safety, security and correctness

| ID | What must be true | Result | Tests |
| --- | --- | --- | --- |
| BR-01 | A batch is identified by supplier, product and code together | Pass | `test_requirements.py` test_fr011_one_code_from_two_suppliers_is_two_batches |
| BR-02 | Receipts share a batch, and transfers never make a new one | Pass | `test_requirements.py` test_fr017_moving_stock_never_makes_a_batch |
| NFR-S1 | 20 bad batches refused and 20 good ones sent | Pass | `test_quality.py` test_nfr_s1_twenty_bad_twenty_good |
| NFR-S2 | 40 repeated and direct attempts all refused | Pass | `test_quality.py` test_nfr_s2_s3_eighty_attempts |
| NFR-S3 | All 80 refusals name the batch and its status | Pass | `test_quality.py` test_nfr_s2_s3_eighty_attempts |
| NFR-S4 | 15 seeded recalls list the right stock and orders within 5 seconds | Pass | `test_quality.py` test_nfr_s4_fifteen_seeded_recalls |
| NFR-S5 | Deleted reports and notes stay retrievable, for every role that may delete | Pass | `test_quality.py` test_nfr_s5_deleted_evidence |
| NFR-S6 | Five tries at releasing quarantine refused for every other role | Pass | `test_requirements.py` test_fr035_quarantine_release |
| NFR-SEC1 | Five wrong passwords lock an account for 15 minutes | Pass | `test_quality.py` test_nfr_sec1_lockout |
| NFR-SEC2 | 20 idle minutes end a session | Pass | `test_quality.py` test_nfr_sec2_idle_sessions_end |
| NFR-SEC3 | Every refused request is listed for managers | Pass | `test_quality.py` test_nfr_sec3_every_refusal_is_listed |
| NFR-SEC4 | An administrator can't edit or delete history | Pass | `test_quality.py` test_nfr_sec4_an_administrator_cannot_change_history |
| NFR-Q1 | Every kind of movement across two warehouses matches a hand calculation | Pass | `test_quality.py` test_nfr_q1_every_movement_across_two_warehouses |

## Measured on a running copy

Results are in [technical-notes.md](technical-notes.md).

| ID | What must be true | Checked by |
| --- | --- | --- |
| NFR-P1 | Pages answer within 2 seconds for 95% of requests, never over 5 | `tests/e2e/load.py` |
| NFR-P2 | Forward and backward traces take under 5 seconds for 95%, never over 10 | `tests/e2e/load.py` |
| NFR-P3 | PDFs of 100, 250 and 500 dispatches take under 10 seconds for 95% | `tests/e2e/load.py` |
| NFR-P4 | 70 people at once, under 1% failed | `tests/e2e/load.py` |
| NFR-P5 | Every step under 10 seconds on a 10 Mbps connection | `tests/e2e/journey.py` |
| NFR-SEC5 | All traffic encrypted when HTTPS is on | `ops/check-tls.sh` |
