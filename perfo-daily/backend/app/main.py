from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import SessionLocal, init_db
from .routers import admin, auth, brief, cards, google, imports, rules, setup, status, update
from .security import SecurityHeadersMiddleware, purge_expired_sessions

logging.basicConfig(level=logging.DEBUG if settings.debug else logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("perfo")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as db:
        purge_expired_sessions(db)
        from .pipeline.accounts import sync_accounts_from_yaml
        sync_accounts_from_yaml(db)
    log.info("%s start (env=%s)", settings.app_name, settings.env)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan,
              docs_url="/api/docs" if not settings.is_prod else None,
              redoc_url=None, openapi_url="/api/openapi.json" if not settings.is_prod else None)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)

app.include_router(auth.router)
app.include_router(cards.router)
app.include_router(rules.router)
app.include_router(imports.router)
app.include_router(status.router)
app.include_router(setup.router)
app.include_router(google.router)
app.include_router(update.router)
app.include_router(admin.router)
app.include_router(brief.router)


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    log.exception("Nieobsłużony błąd: %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Błąd serwera"}, status_code=500)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.app_name, "env": settings.env}


# Zbudowany frontend (frontend/dist) serwowany z backendu — jeden proces w prod.
_dist = settings.frontend_dist
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return FileResponse(_dist / "index.html")
