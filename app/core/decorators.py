from collections.abc import Callable

PUBLIC_ROUTE_KEY = "is_public_route"


def public[F: Callable[..., object]](func: F) -> F:
    """Mark a route as public (no authentication required)."""
    setattr(func, PUBLIC_ROUTE_KEY, True)
    return func
