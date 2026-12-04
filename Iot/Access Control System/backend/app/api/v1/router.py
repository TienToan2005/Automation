from fastapi import APIRouter

from . import access, auth, devices, notifications, reports, schedules, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(schedules.router)
api_router.include_router(access.router)
api_router.include_router(devices.router)
api_router.include_router(notifications.router)
api_router.include_router(reports.router)
