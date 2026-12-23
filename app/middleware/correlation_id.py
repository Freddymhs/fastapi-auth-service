import re

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.context import REQUEST_ID, generate_request_id

HEADER_NAME = "X-Request-ID"
# Client-supplied ids end up in every log line, so only short plain ones are kept.
VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        received_id = request.headers.get(HEADER_NAME, "")
        is_valid = VALID_REQUEST_ID.fullmatch(received_id) is not None
        request_id = received_id if is_valid else generate_request_id()
        REQUEST_ID.set(request_id)
        response = await call_next(request)
        response.headers[HEADER_NAME] = request_id
        return response
