from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    admin_auth,
    health,
    users,
    journeys,
    guidance,
    groups,
    dashboard,
    admin_users,
    admin_groups,
    guidance_payment,
    admin_guidance_access,
    guidance_access,
)
api_router = APIRouter()

# Existing routes
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(journeys.router)
api_router.include_router(guidance.router)
api_router.include_router(admin_auth.router)
api_router.include_router(admin_users.router)
api_router.include_router(admin_groups.router)
#api_router.include_router(guidance_payment.router)
api_router.include_router(admin_guidance_access.router)
api_router.include_router(guidance_access.router)
api_router.include_router(
    groups.router,
    prefix="/groups",
    tags=["Groups"],
)

# Dashboard
api_router.include_router(dashboard.router)