# Methodology

How DawaCheck decides what to show you, in plain language. Every rule on this page is applied by code in `src/dawacheck/domain/` and proven by a named test. An automated check fails if this page and the code ever disagree.

DawaCheck is informational only. It is not medical advice. Talk to your doctor or pharmacist before changing any medicine.

## When are two medicines the same?

We call a product a **substitute** (Tier A) for yours only if all of these match:

- the same active ingredients, and nothing more or less;
- the same strength per unit, after converting within one kind of measure. 500 mg is the same as 0.5 g, and 30 mg in 5 ml is the same as 6 mg per ml;
- the same dosage form. A dispersible tablet is not the same as a plain tablet;
- the same release type. "SR" and "ER" may sound alike, but we never treat two different labels as the same;
- the same route (by mouth, by injection, into the eye, and so on), and the route must be stated.

The salt form must also match (for example "metformin hydrochloride"). Two different salt forms count as the same only if a pharmacist-reviewed entry with a source says so. That list is currently empty.

If the ingredients are the same but something else differs, the product is shown as **related** (Tier B), with what differs. It is never offered as a substitute.

We never suggest a different medicine for the same condition. That is a decision for your doctor.

## Where the facts about each product come from

We only compare products whose ingredients and strength come from an official list, or from our own curation files after review. When a product's details were only read automatically, it waits for a person to check it and is not compared with anything until then.

When text cannot be read with certainty, we do not guess. For example, a form described as "film coated tablet" or "long acting injection" is set aside for review rather than read as a plain tablet or injection, because the extra words can change what the medicine is.

We tested this on NPPA's March 2026 ceiling-price notification. Of its 767 rows, our readers understood 671 exactly. The other 96 are listed with the reason in `tests/golden/nppa_s01575e_unparsed.txt`. Most are vaccines and medical gases with no stated strength, prices that depend on the fill size, and kits.

## Prices and potential savings

