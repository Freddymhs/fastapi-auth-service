from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.exceptions import rate_limited_response
from app.core.rate_limit import is_within_general_limit


class GeneralRateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP limit over the whole API.

    slowapi's own middleware skips every route added with `include_router`, because
    FastAPI 0.137+ no longer lists those routes in `app.routes`.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if not is_within_general_limit(request):
            return rate_limited_response(request)
        return await call_next(request)
