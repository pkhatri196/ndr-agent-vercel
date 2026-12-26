"""Scheduled work for serverless hosting.

Vercel has no long-running process, so an external scheduler (cron-job.org, every minute)
or Vercel Cron calls /api/cron/tick. Each tick: poll a page of NDRs, send due reminders,
retry TMS writes that are still pending (with their original Idempotency-Key).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_session
from ..services import tick

router = APIRouter(prefix="/api/cron", tags=["cron"])


def _auth(authorization: str | None = Header(default=None), secret: str | None = Query(default=None)) -> None:
    if not settings.cron_secret:
        return
    if authorization == f"Bearer {settings.cron_secret}" or secret == settings.cron_secret:
        return
    raise HTTPException(401, "bad cron secret")


@router.api_route("/tick", methods=["GET", "POST"], dependencies=[Depends(_auth)])
def cron_tick(user_agent: str | None = Header(default=None), s: Session = Depends(get_session)) -> dict:
    source = "vercel-cron" if (user_agent or "").lower().startswith("vercel-cron") else "scheduler"
    return tick(s, source=source)
