"""Deterministic DB grounding and abstention for extracted prescription lines (SPEC §5 step 4).

The vision LLM only transcribes text. Every extracted line is matched here
against the catalogue deterministically, scored via search rank + token overlap
+ edit similarity + consonant-skeleton + strength/form alignment, and gated by
abstention thresholds (`tau`, `delta`, legibility and OCR confidence).

Import-linter contract: `dawacheck.ocr` and `dawacheck.services` are sibling
packages and must not import each other. `CandidateSearchProtocol` defines the
minimal structural interface satisfied by `services.ports.SearchProvider`,
wired together in `dawacheck.api.app`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from typing import Literal, Protocol

from dawacheck.domain.search import normalize_search_text, parse_search_query
from dawacheck.ocr.schemas import ExtractedLine

DEFAULT_MIN_SCORE = Decimal("0.720")  # tau: minimum score to suggest a candidate
DEFAULT_MIN_MARGIN = Decimal("0.120")  # delta: minimum margin over #2 candidate
DEFAULT_MIN_CONFIDENCE = Decimal("0.750")
MAX_CANDIDATES = 5

_SCORE_QUANT = Decimal("0.001")
_SEARCH_SCORE_CAP = Decimal("165")
_ZERO = Decimal("0.000")
_ONE = Decimal("1.000")

# Common Indian prescription dosage-form prefix tokens stripped from drug name queries.
_RX_PREFIX_TOKENS = frozenset(
    {
        "rx",
        "tab",
        "tabs",
        "tablet",
        "tablets",
        "cap",
        "caps",
        "capsule",
        "capsules",
        "syp",
        "syrup",
        "susp",
        "suspension",
        "inj",
        "injection",
        "oint",
        "ointment",
        "crm",
        "cream",
        "gel",
        "drop",
        "drops",
        "inh",
        "inhaler",
        "resp",
        "respules",
        "sol",
        "solution",
        "lotion",
        "spray",
    }
)
_FORM_SYNONYMS: dict[str, frozenset[str]] = {
    "tablet": frozenset({"tab", "tabs", "tablet", "tablets"}),
    "capsule": frozenset({"cap", "caps", "capsule", "capsules"}),
    "syrup": frozenset({"syp", "syrup", "oral", "liquid"}),
    "suspension": frozenset({"susp", "suspension"}),
    "injection": frozenset({"inj", "injection", "vial", "ampoule"}),
    "ointment": frozenset({"oint", "ointment"}),
    "cream": frozenset({"crm", "cream"}),
    "drops": frozenset({"drop", "drops"}),
    "inhaler": frozenset({"inh", "inhaler", "mdi", "dpi", "respules"}),
}
_VOWELS = re.compile(r"[aeiou]+")
_NON_ALPHA = re.compile(r"[^a-z]+")
_ILLEGIBLE_MARKER = "[illegible]"


class SearchHitLike(Protocol):
    @property
    def kind(self) -> Literal["formulation", "product"]: ...

    @property
    def id(self) -> int: ...

    @property
    def title(self) -> str: ...

    @property
    def subtitle(self) -> str: ...

    @property
    def formulation_id(self) -> int: ...

    @property
    def formulation_key(self) -> str: ...

    @property
    def is_scheduled(self) -> bool: ...

    @property
    def channel(self) -> str | None: ...

    @property
    def ceiling_unit_price_ex_gst(self) -> Decimal | None: ...

    @property
    def ceiling_unit(self) -> str | None: ...

    @property
    def mrp_unit(self) -> Decimal | None: ...

    @property
    def pack_unit(self) -> str | None: ...

    @property
    def score(self) -> Decimal: ...


class SearchPageLike(Protocol):
    @property
    def items(self) -> Sequence[SearchHitLike]: ...


class CandidateSearchProtocol(Protocol):
    async def search(
        self, query: str, *, limit: int = 20, cursor: str | None = None
    ) -> SearchPageLike: ...


@dataclass(frozen=True, slots=True)
class GroundedCandidate:
    kind: Literal["formulation", "product"]
    id: int
    title: str
    subtitle: str
    formulation_id: int
    formulation_key: str
    is_scheduled: bool
    channel: str | None
    ceiling_unit_price_ex_gst: Decimal | None
    ceiling_unit: str | None
    mrp_unit: Decimal | None
    pack_unit: str | None
    score: Decimal


@dataclass(frozen=True, slots=True)
class GroundedLine:
    line: ExtractedLine
    candidates: tuple[GroundedCandidate, ...]
    suggested_candidate_index: int | None
    abstained: bool
    abstention_reason: str | None
    requires_confirmation: bool = True


def _strip_rx_prefixes(tokens: list[str]) -> list[str]:
    idx = 0
    while idx < len(tokens) - 1 and tokens[idx] in _RX_PREFIX_TOKENS:
        idx += 1
    return tokens[idx:]


def _consonant_skeleton(text: str) -> str:
    """Lightweight phonetic key tolerant of Indian spelling drift (amoxycillin/amoxicillin)."""
    alpha = _NON_ALPHA.sub("", text.casefold())
    if not alpha:
        return ""
    # Fold common pharmaceutical phonetic equivalents before stripping vowels.
    folded = alpha.replace("ph", "f").replace("y", "i").replace("ck", "k").replace("c", "k")
    # Collapse doubled letters (e.g. amoxicillin vs amoxicilin).
    deduped = re.sub(r"(.)\1+", r"\1", folded)
    head = deduped[0]
    tail = _VOWELS.sub("", deduped[1:])
    return head + tail


def _extract_strength_nums(text: str | None) -> frozenset[str]:
    if not text:
        return frozenset()
    parsed = parse_search_query(f"drug {text}")
    nums = set(parsed.strength_tokens)
    for tok in normalize_search_text(text).split():
        if tok.replace(".", "", 1).isdigit():
            nums.add(tok)
    return frozenset(nums)


def _canonical_form(text: str | None) -> str | None:
    if not text:
        return None
    norm = normalize_search_text(text)
    tokens = set(norm.split())
    for canonical, aliases in _FORM_SYNONYMS.items():
        if tokens & aliases:
            return canonical
    return None


def _edit_ratio(a: str, b: str) -> Decimal:
    if not a or not b:
        return _ZERO
    ratio = SequenceMatcher(None, a, b).ratio()
    return Decimal(f"{ratio:.4f}")


def _clamp01(value: Decimal) -> Decimal:
    if value < _ZERO:
        return _ZERO
    if value > _ONE:
        return _ONE
    return value.quantize(_SCORE_QUANT, rounding=ROUND_HALF_UP)


def score_candidate(
    *,
    query_name: str,
    query_strength_nums: frozenset[str],
    query_form: str | None,
    hit: SearchHitLike,
) -> Decimal:
    """Deterministic [0, 1] candidate score combining search, token, edit, phonetic and strength."""
    q_parsed = parse_search_query(query_name)
    q_name_core = q_parsed.name_part or q_parsed.normalized
    q_tokens = frozenset(q_name_core.split())

    hit_title_parsed = parse_search_query(hit.title)
    hit_name_core = hit_title_parsed.name_part or hit_title_parsed.normalized
    hit_key_norm = normalize_search_text(hit.formulation_key.replace("|", " "))
    hit_subtitle_norm = normalize_search_text(hit.subtitle)

    hit_name_tokens = frozenset(hit_name_core.split())
    hit_all_tokens = hit_name_tokens | frozenset(hit_key_norm.split())

    # 1. Normalized DB search rank score (weight 0.25)
    search_norm = min(_ONE, max(_ZERO, hit.score / _SEARCH_SCORE_CAP))

    # 2. Token-set overlap: blend containment (how much of query appears in candidate)
    #    and Jaccard (penalizing extra unrelated ingredients, e.g. FDCs vs single salt).
    if q_tokens and hit_name_tokens:
        overlap = len(q_tokens & hit_all_tokens)
        containment = Decimal(overlap) / Decimal(len(q_tokens))
        union_size = len(q_tokens | hit_name_tokens)
        jaccard = Decimal(len(q_tokens & hit_name_tokens)) / Decimal(union_size)
        token_score = Decimal("0.55") * containment + Decimal("0.45") * jaccard
    else:
        token_score = _ZERO

    # 3. Edit similarity on drug-name core (weight 0.25)
    edit_score = _edit_ratio(q_name_core, hit_name_core)

    # 4. Phonetic consonant-skeleton similarity (weight 0.15)
    phonetic_score = _edit_ratio(
        _consonant_skeleton(q_name_core),
        _consonant_skeleton(hit_name_core),
    )

    combined = (
        Decimal("0.25") * search_norm
        + Decimal("0.35") * token_score
        + Decimal("0.25") * edit_score
        + Decimal("0.15") * phonetic_score
    )

    # 5. Exact strength & dosage-form alignment adjustments
    hit_strength_nums = _extract_strength_nums(f"{hit.title} {hit_key_norm}")
    if query_strength_nums:
        if query_strength_nums.issubset(hit_strength_nums):
            combined += Decimal("0.100")
        elif hit_strength_nums:
            # Explicit strength conflict (e.g. extracted 500mg vs candidate 1000mg).
            combined -= Decimal("0.220")

    hit_form = _canonical_form(f"{hit_subtitle_norm} {hit_key_norm}")
    if query_form and hit_form:
        if query_form == hit_form:
            combined += Decimal("0.040")
        else:
            combined -= Decimal("0.060")

    return _clamp01(combined)


class PrescriptionGrounder:
    """Deterministically grounds extracted OCR lines against the catalogue."""

    def __init__(
        self,
        search_provider: CandidateSearchProtocol,
        *,
        min_score: Decimal = DEFAULT_MIN_SCORE,
        min_margin: Decimal = DEFAULT_MIN_MARGIN,
        min_confidence: Decimal = DEFAULT_MIN_CONFIDENCE,
        max_candidates: int = MAX_CANDIDATES,
    ) -> None:
        self._search = search_provider
        self._min_score = min_score
        self._min_margin = min_margin
        self._min_confidence = min_confidence
        self._max_candidates = max_candidates

    async def ground_line(self, line: ExtractedLine) -> GroundedLine:
        """Retrieve top-5 catalogue candidates and apply abstention rules."""
        raw_name = (line.extracted.name or "").strip()
        has_illegible_marker = (
            _ILLEGIBLE_MARKER in raw_name.casefold()
            or _ILLEGIBLE_MARKER in line.raw_text.casefold()
        )
        cleaned_name_src = raw_name.replace(_ILLEGIBLE_MARKER, " ").strip()
        norm_tokens = _strip_rx_prefixes(normalize_search_text(cleaned_name_src).split())
        query_name = " ".join(norm_tokens)

        if not query_name:
            return GroundedLine(
                line=line,
                candidates=(),
                suggested_candidate_index=None,
                abstained=True,
                abstention_reason="no_usable_medicine_name",
                requires_confirmation=True,
            )

        strength_text = (line.extracted.strength or "").strip()
        query_strength_nums = _extract_strength_nums(f"{cleaned_name_src} {strength_text}")
        query_form = _canonical_form(line.extracted.form) or _canonical_form(line.raw_text)

        full_query = f"{query_name} {strength_text}".strip() if strength_text else query_name
        hits = list((await self._search.search(full_query, limit=15)).items)
        if not hits and strength_text:
            hits = list((await self._search.search(query_name, limit=15)).items)

        deduped: dict[tuple[str, int], GroundedCandidate] = {}
        for hit in hits:
            key = (hit.kind, hit.id)
            if key in deduped:
                continue
            cand_score = score_candidate(
                query_name=query_name,
                query_strength_nums=query_strength_nums,
                query_form=query_form,
                hit=hit,
            )
            deduped[key] = GroundedCandidate(
                kind=hit.kind,
                id=hit.id,
                title=hit.title,
                subtitle=hit.subtitle,
                formulation_id=hit.formulation_id,
                formulation_key=hit.formulation_key,
                is_scheduled=hit.is_scheduled,
                channel=hit.channel,
                ceiling_unit_price_ex_gst=hit.ceiling_unit_price_ex_gst,
                ceiling_unit=hit.ceiling_unit,
                mrp_unit=hit.mrp_unit,
                pack_unit=hit.pack_unit,
                score=cand_score,
            )

        ranked = sorted(
            deduped.values(),
            key=lambda c: (-c.score, not c.is_scheduled, c.kind, c.id),
        )[: self._max_candidates]
        candidates = tuple(ranked)

        reason = self._abstention_reason(
            line=line,
            candidates=candidates,
            has_illegible_marker=has_illegible_marker,
        )
        if reason is not None:
            return GroundedLine(
                line=line,
                candidates=candidates,
                suggested_candidate_index=None,
                abstained=True,
                abstention_reason=reason,
                requires_confirmation=True,
            )

        return GroundedLine(
            line=line,
            candidates=candidates,
            suggested_candidate_index=0,
            abstained=False,
            abstention_reason=None,
            requires_confirmation=True,
        )

    def _abstention_reason(
        self,
        *,
        line: ExtractedLine,
        candidates: tuple[GroundedCandidate, ...],
        has_illegible_marker: bool,
    ) -> str | None:
        if not candidates:
            return "no_candidates"
        if has_illegible_marker or line.legibility != "clear":
            return "illegible_line"
        if line.confidence < self._min_confidence:
            return "low_ocr_confidence"
        top = candidates[0]
        if top.score < self._min_score:
            return "below_score_threshold"
        if len(candidates) >= 2 and (top.score - candidates[1].score) < self._min_margin:
            return "ambiguous_candidates"
        return None
