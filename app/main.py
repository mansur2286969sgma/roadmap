import base64
import hashlib
import html
import logging
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import router
from app.database import SessionLocal

app = FastAPI(
    title="Road Priority · Петропавловск",
    version="1.0.0",
    description="Система поддержки решений. Стоимости ремонта условные.",
)
app.include_router(router)
STATIC = Path(__file__).parent / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")


def content_security_policy(page: str) -> str:
    """Only our own scripts run. The small inline one in <head> is allowed by its hash."""
    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'"
        for code in re.findall(r"<script>(.*?)</script>", page, re.S)
    )
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src 'self' {hashes}",
            "style-src 'self' 'unsafe-inline'",  # chart bars and boxes are placed by style=""
            "img-src 'self' data: blob: https://tile.openstreetmap.org",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


INDEX_HEADERS = {
    "Content-Security-Policy": content_security_policy(INDEX),
    # Ask the server every time: after an update nobody gets old scripts with a new page.
    "Cache-Control": "no-cache",
}


class FreshStaticFiles(StaticFiles):
    """Static files that the browser checks for changes; unchanged ones cost an empty 304."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", FreshStaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(ValueError)
async def invalid_value(request: Request, error: ValueError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(LookupError)
async def missing_item(request: Request, error: LookupError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(error)})


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
    logging.getLogger(__name__).error("Database request failed: %s", type(error).__name__)
    return JSONResponse(status_code=503, content={"detail": "База данных временно недоступна"})


@app.get("/", include_in_schema=False)
def index(request: Request) -> HTMLResponse:
    # Messengers want absolute addresses in the link preview.
    origin = html.escape(str(request.base_url).rstrip("/"), quote=True)
    return HTMLResponse(INDEX.replace("{{origin}}", origin), headers=INDEX_HEADERS)


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    with SessionLocal() as db:
        db.execute(text("SELECT 1 FROM app_settings LIMIT 1"))
    return {"status": "ready"}
