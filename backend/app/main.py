from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Error, connect
from psycopg_pool import PoolTimeout
from google.genai.errors import APIError
from app.core.config import settings
from app.core.database import pool, get_db_conn
from app.api.routes import router as api_router

logger = logging.getLogger(__name__)


def migrate_database():
    migration = Path(__file__).resolve().parents[1] / "migrations" / "001_verirag.sql"
    with connect(settings.DATABASE_URL, autocommit=True, connect_timeout=10) as conn:
        applied = conn.execute("SELECT to_regproc('public.verirag_search_chunks') IS NOT NULL").fetchone()[0]
        if not applied:
            conn.execute(migration.read_text(encoding="utf-8"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.AUTO_MIGRATE:
        await run_in_threadpool(migrate_database)
    pool.open()
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="Evaluated RAG Document Assistant API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip().rstrip("/") for origin in settings.FRONTEND_URL.split(",") if origin.strip()],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-Workspace-Key"],
    expose_headers=["X-Workspace-Scoped"],
)

app.include_router(api_router)


@app.middleware("http")
async def disable_workspace_caching(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Workspace-Scoped"] = "1"
    return response


@app.get("/health")
def health_check():
    try:
        with get_db_conn() as conn:
            conn.execute("SELECT workspace_hash FROM public.documents LIMIT 0")
            conn.execute("SELECT verirag_search_text FROM public.document_chunks LIMIT 0")
            conn.execute("""
                SELECT * FROM public.verirag_search_chunks(
                    NULL::uuid, ''::text, NULL::vector, 1, NULL::text
                ) LIMIT 0
            """)
        return {"status": "healthy", "database": "ready"}
    except (Error, PoolTimeout):
        return JSONResponse({"status": "unavailable", "database": "not ready"}, status_code=503)


@app.exception_handler(Error)
@app.exception_handler(PoolTimeout)
async def database_unavailable(request: Request, error: Exception):
    logger.warning("Database request failed (%s)", type(error).__name__)
    return JSONResponse({"detail": "The document database is temporarily unavailable."}, status_code=503)


@app.exception_handler(APIError)
async def model_unavailable(request: Request, error: APIError):
    logger.warning("Gemini request failed (status %s)", error.code)
    status = 429 if error.code == 429 else 503
    return JSONResponse({"detail": "The AI service is temporarily unavailable. Please try again."}, status_code=status)
