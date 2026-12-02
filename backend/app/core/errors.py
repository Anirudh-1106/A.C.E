"""Central error types and handlers. Every error reaches the client as
``{"error": {"code": str, "message": str}}``, without stack traces."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

log = get_logger("errors")


class AceError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class NotFoundError(AceError):
    status_code = 404
    code = "not_found"


class ValidationFailed(AceError):
    status_code = 422
    code = "validation_failed"


class ProviderUnavailable(AceError):
    """The LLM / STT / TTS backend is not reachable or not configured."""

    status_code = 503
    code = "provider_unavailable"


class ProviderError(AceError):
    status_code = 502
    code = "provider_error"


def _body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AceError)
    async def _ace(_: Request, exc: AceError) -> JSONResponse:
        if exc.status_code >= 500:
            log.warning("ace error %s: %s", exc.code, exc.message)
        return JSONResponse(_body(exc.code, exc.message), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        msg = f"{loc}: {first.get('msg', 'invalid request')}" if loc else first.get("msg", "invalid request")
        return JSONResponse(_body("validation_failed", msg), status_code=422)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error: %s", type(exc).__name__)
        return JSONResponse(_body("internal_error", "Internal error. See backend logs."), status_code=500)
