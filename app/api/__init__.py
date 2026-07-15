"""Сборка JSON API под префиксом /api."""
from __future__ import annotations

from fastapi import APIRouter

from app.api import alerts, audit, auth, balance, statuses, stores, users

router = APIRouter(prefix="/api")
router.include_router(auth.router)
router.include_router(stores.router)
router.include_router(balance.router)
router.include_router(statuses.router)
router.include_router(alerts.router)
router.include_router(users.router)
router.include_router(audit.router)

__all__ = ["router"]
