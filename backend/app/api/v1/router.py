from fastapi import APIRouter

from app.api.v1 import admin, announcements, ops, tickets, auth, bookings, images, instances, invites, machines, people

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(people.router)
api_router.include_router(announcements.router)
api_router.include_router(invites.router, prefix="/invites", tags=["invites"])
api_router.include_router(machines.router)
api_router.include_router(bookings.router)
api_router.include_router(instances.router)
api_router.include_router(images.router)
api_router.include_router(admin.router)
api_router.include_router(tickets.router)
api_router.include_router(ops.router)