- A **unit price** is the pack price divided by the number of units in the pack, in the same unit: tablet with tablet, ml with ml. We keep 4 decimal places.
- No official source lists the prices of branded medicines, so we ask you to type the **MRP from your own pack**. We use it for the sum and never store it.
- **Potential saving** = (your price per unit − the alternative's price per unit) × the quantity you need. We say "potential" because pharmacies may sell below MRP.
- Amounts are rounded to the paisa only when shown.

## The NPPA ceiling price

For essential medicines on the government's list, NPPA sets a ceiling price per unit, excluding GST. A pack's MRP may include GST on top of it.

We only say that an MRP *appears* to be above the ceiling when all of these are true:

1. The medicine is a scheduled formulation, and the ceiling is for exactly that formulation.
2. It is not an injection or an inhalation product, and has no separately approved price. The law allows such approvals, and we cannot always see them.
3. The units match.
4. The ceiling was in force on the date of that MRP, and had been notified at least 60 days earlier. The law gives manufacturers 45 days to bring existing stock in line; we wait 60.
5. The MRP is less than 12 months old.
6. The MRP per unit is more than the ceiling × (1 + GST on that date) × 1.01. The extra 1% allows for rounding.

GST on medicines changed from 12% to 5% on 22 September 2025. We use the rate on the MRP's date. If we do not know the date, we use the higher rate, which makes us less likely to say anything.

If the price was typed by you, we ask you to re-check the pack size and MRP before saying more. We never say that anyone overcharged.

## "Talk to your doctor before switching"

For some medicines we still show prices, but we do not suggest switching:

- every modified-release product (SR, ER, CR and similar), until a pharmacist has reviewed which ones may replace each other;
- every inhaler and inhalation product, because the device matters as much as the medicine;
- medicines on a reviewed list (for example narrow-therapeutic-index drugs such as some anti-epileptics and thyroid hormone), each entry with a source. That list will be filled only after review by a pharmacist or doctor.

## Choices awaiting professional review

These are cautious defaults, chosen where the specification is silent. A pharmacist or doctor will review them before launch:

- release labels are never treated as interchangeable;
- every modified-release product gets the "talk to your doctor" treatment;
- different salt forms are not substitutes without a reviewed source;
- a strength "per dose", "per actuation" or "per vial" is never treated as equal to a plain amount, or to each other;
- the narrow-therapeutic-index list starts empty.

## Every rule and the test that proves it

| ID | Rule | Tested by |
|---|---|---|
| STR-1 | Strengths are compared per unit after converting within one kind of measure: 500 mg equals 0.5 g, and 30 mg/5 ml equals 6 mg/ml. | `tests/unit/domain/test_quantity.py::test_strengths_are_compared_per_unit`<br>`tests/unit/domain/test_quantity.py::test_same_as_is_an_equivalence_relation`<br>`tests/unit/domain/test_quantity.py::test_strength_key_agrees_with_same_as` |
| STR-2 | Mass, International Units, other units, millimoles, each kind of percentage, and amounts per vial, per dose or per actuation are never converted into one another. | `tests/unit/domain/test_quantity.py::test_different_strengths_are_different`<br>`tests/unit/domain/test_quantity.py::test_units_is_not_treated_as_iu` |
| STR-3 | Text that is not exactly a strength is refused, never guessed. | `tests/unit/domain/test_quantity.py::test_text_that_is_not_exactly_a_strength_is_refused`<br>`tests/unit/domain/test_quantity.py::test_a_combination_with_a_part_that_is_not_a_strength_is_refused` |
| FORM-1 | Dispersible, chewable, orally disintegrating, sublingual and effervescent tablets are each a dosage form of their own. | `tests/unit/domain/test_forms.py::test_forms_are_read` |
| FORM-2 | No release label means immediate release. Each release label (SR, ER, XR, CR, MR, DR, EC, PR, GR) is its own type and is never merged with another. | `tests/unit/domain/test_forms.py::test_release_labels_are_never_merged`<br>`tests/unit/domain/test_matching.py::test_sr_and_er_are_not_interchangeable` |
| FORM-3 | A form description containing any word that is not understood is refused. | `tests/unit/domain/test_forms.py::test_unclear_forms_are_refused` |
| FORM-4 | When the route is not stated, as in plain "Drops", it is not guessed. | `tests/unit/domain/test_forms.py::test_forms_are_read`<br>`tests/unit/domain/test_matching.py::test_a_route_that_is_not_stated_is_never_a_substitute_even_for_itself` |
| PACK-1 | Pack sizes are read only from recognised patterns, and what a strip holds only from the dosage form; anything else is refused. | `tests/unit/domain/test_pack.py::test_packs_are_read`<br>`tests/unit/domain/test_pack.py::test_a_strip_needs_the_dosage_form_to_know_what_it_holds`<br>`tests/unit/domain/test_pack.py::test_anything_else_is_refused` |
| PACK-2 | Kits and co-packs are excluded. | `tests/unit/domain/test_pack.py::test_kits_and_co_packs_are_excluded` |
| MATCH-1 | Tier A (substitute) requires the same ingredients, the same strength per unit, the same dosage form, the same release type and the same route, which must be stated. | `tests/unit/domain/test_matching.py::test_any_single_difference_makes_it_tier_b`<br>`tests/unit/domain/test_matching.py::test_tier_a_is_reflexive`<br>`tests/unit/domain/test_matching.py::test_tier_a_is_symmetric`<br>`tests/unit/domain/test_matching.py::test_tier_a_is_transitive` |
| MATCH-2 | Different salt forms are Tier B unless a reviewed, sourced curation row declares them equivalent; an unstated salt form is never assumed. | `tests/unit/domain/test_matching.py::test_curated_salt_equivalence_allows_tier_a`<br>`tests/unit/domain/test_matching.py::test_salt_equivalences_are_transitive`<br>`tests/unit/domain/test_curation_files.py::test_salt_equivalences_load_and_every_row_was_reviewed` |
| MATCH-3 | Only products whose formulation comes from an official list or a reviewed curation file are compared at all. | `tests/unit/domain/test_matching.py::test_a_parser_inferred_mapping_on_either_side_is_never_compared` |
| MATCH-4 | A product is never its own alternative, and only products with exactly the same ingredients are ever related: there are no therapeutic-class alternatives. | `tests/unit/domain/test_matching.py::test_a_product_is_never_its_own_alternative`<br>`tests/unit/domain/test_matching.py::test_alternatives_only_share_the_products_ingredients`<br>`tests/unit/domain/test_matching.py::test_different_ingredients_are_unrelated_never_an_alternative` |
| MATCH-5 | Alternatives are ordered Tier A before Tier B, each by unit price from the lowest, unpriced last, ties by product ID; never by brand or any notion of quality. | `tests/unit/domain/test_matching.py::test_alternatives_rank_tier_a_first_then_by_unit_price`<br>`tests/unit/domain/test_matching.py::test_ranking_does_not_depend_on_input_order` |
| PRICE-1 | A unit price is the pack price divided by the pack's quantity in the same unit, kept to 4 decimal places; there is none in a unit the pack does not state. | `tests/unit/domain/test_pricing.py::test_unit_prices_golden`<br>`tests/unit/domain/test_pricing.py::test_no_unit_price_in_a_unit_the_pack_does_not_state` |
| PRICE-2 | Potential saving = (the unit price you entered - the alternative's unit price) x quantity. With no price entered, no saving is computed. | `tests/unit/domain/test_pricing.py::test_saving_golden`<br>`tests/unit/domain/test_pricing.py::test_without_an_entered_price_there_is_no_saving`<br>`tests/unit/domain/test_pricing.py::test_saving_from_a_to_b_is_minus_saving_from_b_to_a` |
| PRICE-3 | Amounts are rounded to paise only for display, halves away from zero. | `tests/unit/domain/test_pricing.py::test_display_rounding_is_half_up_and_symmetric` |
| PRICE-4 | Money and quantities never use binary floating point. | `tests/arch/test_no_float_in_domain.py::test_the_domain_never_uses_float` |
| GST-1 | The GST rate used is the one in force on the MRP's date; when the date is unknown or outside the table, the highest rate that has applied. | `tests/unit/domain/test_gst.py::test_rate_on_a_date` |
| CEIL-1 | An above-ceiling result is only possible for a scheduled formulation, against the ceiling for exactly that formulation, in force on the MRP's date, in the same unit. | `tests/unit/domain/test_ceiling.py::test_each_condition_alone_prevents_a_flag` |
| CEIL-2 | Nothing is said within 60 days of a ceiling being notified. | `tests/unit/domain/test_ceiling.py::test_day_59_after_notification_is_a_transition_and_day_60_is_not` |
| CEIL-3 | Nothing is said for injections, inhalation products or products with a separately notified price. | `tests/unit/domain/test_ceiling.py::test_each_condition_alone_prevents_a_flag` |
| CEIL-4 | Nothing is said about an MRP that is 12 months old or more. | `tests/unit/domain/test_ceiling.py::test_an_mrp_a_year_old_is_too_old`<br>`tests/unit/domain/test_ceiling.py::test_a_leap_day_mrp_ages_by_the_calendar` |
| CEIL-5 | Above means MRP per unit > ceiling x (1 + GST) x 1.01. Exactly equal is not above. | `tests/unit/domain/test_ceiling.py::test_exactly_at_the_limit_is_not_above`<br>`tests/unit/domain/test_ceiling.py::test_just_above_the_limit_is_above`<br>`tests/unit/domain/test_ceiling.py::test_gst_follows_the_mrp_date`<br>`tests/unit/domain/test_ceiling.py::test_a_flag_means_the_price_really_exceeds_the_limit` |
| CEIL-6 | A price the patient typed gets its own, softer result. | `tests/unit/domain/test_ceiling.py::test_a_typed_price_gets_the_softer_result` |
| CAUT-1 | Every modified-release product gets the talk-to-your-doctor treatment. | `tests/unit/domain/test_caution.py::test_every_modified_release_product_gets_a_caution` |
| CAUT-2 | Every inhalation product gets the device caution. | `tests/unit/domain/test_caution.py::test_inhalation_products_get_the_device_caution` |
| CAUT-3 | Every other caution comes only from a curated flag with a source. | `tests/unit/domain/test_caution.py::test_a_curated_flag_applies_by_ingredient_or_exact_formulation`<br>`tests/unit/domain/test_caution.py::test_a_flag_needs_a_source_and_exactly_one_target` |
| DATA-1 | Every curation row names its source. | `tests/unit/domain/test_curation_files.py::test_every_row_has_a_source` |
| DATA-2 | Rows of official data that cannot be read are listed with a reason, never dropped. | `tests/unit/domain/test_nppa_fixture.py::test_every_row_is_accounted_for`<br>`tests/unit/domain/test_nppa_fixture.py::test_unparsed_rows_match_the_committed_list` |
