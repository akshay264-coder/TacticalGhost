"""
FastAPI Routes for Phase 5: Cross-Goal Mistake Intelligence & CSV Export.
Mounted at `/api`.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.modules.analytics_db import default_analytics_db, sync_all_goals

router = APIRouter(prefix="/analytics/cross-goal", tags=["Cross-Goal Analytics"])


@router.get("/summary")
def get_cross_goal_summary(
    source_type: str = Query("all", pattern="^(all|metrica|video)$"),
    defending_team: str = Query("all", pattern="^(all|Home|Away)$"),
) -> Dict[str, Any]:
    """
    Returns cross-goal SQL CTE & window-function summary metrics.
    Auto-syncs once if the SQLite analytics store is empty.
    """
    if default_analytics_db.count_analyses() == 0:
        sync_all_goals(db=default_analytics_db)
    return default_analytics_db.get_cross_goal_summary(
        source_type=source_type,
        defending_team=defending_team,
    )


@router.post("/sync")
def trigger_cross_goal_sync() -> Dict[str, Any]:
    """Re-indexes all curated Metrica goal sequences + ready `vid_*` uploaded clips."""
    synced_count = sync_all_goals(db=default_analytics_db)
    summary = default_analytics_db.get_cross_goal_summary()
    return {
        "synced_count": synced_count,
        "summary": summary,
    }


@router.get("/export.csv")
def export_cross_goal_csv(
    source_type: str = Query("all", pattern="^(all|metrica|video)$"),
    defending_team: str = Query("all", pattern="^(all|Home|Away)$"),
):
    """Streams a formula-safe CSV joining `goal_analyses` and `mistake_records`."""
    if default_analytics_db.count_analyses() == 0:
        sync_all_goals(db=default_analytics_db)
    csv_text = default_analytics_db.generate_csv_export(
        source_type=source_type,
        defending_team=defending_team,
    )
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="tacticalghost_goal_mistakes.csv"'
        },
    )


@router.get("/model-validation")
def get_xg_model_validation() -> Dict[str, Any]:
    """
    Returns honest held-out validation metrics (ROC-AUC, Brier score, Log Loss),
    5-bin calibration curve data, and standardized feature weights for the
    calibrated scikit-learn shot-threat (xG) model.
    """
    from app.modules.xg_model import get_default_xg_model

    return get_default_xg_model().get_validation_report()
