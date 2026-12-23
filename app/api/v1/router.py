from fastapi import APIRouter, Depends

from app.api.v1.auth import auth_router
from app.core.guards import get_current_user

# Every route needs a valid token unless its endpoint is marked with @public.
v1_router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])
v1_router.include_router(auth_router)
