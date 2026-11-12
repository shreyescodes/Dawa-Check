"""Versioned public API. Endpoints arrive in Phase 4; the prefix is fixed now."""

from fastapi import APIRouter

router = APIRouter(prefix="/v1")
