from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException

from app.config import settings
from app.core.context import REQUEST_ID


def _build_error_response(
    status_code: int,
    error_code: str,
    message: str,
    path: str,
    details: Any = None,
) -> JSONResponse:
    from datetime import UTC, datetime

    body: dict[str, Any] = {
        "statusCode": status_code,
        "error": error_code,
        "message": message,
        "meta": {
            "timestamp": datetime.now(UTC).isoformat(),
            "path": path,
            "requestId": REQUEST_ID.get(""),
        },
    }
    if details:
        body["details"] = details
    return JSONResponse(status_code=status_code, content=body)


class DomainError(Exception):
    def __init__(
        self,
        code: str = "DOMAIN_ERROR",
        message: str = "An error occurred",
        http_status: int = 500,
    ) -> None:
        self.code = code
        self.message = message
        self.http_status = http_status
        super().__init__(self.message)


class NotFoundError(DomainError):
    def __init__(self, resource: str = "Resource") -> None:
        super().__init__("NOT_FOUND", f"{resource} not found", 404)


class ScrapingError(DomainError):
    def __init__(self, message: str = "Scraping failed") -> None:
        super().__init__("SCRAPING_ERROR", message, 502)


class ExternalAPIError(DomainError):
    def __init__(self, message: str = "External API error") -> None:
        super().__init__("EXTERNAL_API_ERROR", message, 502)


class DomainValidationError(DomainError):
    def __init__(self, message: str = "Validation error") -> None:
        super().__init__("VALIDATION_ERROR", message, 400)


async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    response = _build_error_response(
        status_code=exc.http_status,
        error_code=exc.code,
        message=exc.message,
        path=request.url.path,
    )
    if exc.http_status == HTTPStatus.UNAUTHORIZED:
        response.headers["WWW-Authenticate"] = "Bearer"
    return response


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Any HTTPException, raised by an endpoint or by the framework (unknown route)."""
    is_standard = exc.status_code in set(HTTPStatus)
    status = HTTPStatus(exc.status_code) if is_standard else None
    detail: Any = exc.detail
    is_text = isinstance(detail, str)
    response = _build_error_response(
        status_code=exc.status_code,
        error_code=status.name if status else "HTTP_ERROR",
        message=detail if is_text else (status.phrase if status else "Error"),
        path=request.url.path,
        details=None if is_text else detail,
    )
    response.headers.update(exc.headers or {})
    return response


def internal_error_response(request: Request) -> JSONResponse:
    return _build_error_response(
        status_code=500,
        error_code="INTERNAL_SERVER_ERROR",
        message="Internal server error",
        path=request.url.path,
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = [
        {
            "field": " -> ".join(str(loc) for loc in err["loc"]),
            "message": err["msg"],
        }
        for err in exc.errors()
    ]
    return _build_error_response(
        status_code=422,
        error_code="VALIDATION_ERROR",
        message="Validation failed",
        path=request.url.path,
        details=details,
    )


def rate_limited_response(request: Request) -> JSONResponse:
    response = _build_error_response(
        status_code=429,
        error_code="RATE_LIMITED",
        message="Too many requests",
        path=request.url.path,
    )
    response.headers["Retry-After"] = str(settings.RATE_LIMIT_SECONDS)
    return response


async def rate_limit_exceeded_handler(
    request: Request, _exc: RateLimitExceeded
) -> JSONResponse:
    return rate_limited_response(request)
