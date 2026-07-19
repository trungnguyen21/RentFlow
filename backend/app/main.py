from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_landlord import router as landlord_router
from app.api.routes_ops import router as ops_router
from app.container import build_container
from app.seed import seed_demo_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_path = os.environ.get("RENTFLOW_DB_PATH", "rentflow.db")
    app.state.container = build_container(db_path)
    seed_demo_data(app.state.container)
    yield


app = FastAPI(title="RentFlow", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(landlord_router)
app.include_router(ops_router)


@app.get("/health")
def health():
    return {"status": "ok"}
