import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.database.session import engine
from app.licensing import gate
from app.licensing import service as licensing

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Load the local models now, so the first question doesn't spend its time (and the browser's patience) on it.
    from app.rag.embeddings import get_embedding_provider

    get_embedding_provider()
    if settings.rerank_enabled:
        from app.rag.reranker import get_reranker

        get_reranker()
    logging.getLogger("knowledgehub").info("Models loaded")
    licensing.start_background()  # installed app only: regular licence check-ins
    yield
    licensing.stop_background()


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    description="AI-powered Research and Document Intelligence",
    version="0.1.0",
)
app.include_router(api_router)


@app.middleware("http")
async def require_licence(request: Request, call_next):
    """Installed app: every API call is checked against the stored licence and this computer's clock (no internet
    needed). Rules: app/licensing/gate.py and docs/licensing-guide.md."""
    if licensing.desktop_mode() and request.url.path.startswith("/api/"):
        licensing.tick()
        state = licensing.current()
        if not gate.allowed(request.method, request.url.path, state):
            return JSONResponse(
                {"detail": gate.refusal_message(state), "code": state.code},
                status_code=402,
                headers={"X-Licence-Code": state.code},
            )
    return await call_next(request)


@app.get("/")
def root():
    return {"message": f"{settings.app_name} API", "status": "running"}


@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            pgvector = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
        database = "ok"
    except Exception:  # noqa: BLE001 - health must report, not raise
        pgvector, database = None, "unavailable"
    return {"status": "healthy", "database": database, "pgvector": pgvector}
