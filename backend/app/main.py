"""
TacticalGhost — Main FastAPI Application Entrypoint.
"See the game beyond the ball."
"""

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

app = FastAPI(
    title="TacticalGhost API",
    description="Football tactical intelligence platform analyzing off-ball movement, space creation, pressing, and counterfactual decisions.",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json"
)

# Enable CORS for frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In local dev
    allow_credentials=True,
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
    return {
        "status": "healthy",
        "app": "TacticalGhost",
        "version": "1.0.0",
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
