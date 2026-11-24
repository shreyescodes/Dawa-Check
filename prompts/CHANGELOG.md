# OCR prompt changelog

Every change to a prompt file in `prompts/` gets a new versioned filename (`ocr_vN.txt`), an entry here, and an evaluation run (`make eval`) proving no regression against the baseline.

## `ocr_v1` — 2026-11-24

- Initial production prompt implementing the SPEC §5 extraction contract:
  - Treats all text inside the image strictly as untrusted data (prompt-injection defence).
  - Detects non-prescriptions (`is_prescription: false`, empty `lines`).
  - Transcribes medicine lines verbatim with Indian prescription shorthand (`Tab`, `Cap`, `Syp`, `Inj`, `Oint`, `OD`, `BD`, `TDS`, `QID`, `HS`, `SOS`) and romanised Hindi dosage cues.
  - Marks unreadable spans as `[illegible]` instead of guessing, with calibrated `confidence` and `legibility`.
  - Omits all patient, doctor, clinic, address, phone and ID PII from `raw_text` and structured fields.
- Eligible for Anthropic prompt caching (`cache_control: {"type": "ephemeral"}`) because the system prompt is completely static per version.
