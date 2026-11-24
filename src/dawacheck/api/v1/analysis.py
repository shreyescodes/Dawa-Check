"""Stateless analysis endpoint: `POST /v1/analysis`."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from dawacheck.api.caching import NO_STORE_CACHE_CONTROL
from dawacheck.api.v1.mappers import map_analysis_result
from dawacheck.api.v1.schemas import PROBLEM_RESPONSES, AnalysisRequest, AnalysisResponse
from dawacheck.services.analysis import AnalysisItemInput, AnalysisService

router = APIRouter(tags=["analysis"])


@router.post(
    "/analysis",
    response_model=AnalysisResponse,
    responses=PROBLEM_RESPONSES,
    summary="Stateless comparison of confirmed medicines and optional pack MRPs",
)
async def analyse_items(request: Request, body: AnalysisRequest) -> Response:
    service: AnalysisService = request.app.state.analysis_service
    inputs = tuple(
        AnalysisItemInput(
            formulation_id=item.formulation_id,
            product_id=item.product_id,
            user_mrp_pack=item.user_mrp_pack,
            user_pack_qty=item.user_pack_qty,
            user_pack_unit=item.user_pack_unit,
            user_pack_desc=item.user_pack_desc,
            user_mrp_date=item.user_mrp_date,
            pack_confirmed=item.pack_confirmed,
            quantity_needed=item.quantity_needed,
        )
        for item in body.items
    )
    result = await service.analyse(inputs)
    payload = map_analysis_result(result)
    return Response(
        content=payload.model_dump_json().encode("utf-8"),
        status_code=200,
        media_type="application/json",
        headers={"Cache-Control": NO_STORE_CACHE_CONTROL},
    )
