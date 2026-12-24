"""
TacticalGhost — Main FastAPI Application Entrypoint.
"See the game beyond the ball."
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes_sequences import router as sequences_router
from app.api.routes_analytics import router as analytics_router
from app.api.routes_comparison import router as comparison_router
from app.api.routes_patterns import router as patterns_router
from app.api.routes_opponent import router as opponent_router
from app.api.routes_scouting import router as scouting_router
from app.api.routes_coach import router as coach_router
from app.api.routes_reporting import router as reporting_router
from app.api.routes_video import router as video_router
from app.api.routes_video_ingestion import router as video_ingestion_router
from app.api.routes_cross_goal import router as cross_goal_router

def is_yolo_enabled() -> bool:
    """Returns False when TG_DISABLE_YOLO is set to '1' or 'true' (low-RAM cloud hosts)."""
    return os.getenv("TG_DISABLE_YOLO", "0").strip().lower() not in ("1", "true", "yes")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        from app.modules.video_ingestion.video_store import default_video_store
        default_video_store.recover_interrupted_jobs()
    except Exception:
        pass
    yield


app = FastAPI(
    title="TacticalGhost API",
    description="Football tactical intelligence platform analyzing off-ball movement, space creation, pressing, and counterfactual decisions.",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# Env-driven CORS origins (defaults to local Vite / preview ports)
_DEFAULT_ORIGINS = (
    "http://localhost:5173,"
    "http://localhost:3000,"
    "http://localhost:4173,"
    "http://127.0.0.1:5173,"
    "http://127.0.0.1:3000,"
    "http://127.0.0.1:4173"
)
_raw_origins = os.getenv("ALLOWED_ORIGINS", _DEFAULT_ORIGINS)
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials="*" not in ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API Routers
app.include_router(sequences_router, prefix="/api")
app.include_router(analytics_router, prefix="/api")
app.include_router(comparison_router, prefix="/api")
app.include_router(patterns_router, prefix="/api")
app.include_router(opponent_router)
app.include_router(scouting_router, prefix="/api")
app.include_router(coach_router, prefix="/api")
app.include_router(reporting_router, prefix="/api")
app.include_router(video_router, prefix="/api")
app.include_router(video_ingestion_router, prefix="/api")
app.include_router(cross_goal_router, prefix="/api")


@app.get("/api/health")
def health_check():
    xg_ready = False
    try:
        from app.modules.xg_model import get_default_xg_model
        xg_ready = get_default_xg_model()._calibrated_clf is not None
    except Exception:
        xg_ready = False

    db_ready = False
    try:
        from app.modules.analytics_db import default_analytics_db
        _ = default_analytics_db.count_analyses()
        db_ready = True
    except Exception:
        db_ready = False

    data_dir = Path(__file__).resolve().parent.parent / "data" / "metrica_sample"
    metrica_ready = (
        (data_dir / "Sample_Game_1_RawEventsData.csv").exists()
        and (data_dir / "Sample_Game_2_RawEventsData.csv").exists()
    )

    return {
        "status": "ok",
        "app": "TacticalGhost",
        "version": "2.0.0",
        "xg_model_ready": xg_ready,
        "analytics_db_ready": db_ready,
        "metrica_data_available": metrica_ready,
        "yolo_enabled": is_yolo_enabled(),
        "modules": [
            "Space Creation Intelligence",
            "Defensive Vulnerability Detection",
            "Pressing Intelligence",
            "Player Interaction Analysis",
            "Tactical Decision Intelligence",
            "Commercial Tactical Pattern Intelligence",
            "Multi-Match Opponent Intelligence",
            "Player Scouting & Recruitment Intelligence",
            "Coach Decision Support System",
            "Automated Professional Tactical Reporting System",
            "Video-to-Tracking Intelligence Engine"
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
