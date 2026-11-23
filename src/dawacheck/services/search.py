"""PostgreSQL `pg_trgm` + prefix `tsvector` search implementation (ADR-002).

Ranking order (SPEC §7):
  exact name match > prefix match > full-token prefix tsvector > trigram
  word similarity, boosted for matching strength tokens and scheduled
  formulations. Only trusted product mappings (`official_list`, `curated_csv`)
  appear in product hits.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.domain.search import ParsedQuery, parse_search_query
from dawacheck.services.cursor import decode_cursor, encode_cursor
from dawacheck.services.ports import SearchHit, SearchPage

_SCORE_QUANT = Decimal("0.001")

# Single combined SQL query across formulations and trusted products. Uses GIN
# indexes (`ix_formulation_search_tsv`, `ix_ingredient_inn_trgm`,
# `ix_product_search_tsv`, `ix_product_search_trgm`) for candidate retrieval
# and ranks candidates deterministically.
_SEARCH_SQL = text(
    """
    WITH form_candidates AS (
        SELECT f.id
        FROM formulation f
        WHERE to_tsvector('simple', f.search_text) @@ to_tsquery('simple', :prefix_tsq)
        UNION
        SELECT f.id
        FROM formulation f
        WHERE :use_name_tsq
          AND to_tsvector('simple', f.search_text) @@ to_tsquery('simple', :name_tsq)
        UNION
        SELECT fc.formulation_id AS id
        FROM formulation_component fc
        JOIN ingredient i ON i.id = fc.ingredient_id
        WHERE :use_trgm AND i.inn_name % :name_part
        UNION
        SELECT f.id
        FROM formulation f
        WHERE :use_trgm AND f.search_text %> :name_part
    ),
    form_scored AS (
        SELECT
            'formulation'::text AS kind,
            f.id AS id,
            coalesce(
                (
                    SELECT string_agg(
                        i.display_name || ' ' || fc.strength_key,
                        ' + '
                        ORDER BY i.inn_name
                    )
                    FROM formulation_component fc
                    JOIN ingredient i ON i.id = fc.ingredient_id
                    WHERE fc.formulation_id = f.id
                ),
                f.key
            ) AS title,
            replace(f.dosage_form, '_', ' ')
                || CASE WHEN f.release_type = 'ir'
                        THEN ''
                        ELSE ' (' || upper(f.release_type) || ')' END
                || ' · ' || f.route AS subtitle,
            f.id AS formulation_id,
            f.key AS formulation_key,
            f.is_scheduled AS is_scheduled,
            NULL::text AS channel,
            cp.unit_price_ex_gst AS ceiling_unit_price_ex_gst,
            cp.unit AS ceiling_unit,
            NULL::numeric(12, 4) AS mrp_unit,
            NULL::text AS pack_unit,
            (
                CASE WHEN EXISTS (
                    SELECT 1
                    FROM formulation_component fc
                    JOIN ingredient i ON i.id = fc.ingredient_id
                    WHERE fc.formulation_id = f.id AND i.inn_name = :name_part
                ) THEN 100.0 ELSE 0.0 END
                + CASE WHEN f.search_text LIKE :name_prefix THEN 50.0 ELSE 0.0 END
                + CASE WHEN to_tsvector('simple', f.search_text)
                            @@ to_tsquery('simple', :prefix_tsq)
                       THEN 35.0 ELSE 0.0 END
                + CASE WHEN :has_strength
                        AND to_tsvector('simple', f.search_text)
                            @@ to_tsquery('simple', :strength_tsq)
                       THEN 25.0 ELSE 0.0 END
                + (word_similarity(:name_part, f.search_text) * 40.0)
                + CASE WHEN f.is_scheduled THEN 5.0 ELSE 0.0 END
            ) AS score
        FROM form_candidates c
        JOIN formulation f ON f.id = c.id
        LEFT JOIN LATERAL (
            SELECT unit_price_ex_gst, unit
            FROM ceiling_price
            WHERE formulation_id = f.id AND valid_to IS NULL
            ORDER BY valid_from DESC
            LIMIT 1
        ) cp ON true
    ),
    prod_candidates AS (
        SELECT p.id
        FROM product p
        WHERE p.mapping_source IN ('official_list', 'curated_csv')
          AND p.formulation_id IS NOT NULL
          AND to_tsvector('simple', p.search_text) @@ to_tsquery('simple', :prefix_tsq)
        UNION
        SELECT p.id
        FROM product p
        WHERE p.mapping_source IN ('official_list', 'curated_csv')
          AND p.formulation_id IS NOT NULL
          AND :use_trgm
          AND p.search_text %> :name_part
    ),
    prod_scored AS (
        SELECT
            'product'::text AS kind,
            p.id AS id,
            p.brand_name AS title,
            coalesce(p.manufacturer || ' · ', '') || p.pack_desc AS subtitle,
            f.id AS formulation_id,
            f.key AS formulation_key,
            f.is_scheduled AS is_scheduled,
            p.channel AS channel,
            cp.unit_price_ex_gst AS ceiling_unit_price_ex_gst,
            cp.unit AS ceiling_unit,
            pr.mrp_unit AS mrp_unit,
            p.pack_unit AS pack_unit,
            (
                CASE WHEN lower(p.brand_name) = :full_norm
                       OR lower(p.brand_name) = :name_part
                       OR p.search_text LIKE :full_prefix
                     THEN 105.0 ELSE 0.0 END
                + CASE WHEN p.search_text LIKE :name_prefix THEN 50.0 ELSE 0.0 END
                + CASE WHEN to_tsvector('simple', p.search_text)
                            @@ to_tsquery('simple', :prefix_tsq)
                       THEN 35.0 ELSE 0.0 END
                + CASE WHEN :has_strength
                        AND to_tsvector('simple', p.search_text)
                            @@ to_tsquery('simple', :strength_tsq)
                       THEN 25.0 ELSE 0.0 END
                + (word_similarity(:name_part, p.search_text) * 40.0)
                + CASE WHEN f.is_scheduled THEN 5.0 ELSE 0.0 END
            ) AS score
        FROM prod_candidates pc
        JOIN product p ON p.id = pc.id
        JOIN formulation f ON f.id = p.formulation_id
        LEFT JOIN price pr ON pr.product_id = p.id AND pr.valid_to IS NULL
        LEFT JOIN LATERAL (
            SELECT unit_price_ex_gst, unit
            FROM ceiling_price
            WHERE formulation_id = f.id AND valid_to IS NULL
            ORDER BY valid_from DESC
            LIMIT 1
        ) cp ON true
    ),
    combined AS (
        SELECT * FROM form_scored
        UNION ALL
        SELECT * FROM prod_scored
    )
    SELECT
        kind,
        id,
        title,
        subtitle,
        formulation_id,
        formulation_key,
        is_scheduled,
        channel,
        ceiling_unit_price_ex_gst,
        ceiling_unit,
        mrp_unit,
        pack_unit,
        score
    FROM combined
    WHERE score > 0
    ORDER BY score DESC, is_scheduled DESC, kind ASC, id ASC
    LIMIT :page_limit
    OFFSET :page_offset
    """
)


def _prefix_tsquery(tokens: tuple[str, ...]) -> str:
    # Tokens come from normalize_search_text (strictly [a-z0-9.]+), safe for to_tsquery.
    return " & ".join(f"{tok}:*" for tok in tokens if tok)


def _exact_tsquery(tokens: tuple[str, ...]) -> str:
    return " & ".join(tok for tok in tokens if tok)


def _build_params(parsed: ParsedQuery, *, limit: int, offset: int) -> dict[str, Any]:
    name_tokens = tuple(parsed.name_part.split())
    prefix_tsq = _prefix_tsquery(parsed.tokens)
    name_tsq = _prefix_tsquery(name_tokens)
    strength_tsq = _exact_tsquery(parsed.strength_tokens)
    return {
        "full_norm": parsed.normalized,
        "full_prefix": f"{parsed.normalized}%",
        "name_part": parsed.name_part,
        "name_prefix": f"{parsed.name_part}%",
        "prefix_tsq": prefix_tsq,
        "name_tsq": name_tsq or prefix_tsq,
        "use_name_tsq": bool(name_tsq) and name_tsq != prefix_tsq,
        "strength_tsq": strength_tsq or prefix_tsq,
        "has_strength": bool(parsed.strength_tokens),
        # Short tokens (<= 4 chars, e.g. "dolo", "ors") have <= 5 trigrams, so a
        # 0.40 word-similarity threshold fans out across unrelated rows; prefix
        # tsvector carries short queries cleanly while pg_trgm handles 5+ char typos.
        "use_trgm": len(parsed.name_part) >= 5,
        "page_limit": limit + 1,
        "page_offset": offset,
    }


class PostgresSearchProvider:
    """`SearchProvider` backed by PostgreSQL `pg_trgm` + `tsvector` GIN indexes."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def search(self, query: str, *, limit: int = 20, cursor: str | None = None) -> SearchPage:
        parsed = parse_search_query(query)
        offset = decode_cursor(cursor)
        if not parsed.normalized:
            return SearchPage(items=(), next_cursor=None)

        params = _build_params(parsed, limit=limit, offset=offset)
        async with self._session_factory() as session:
            # Lower word_similarity_threshold slightly for 1-2 character typos on
            # long drug names (e.g. "paracetmol" -> "paracetamol", sim ~0.53).
            await session.execute(text("SET LOCAL pg_trgm.word_similarity_threshold = 0.40"))
            await session.execute(text("SET LOCAL pg_trgm.similarity_threshold = 0.30"))
            rows = (await session.execute(_SEARCH_SQL, params)).mappings().all()

        has_more = len(rows) > limit
        page_rows = rows[:limit]
        hits = tuple(
            SearchHit(
                kind=row["kind"],
                id=int(row["id"]),
                title=str(row["title"]),
                subtitle=str(row["subtitle"]),
                formulation_id=int(row["formulation_id"]),
                formulation_key=str(row["formulation_key"]),
                is_scheduled=bool(row["is_scheduled"]),
                channel=row["channel"],
                ceiling_unit_price_ex_gst=row["ceiling_unit_price_ex_gst"],
                ceiling_unit=row["ceiling_unit"],
                mrp_unit=row["mrp_unit"],
                pack_unit=row["pack_unit"],
                score=Decimal(str(row["score"])).quantize(_SCORE_QUANT, rounding=ROUND_HALF_UP),
            )
            for row in page_rows
        )
        next_cursor = encode_cursor(offset + limit) if has_more else None
        return SearchPage(items=hits, next_cursor=next_cursor)
