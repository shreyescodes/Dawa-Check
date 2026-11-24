"""Version 1 public read API (`/v1`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from dawacheck.api.rate_limit import enforce_rate_limit
from dawacheck.api.v1.analysis import router as analysis_router
from dawacheck.api.v1.formulations import router as formulations_router
from dawacheck.api.v1.meta import router as meta_router
from dawacheck.api.v1.prescriptions import router as prescriptions_router
from dawacheck.api.v1.products import router as products_router
from dawacheck.api.v1.search import router as search_router
from dawacheck.api.v1.stores import router as stores_router

router = APIRouter(prefix="/v1", dependencies=[Depends(enforce_rate_limit)])
router.include_router(search_router)
router.include_router(formulations_router)
router.include_router(products_router)
router.include_router(prescriptions_router)
router.include_router(analysis_router)
router.include_router(stores_router)
router.include_router(meta_router)
