from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import chat, cron, eval as eval_api, ops, webhooks
from .config import ROOT_DIR, settings
from .db import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Dellivery NDR Rescue Agent", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health() -> dict:
    init_db()
    return {
        "ok": True,
        "db": settings.database_url.split(":", 1)[0],
        "eval_hooks": settings.eval_hooks_enabled,
        "llm": settings.llm_active,
        "tms_key_configured": bool(settings.tms_api_key),
    }


for r in (eval_api.router, chat.router, ops.router, cron.router, webhooks.router):
    app.include_router(r)

# Local dev / single-server deploys: serve the built React app. (On Vercel the CDN serves it.)
DIST = ROOT_DIR / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
