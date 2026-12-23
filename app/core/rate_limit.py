from collections.abc import Callable
from typing import cast

from limits import parse
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.config import settings

_WINDOW = f"{settings.RATE_LIMIT_SECONDS}second"
_GENERAL_LIMIT = parse(f"{settings.RATE_LIMIT_TIMES}/{_WINDOW}")

# "endpoint": by default slowapi counts per URL, so each value of a path parameter
# would get its own counter.
limiter = Limiter(key_func=get_remote_address, key_style="endpoint")


def is_within_general_limit(request: Request) -> bool:
    return limiter.limiter.hit(_GENERAL_LIMIT, get_remote_address(request))


def limit_auth_attempts[F: Callable[..., object]](endpoint: F) -> F:
    """Stricter per-IP limit for endpoints that check or create credentials.

    slowapi needs the endpoint to declare a `request: Request` parameter.
    """
    limited = limiter.limit(f"{settings.AUTH_RATE_LIMIT_TIMES}/{_WINDOW}")(endpoint)
    return cast(F, limited)
