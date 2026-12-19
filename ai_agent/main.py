"""Standalone FastAPI entrypoint for the CampusEats AI Agent module."""

from fastapi import FastAPI
from .router import router

app = FastAPI(
    title="CampusEats AI — Agent Service",
    description=(
        "Claude-powered conversational agent for food search, canteen discovery, "
        "live availability checks, cart assistance, order tracking, and confirmed ordering."
    ),
    version="1.0.0",
)

app.include_router(router)
