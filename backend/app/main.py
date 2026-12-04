from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.api import analysis, clips, editing, presets, profiles_settings, projects, system, videos
from app.core.config import settings
from app.core.logging import logger
from app.core.ws_manager import ws_manager
from app.database.migrations import run_migrations
from app.database.session import SessionLocal, engine
from app.services.preset_loader import seed_initial_data
from app.workers.job_manager import job_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ws_manager.set_loop(asyncio.get_running_loop())
    run_migrations(engine)
    with SessionLocal() as db:
        seed_initial_data(db)
    job_manager.recover_interrupted_jobs()
    logger.info("ViralCut AI Backend started on %s:%s", settings.viralcut_host, settings.viralcut_port)
    try:
        yield
    finally:
        job_manager.shutdown()
        logger.info("ViralCut AI Backend shut down cleanly")


app = FastAPI(
    title="ViralCut AI Studio API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(system.router, prefix=API_PREFIX)
app.include_router(projects.router, prefix=API_PREFIX)
app.include_router(videos.router, prefix=API_PREFIX)
app.include_router(presets.router, prefix=API_PREFIX)
app.include_router(analysis.router, prefix=API_PREFIX)
app.include_router(clips.router, prefix=API_PREFIX)
app.include_router(editing.router, prefix=API_PREFIX)
app.include_router(profiles_settings.router, prefix=API_PREFIX)


@app.websocket("/ws/jobs")
async def websocket_jobs(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
