from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Error, connect
from psycopg_pool import PoolTimeout
from google.genai.errors import APIError
from app.core.config import settings
from app.core.database import pool, get_db_conn
from app.core.upload_limit import UploadRequestLimit
from app.api.routes import router as api_router

logger = logging.getLogger(__name__)


def migrate_database():
    directory = Path(__file__).resolve().parents[1] / "migrations"
    migrations = [
        ("public.verirag_search_chunks", "001_verirag.sql"),
        ("public.verirag_keyword_chunks", "002_keyword_fallback.sql"),
    ]
    with connect(settings.DATABASE_URL, autocommit=True, connect_timeout=10) as conn:
        for marker, filename in migrations:
            applied = conn.execute("SELECT to_regproc(%s) IS NOT NULL", (marker,)).fetchone()[0]
            if not applied:
                conn.execute((directory / filename).read_text(encoding="utf-8"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.AUTO_MIGRATE:
        try:
            await run_in_threadpool(migrate_database)
        except Error as error:
            logger.error("Database startup migration failed (%s, SQLSTATE=%s)", type(error).__name__, error.sqlstate)
            raise RuntimeError("Database startup migration failed. Check connectivity and migration permissions.") from None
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

app.add_middleware(UploadRequestLimit)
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
            conn.execute("SELECT * FROM public.verirag_keyword_chunks(NULL::uuid, '', 1, NULL::text) LIMIT 0")
        return {"status": "healthy", "database": "ready", "keyword_search": "ready"}
    except (Error, PoolTimeout) as error:
        logger.warning("Database readiness check failed (%s, SQLSTATE=%s)", type(error).__name__, getattr(error, "sqlstate", None))
        return JSONResponse({"status": "unavailable", "database": "not ready"}, status_code=503)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    details = [{key: issue[key] for key in ("loc", "msg", "type")} for issue in error.errors()]
    return JSONResponse({"detail": details}, status_code=422)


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
