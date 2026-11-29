"""HTTP API for SiliconAI (Phase 10). Run with ``siliconai serve`` (binds to 127.0.0.1).

Endpoints:

| Method | Path | What |
|---|---|---|
| GET | `/health` | liveness |
| POST | `/analyses` | upload RTL (multipart `files`, form `platform`, optional `top`) → report |
| GET | `/analyses` | recent analyses |
| GET | `/analyses/{id}` | one report (JSON) |
| GET | `/analyses/{id}/report` | one report (HTML) |

Security (ARCHITECTURE.md §7; docs/app.md):
- Upload size is capped twice: by Content-Length before the body is read, and per file while
  reading. Files are checked again by ``rtl_intelligence.inputs`` (names, types, includes,
  file-access tasks).
- Uploaded RTL is never executed. Tools run in a private staging directory with timeouts and
  memory limits, and at most ``max_concurrent`` analyses run at once (503 beyond that).
- Error responses carry a safe message only. Unexpected errors return a generic message and an
  id that matches the server log; there are no tracebacks.
- The HTML report escapes every value and is served with a restrictive Content-Security-Policy.
- Browser attacks on a local server: no CORS headers are sent, so other sites cannot read
  responses; a POST whose ``Origin`` is another site is refused (cross-site form submission);
  and only allowlisted ``Host`` headers are answered (DNS rebinding).
- A POST must declare its Content-Length: a chunked upload would otherwise be spooled to disk
  in full before any size check.
- **There is no authentication.** The server is meant for local use and binds to 127.0.0.1 by
  default (docs/app.md, limitations).
"""

from __future__ import annotations

import logging
import uuid
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from siliconai.app.service import AppConfig, Service, ServiceBusy, render_report_html
from siliconai.rtl_intelligence.inputs import RtlInputError

log = logging.getLogger(__name__)
FORM_OVERHEAD = 64 * 1024  # multipart framing and form fields
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
HTML_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def create_app(service: Service | None = None) -> FastAPI:
    app = FastAPI(title="SiliconAI", version="0.1.0", docs_url="/docs", redoc_url=None)
    svc = service or Service(AppConfig.from_env())
    app.state.service = svc
    limits = svc.config.limits

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
            size = request.headers.get("content-length")
            if size is None:
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            try:
                too_big = int(size) > limits.total_bytes + FORM_OVERHEAD
            except ValueError:
                return JSONResponse({"detail": "invalid Content-Length"}, status_code=400)
            if too_big:
                return JSONResponse({"detail": "upload too large"}, status_code=413)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    # added last, so it runs first: unknown Host headers never reach the routes
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(svc.config.allowed_hosts))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):  # noqa: ARG001
        error_id = uuid.uuid4().hex[:12]
        log.exception("unhandled error %s", error_id)
        return JSONResponse({"detail": "internal error", "error_id": error_id}, status_code=500)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/analyses")
    def create_analysis(
        files: list[UploadFile] = File(...),  # noqa: B008
        platform: str = Form(...),
        top: str | None = Form(None),
    ) -> dict:
        if len(files) > limits.files:
            raise HTTPException(400, f"too many files (max {limits.files})")
        data: dict[str, bytes] = {}
        total = 0
        for f in files:
            name = f.filename or ""
            content = f.file.read(limits.file_bytes + 1)
            if len(content) > limits.file_bytes:
                raise HTTPException(413, f"{name}: file too large")
            total += len(content)
            if total > limits.total_bytes:
                raise HTTPException(413, "upload too large")
            if name in data:
                raise HTTPException(400, "duplicate file names")
            data[name] = content
        try:
            return svc.analyse(data, top or None, platform)
        except RtlInputError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ServiceBusy as exc:
            raise HTTPException(503, str(exc), headers={"Retry-After": "60"}) from exc

    @app.get("/analyses")
    def list_analyses(limit: int = 50) -> list[dict]:
        return svc.history.list(limit)

    @app.get("/analyses/{analysis_id}")
    def get_analysis(analysis_id: str) -> dict:
        report = svc.history.get(analysis_id)
        if report is None:
            raise HTTPException(404, "no such analysis")
        return report

    @app.get("/analyses/{analysis_id}/report", response_class=HTMLResponse)
    def get_report(analysis_id: str) -> HTMLResponse:
        report = svc.history.get(analysis_id)
        if report is None:
            raise HTTPException(404, "no such analysis")
        return HTMLResponse(render_report_html(report), headers=HTML_HEADERS)

    return app
