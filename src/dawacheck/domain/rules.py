"""Every rule the domain applies, in plain language, with a stable ID.

`docs/methodology.md` lists the same statements, word for word, with the tests
that prove each one. `tests/unit/domain/test_methodology.py` fails if the two
disagree, if a rule is missing from the document, or if a cited test does not
exist. Change a rule here, in its module, and in the document together.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    statement: str


RULES: tuple[Rule, ...] = (
    Rule(
        "STR-1",
        "Strengths are compared per unit after converting within one kind of measure: "
        "500 mg equals 0.5 g, and 30 mg/5 ml equals 6 mg/ml.",
    ),
    Rule(
        "STR-2",
        "Mass, International Units, other units, millimoles, each kind of percentage, and "
        "amounts per vial, per dose or per actuation are never converted into one another.",
    ),
    Rule("STR-3", "Text that is not exactly a strength is refused, never guessed."),
    Rule(
        "FORM-1",
        "Dispersible, chewable, orally disintegrating, sublingual and effervescent tablets "
        "are each a dosage form of their own.",
    ),
    Rule(
        "FORM-2",
        "No release label means immediate release. Each release label (SR, ER, XR, CR, MR, "
        "DR, EC, PR, GR) is its own type and is never merged with another.",
    ),
    Rule("FORM-3", "A form description containing any word that is not understood is refused."),
    Rule("FORM-4", 'When the route is not stated, as in plain "Drops", it is not guessed.'),
    Rule(
        "PACK-1",
        "Pack sizes are read only from recognised patterns, and what a strip holds only from "
        "the dosage form; anything else is refused.",
    ),
    Rule("PACK-2", "Kits and co-packs are excluded."),
    Rule(
        "MATCH-1",
        "Tier A (substitute) requires the same ingredients, the same strength per unit, the "
        "same dosage form, the same release type and the same route, which must be stated.",
    ),
    Rule(
        "MATCH-2",
        "Different salt forms are Tier B unless a reviewed, sourced curation row declares "
        "them equivalent; an unstated salt form is never assumed.",
    ),
    Rule(
        "MATCH-3",
        "Only products whose formulation comes from an official list or a reviewed curation "
        "file are compared at all.",
    ),
    Rule(
        "MATCH-4",
        "A product is never its own alternative, and only products with exactly the same "
        "ingredients are ever related: there are no therapeutic-class alternatives.",
    ),
    Rule(
        "MATCH-5",
        "Alternatives are ordered Tier A before Tier B, each by unit price from the lowest, "
        "unpriced last, ties by product ID; never by brand or any notion of quality.",
    ),
    Rule(
        "PRICE-1",
        "A unit price is the pack price divided by the pack's quantity in the same unit, kept "
        "to 4 decimal places; there is none in a unit the pack does not state.",
    ),
    Rule(
        "PRICE-2",
        "Potential saving = (the unit price you entered - the alternative's unit price) x "
        "quantity. With no price entered, no saving is computed.",
    ),
    Rule("PRICE-3", "Amounts are rounded to paise only for display, halves away from zero."),
    Rule("PRICE-4", "Money and quantities never use binary floating point."),
    Rule(
        "GST-1",
        "The GST rate used is the one in force on the MRP's date; when the date is unknown or "
        "outside the table, the highest rate that has applied.",
    ),
    Rule(
        "CEIL-1",
        "An above-ceiling result is only possible for a scheduled formulation, against the "
        "ceiling for exactly that formulation, in force on the MRP's date, in the same unit.",
    ),
    Rule("CEIL-2", "Nothing is said within 60 days of a ceiling being notified."),
    Rule(
        "CEIL-3",
        "Nothing is said for injections, inhalation products or products with a separately "
        "notified price.",
    ),
    Rule("CEIL-4", "Nothing is said about an MRP that is 12 months old or more."),
    Rule(
        "CEIL-5",
        "Above means MRP per unit > ceiling x (1 + GST) x 1.01. Exactly equal is not above.",
    ),
    Rule("CEIL-6", "A price the patient typed gets its own, softer result."),
    Rule("CAUT-1", "Every modified-release product gets the talk-to-your-doctor treatment."),
    Rule("CAUT-2", "Every inhalation product gets the device caution."),
    Rule("CAUT-3", "Every other caution comes only from a curated flag with a source."),
    Rule("DATA-1", "Every curation row names its source."),
    Rule(
        "DATA-2",
        "Rows of official data that cannot be read are listed with a reason, never dropped.",
    ),
)
