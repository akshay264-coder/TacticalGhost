"""
FastAPI Routes for Phase 2A: Video Upload, Team Selection, Calibration & Analysis.
Mounted at `/api/video-uploads`.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.routes_sequences import evict_sequence_cache
from app.modules.video_ingestion.team_classifier import resolve_team_lab_centers
from app.modules.video_ingestion.tracker_pipeline import (
    VideoTrackerPipeline,
    extract_video_metadata_and_preview,
    refresh_preview_window,
    resolve_clip_window,
    scan_team_defending_moments,
)
from app.modules.video_ingestion.video_store import default_video_store

router = APIRouter(prefix="/video-uploads", tags=["Video Upload & Tracking"])

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm"}
pipeline = VideoTrackerPipeline(store=default_video_store)


class CalibrationPointsPayload(BaseModel):
    image_points: List[List[float]] = Field(..., min_length=4)
    pitch_points: Optional[List[List[float]]] = None


class PreviewWindowRequest(BaseModel):
    start_time_s: float = Field(0.0, ge=0.0)
    end_time_s: float = Field(..., gt=0.0)
    preview_time_s: Optional[float] = Field(None, ge=0.0)
    use_yolo: bool = True


class ScanMomentsRequest(BaseModel):
    home_cluster_id: int = Field(0, ge=0, le=1)
    use_yolo: bool = True


class AnalyzeVideoRequest(BaseModel):
    home_cluster_id: int = Field(0, ge=0, le=1)
    defending_team: str = Field("Home", pattern="^(Home|Away)$")
    home_defending_side: Optional[str] = Field(None, pattern="^(left|right)$")
    goal_timestamp_s: Optional[float] = Field(None, ge=0.0)
    start_time_s: Optional[float] = Field(None, ge=0.0)
    end_time_s: Optional[float] = Field(None, gt=0.0)
    calibration_points: Optional[CalibrationPointsPayload] = None
    sample_fps: float = Field(10.0, gt=0.5, le=60.0)
    use_yolo: bool = True
    title: Optional[str] = None


@router.post("/upload")
def upload_video_clip(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    use_yolo: bool = Form(True),
):
    """
    Uploads a football video clip (.mp4 / .mov), saves preview.jpg,
    extracts metadata, and auto-detects 2 jersey colour clusters (K-Means in Lab space).
    """
    filename = file.filename or "upload.mp4"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video format '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    job = default_video_store.create_job(original_filename=filename, title=title)
    job_id = job["job_id"]
    source_path = default_video_store.source_path(job_id)
    preview_path = default_video_store.preview_path(job_id)

    try:
        with open(source_path, "wb") as out_fh:
            shutil.copyfileobj(file.file, out_fh)

        video_meta, clusters, detector_backend = extract_video_metadata_and_preview(
            source_path=str(source_path),
            preview_path=str(preview_path),
            use_yolo=use_yolo,
        )
        updated = default_video_store.update_status(
            job_id,
            status="uploaded",
            progress_pct=0.0,
            video_meta=video_meta,
            clusters=clusters,
            detector_backend=detector_backend,
        )
        return updated
    except Exception as exc:
        default_video_store.update_status(
            job_id,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        raise HTTPException(status_code=400, detail=f"Failed to process uploaded video: {exc}") from exc


@router.get("/jobs", response_model=List[Dict[str, Any]])
def list_video_upload_jobs():
    """Lists all uploaded video jobs and their current status."""
    return default_video_store.list_jobs()


@router.get("/jobs/{job_id}")
def get_video_upload_job(job_id: str):
    """Returns status.json for a specific upload job."""
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    return status


@router.get("/jobs/{job_id}/preview")
def get_video_preview_image(job_id: str):
    """Serves the extracted representative preview.jpg frame for team selection & calibration."""
    path = default_video_store.preview_path(job_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Preview image not found for job {job_id}")
    return FileResponse(str(path), media_type="image/jpeg")


@router.get("/jobs/{job_id}/source")
def get_video_source_file(job_id: str):
    """Serves source.mp4 for synchronized video playback & overlay."""
    path = default_video_store.source_path(job_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Source video not found for job {job_id}")
    return FileResponse(str(path), media_type="video/mp4")


@router.post("/jobs/{job_id}/preview-window")
def refresh_video_preview_window(job_id: str, req: PreviewWindowRequest):
    """
    Seeks to `preview_time_s` (or midpoint of [start_time_s, end_time_s]),
    overwrites preview.jpg, re-runs detection + jersey colour clustering,
    and saves `clusters`, `detector_backend`, and `clip_window` to status.json.
    """
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    source_path = default_video_store.source_path(job_id)
    if not source_path.exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    try:
        video_meta, clusters, detector_backend, clip_window = refresh_preview_window(
            source_path=str(source_path),
            preview_path=str(default_video_store.preview_path(job_id)),
            start_time_s=req.start_time_s,
            end_time_s=req.end_time_s,
            preview_time_s=req.preview_time_s,
            use_yolo=req.use_yolo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated = default_video_store.update_status(
        job_id,
        video_meta=video_meta,
        clusters=clusters,
        detector_backend=detector_backend,
        clip_window=clip_window,
    )
    return updated


@router.post("/jobs/{job_id}/scan-moments")
def scan_video_defending_moments(job_id: str, req: ScanMomentsRequest):
    """
    Samples the full video at 0.5 fps, splits continuous plays via HSV scene-cut
    detection, and returns up to 6 ranked candidate defending/conceded moments
    specifically for the selected Home Team jersey Lab colour.
    """
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    source_path = default_video_store.source_path(job_id)
    if not source_path.exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    clusters = status.get("clusters") or []
    home_lab, away_lab = resolve_team_lab_centers(clusters, req.home_cluster_id)
    if home_lab is None or away_lab is None:
        raise HTTPException(
            status_code=400,
            detail="Two jersey colour clusters are required before scanning moments. Run Detect Teams first.",
        )

    moments = scan_team_defending_moments(
        source_path=str(source_path),
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_cluster_id=req.home_cluster_id,
        sample_fps=0.5,
        max_moments=6,
        use_yolo=req.use_yolo,
    )
    return {
        "job_id": job_id,
        "home_cluster_id": req.home_cluster_id,
        "home_lab_center": home_lab,
        "away_lab_center": away_lab,
        "moments": moments,
    }


@router.post("/jobs/{job_id}/analyze")
def analyze_video_upload_job(
    job_id: str,
    req: AnalyzeVideoRequest,
    background_tasks: BackgroundTasks,
):
    """
    Queues tracking, Lab-locked team assignment, homography projection, and
    GoalConcededMistakeAnalyzer execution for an uploaded clip.
    Clears stale tracking/mistakes artifacts synchronously and returns a fresh `analysis_run_id`.
    """
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")

    if not default_video_store.source_path(job_id).exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    # Validate clip window upfront (max 45s)
    duration_s = float((status.get("video_meta") or {}).get("duration_s") or 0.0)
    try:
        win_start, win_end = resolve_clip_window(duration_s, req.start_time_s, req.end_time_s)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Lock exact jersey Lab centres selected from preview clusters
    clusters = status.get("clusters") or []
    home_lab, away_lab = resolve_team_lab_centers(clusters, req.home_cluster_id)

    # Fresh run ID & immediate stale-artifact/cache eviction BEFORE scheduling background work
    analysis_run_id = uuid.uuid4().hex
    default_video_store.clear_analysis_artifacts(job_id)
    evict_sequence_cache(f"vid_{job_id}")

    updates: Dict[str, Any] = {
        "status": "queued",
        "progress_pct": 0.0,
        "error": None,
        "analysis_run_id": analysis_run_id,
        "home_cluster_id": req.home_cluster_id,
        "home_lab_center": home_lab,
        "away_lab_center": away_lab,
        "defending_team": req.defending_team,
        "home_defending_side": req.home_defending_side,
        "goal_timestamp_s": req.goal_timestamp_s,
        "clip_window": {"start_time_s": win_start, "end_time_s": win_end},
    }
    if req.title:
        updates["title"] = req.title
    updated = default_video_store.update_status(job_id, **updates)

    cal_dict = req.calibration_points.model_dump() if req.calibration_points else None
    background_tasks.add_task(
        pipeline.run_job,
        job_id=job_id,
        home_cluster_id=req.home_cluster_id,
        defending_team=req.defending_team,
        home_defending_side=req.home_defending_side,
        goal_timestamp_s=req.goal_timestamp_s,
        start_time_s=win_start,
        end_time_s=win_end,
        calibration_points=cal_dict,
        sample_fps=req.sample_fps,
        use_yolo=req.use_yolo,
        analysis_run_id=analysis_run_id,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    return updated


@router.delete("/jobs/{job_id}")
def delete_video_upload_job(job_id: str):
    """Deletes an uploaded video job and all of its stored artifacts."""
    deleted = default_video_store.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    return {"deleted": True, "job_id": job_id}
