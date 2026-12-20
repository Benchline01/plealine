"""Firm Memory API: one deployment per firm."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.config import get_settings
from .core.db import close_pool, connection, migrate
from .routes import admin, ask, audit_routes, auth, documents, integrity, query, speakers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    applied = migrate()
    if applied:
        logging.getLogger(__name__).info("Applied migrations: %s", applied)
    yield
    close_pool()


app = FastAPI(title="Firm Memory API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Range", "Content-Disposition"])

for r in (auth.router, admin.router, documents.router, integrity.router, ask.router, query.router, speakers.router,
          audit_routes.router):
    app.include_router(r)


@app.get("/v1/health")
def health():
    s = get_settings()
    with connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True, "firm": s.firm_name, "embed": f"{s.embed_provider}:{s.embed_model}",
            "llm": f"{s.llm_provider}:{s.llm_model}"}
