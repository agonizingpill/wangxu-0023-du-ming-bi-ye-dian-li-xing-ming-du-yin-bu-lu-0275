"""Route intake, recording evidence and the emcee manifest."""
from fastapi import APIRouter

from domain import clip_routes, cue_routes, exemplar_routes, roster_routes

router = APIRouter()
for module in (roster_routes, exemplar_routes, clip_routes, cue_routes):
    router.include_router(module.router)
