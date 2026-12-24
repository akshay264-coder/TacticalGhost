"""
FastAPI Routes for Phase 2A: Video Upload, Team Selection, Calibration & Analysis.
Mounted at `/api/video-uploads`.
"""

from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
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
    validate_yolo_model,
)
from app.modules.video_ingestion.video_store import default_video_store

router = APIRouter(prefix="/video-uploads", tags=["Video Upload & Tracking"])

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm"}
MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB streaming cap
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
pipeline = VideoTrackerPipeline(store=default_video_store)


def _validate_job_id_param(job_id: str) -> str:
    if not _SAFE_ID_RE.match(job_id or ""):
        raise HTTPException(status_code=400, detail="Invalid job_id format.")
    return job_id


def _is_yolo_enabled() -> bool:
    return os.getenv("TG_DISABLE_YOLO", "0").strip().lower() not in ("1", "true", "yes")


def _effective_use_yolo(requested: bool) -> bool:
    return bool(requested) and _is_yolo_enabled()


class CalibrationPointsPayload(BaseModel):
    image_points: List[List[float]] = Field(..., min_length=4)
    pitch_points: Optional[List[List[float]]] = None


class PreviewWindowRequest(BaseModel):
    start_time_s: float = Field(0.0, ge=0.0)
    end_time_s: float = Field(..., gt=0.0)
    preview_time_s: Optional[float] = Field(None, ge=0.0)
    use_yolo: bool = True
    yolo_model: str = "yolov8n.pt"


class ScanMomentsRequest(BaseModel):
    home_cluster_id: int = Field(0, ge=0, le=1)
    use_yolo: bool = True
    yolo_model: str = "yolov8n.pt"


class AnalyzeVideoRequest(BaseModel):
    home_cluster_id: int = Field(0, ge=0, le=1)
    defending_team: str = Field("Home", pattern="^(Home|Away)$")
    home_defending_side: Optional[str] = Field(None, pattern="^(left|right)$")
    goal_timestamp_s: Optional[float] = Field(None, ge=0.0)
    start_time_s: Optional[float] = Field(None, ge=0.0)
    end_time_s: Optional[float] = Field(None, gt=0.0)
    calibration_points: Optional[CalibrationPointsPayload] = None
    clear_manual_calibration: bool = False
    sample_fps: float = Field(10.0, gt=0.5, le=60.0)
    use_yolo: bool = True
    yolo_model: str = "yolov8n.pt"
    title: Optional[str] = None


class MultiGoalItemPayload(BaseModel):
    label: Optional[str] = None
    clip_start_s: float = Field(..., ge=0.0)
    clip_end_s: float = Field(..., gt=0.0)
    goal_timestamp_s: float = Field(..., ge=0.0)
    home_defending_side: Optional[str] = Field(None, pattern="^(left|right)$")


class AnalyzeMultiGoalsRequest(BaseModel):
    home_cluster_id: int = Field(0, ge=0, le=1)
    use_yolo: bool = True
    yolo_model: str = "yolov8n.pt"
    manual_corners: Optional[CalibrationPointsPayload] = None
    goals: List[MultiGoalItemPayload] = Field(..., min_length=1, max_length=5)


@router.post("/upload")
def upload_video_clip(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    use_yolo: bool = Form(True),
    yolo_model: str = Form("yolov8n.pt"),
):
    """
    Uploads a football video clip (.mp4 / .mov), saves preview.jpg,
    extracts metadata, and auto-detects 2 jersey colour clusters (K-Means in Lab space).
    """
    try:
        raw_yolo = yolo_model if isinstance(yolo_model, str) else getattr(yolo_model, "default", "yolov8n.pt")
        safe_yolo_model = validate_yolo_model(raw_yolo)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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
        # Stream upload in 1 MB chunks and enforce 200 MB cap
        bytes_written = 0
        with open(source_path, "wb") as out_fh:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > MAX_UPLOAD_BYTES:
                    raise OverflowError(
                        f"Uploaded video exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
                    )
                out_fh.write(chunk)

        # Verify OpenCV opens the file and decodes at least 1 valid frame before accepting
        cap = cv2.VideoCapture(str(source_path))
        try:
            if not cap.isOpened():
                raise ValueError("Uploaded file is not a readable video stream.")
            ok, first_frame = cap.read()
            if not ok or first_frame is None or first_frame.size == 0:
                raise ValueError("Uploaded video contains no decodable frames.")
        finally:
            cap.release()

        eff_yolo = _effective_use_yolo(use_yolo)
        video_meta, clusters, detector_backend = extract_video_metadata_and_preview(
            source_path=str(source_path),
            preview_path=str(preview_path),
            use_yolo=eff_yolo,
            yolo_model=safe_yolo_model,
        )
        duration_s = float(video_meta.get("duration_s") or 0.0)
        first_pitch = video_meta.get("first_pitch_timestamp_s")
        default_start = float(first_pitch) if first_pitch is not None else 0.0
        default_end = min(duration_s, default_start + 25.0) if duration_s > 0 else max(default_start + 1.0, 25.0)
        if duration_s > 0 and default_end <= default_start:
            default_start = 0.0
            default_end = min(duration_s, 25.0)
        updated = default_video_store.update_status(
            job_id,
            status="uploaded",
            progress_pct=0.0,
            video_meta=video_meta,
            clusters=clusters,
            yolo_model=safe_yolo_model,
            detector_backend=detector_backend,
            clip_window={"start_time_s": round(default_start, 2), "end_time_s": round(default_end, 2)},
        )
        return updated
    except OverflowError as exc:
        default_video_store.delete_job(job_id)
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except Exception as exc:
        default_video_store.delete_job(job_id)
        raise HTTPException(status_code=400, detail=f"Failed to process uploaded video: {exc}") from exc


@router.get("/jobs", response_model=List[Dict[str, Any]])
def list_video_upload_jobs():
    """Lists all uploaded video jobs and their current status."""
    return default_video_store.list_jobs()


@router.get("/jobs/{job_id}")
def get_video_upload_job(job_id: str):
    """Returns status.json for a specific upload job."""
    _validate_job_id_param(job_id)
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    return status


@router.get("/jobs/{job_id}/preview")
def get_video_preview_image(job_id: str):
    """Serves the extracted representative preview.jpg frame for team selection & calibration."""
    _validate_job_id_param(job_id)
    path = default_video_store.preview_path(job_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Preview image not found for job {job_id}")
    return FileResponse(str(path), media_type="image/jpeg")


@router.get("/jobs/{job_id}/source")
def get_video_source_file(job_id: str):
    """Serves source.mp4 for synchronized video playback & overlay."""
    _validate_job_id_param(job_id)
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
    _validate_job_id_param(job_id)
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    source_path = default_video_store.source_path(job_id)
    if not source_path.exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    try:
        safe_yolo_model = validate_yolo_model(req.yolo_model)
        eff_yolo = _effective_use_yolo(req.use_yolo)
        video_meta, clusters, detector_backend, clip_window = refresh_preview_window(
            source_path=str(source_path),
            preview_path=str(default_video_store.preview_path(job_id)),
            start_time_s=req.start_time_s,
            end_time_s=req.end_time_s,
            preview_time_s=req.preview_time_s,
            use_yolo=eff_yolo,
            yolo_model=safe_yolo_model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated = default_video_store.update_status(
        job_id,
        video_meta=video_meta,
        clusters=clusters,
        yolo_model=safe_yolo_model,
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
    _validate_job_id_param(job_id)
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

    try:
        safe_yolo_model = validate_yolo_model(req.yolo_model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    moments, scan_meta = scan_team_defending_moments(
        source_path=str(source_path),
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_cluster_id=req.home_cluster_id,
        sample_fps=0.5,
        max_moments=6,
        use_yolo=_effective_use_yolo(req.use_yolo),
        yolo_model=safe_yolo_model,
        return_meta=True,
    )
    return {
        "job_id": job_id,
        "home_cluster_id": req.home_cluster_id,
        "home_lab_center": home_lab,
        "away_lab_center": away_lab,
        "moments": moments,
        "replay_filter_fallback": bool(scan_meta.get("replay_filter_fallback", False)),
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
    _validate_job_id_param(job_id)
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")

    if not default_video_store.source_path(job_id).exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    # Validate clip window & yolo_model allowlist upfront
    duration_s = float((status.get("video_meta") or {}).get("duration_s") or 0.0)
    try:
        safe_yolo_model = validate_yolo_model(req.yolo_model)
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

    # Phase 12: Persist manual 4-point homography corners across reconfigure unless explicitly cleared
    if req.clear_manual_calibration:
        cal_dict = None
    elif req.calibration_points is not None:
        cal_dict = req.calibration_points.model_dump()
    else:
        cal_dict = status.get("manual_corners") or None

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
        "yolo_model": safe_yolo_model,
        "clip_window": {"start_time_s": win_start, "end_time_s": win_end},
        "manual_corners": cal_dict,
    }
    if req.title:
        updates["title"] = req.title
    updated = default_video_store.update_status(job_id, **updates)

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
        use_yolo=_effective_use_yolo(req.use_yolo),
        yolo_model=safe_yolo_model,
        analysis_run_id=analysis_run_id,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    return updated


def _run_multi_goal_batch(
    parent_job_id: str,
    goal_entries: List[Dict[str, Any]],
    home_cluster_id: int,
    home_lab: Optional[List[float]],
    away_lab: Optional[List[float]],
    cal_dict: Optional[Dict[str, Any]],
    use_yolo: bool,
    yolo_model: str,
    analysis_run_id: str,
) -> None:
    total = len(goal_entries)
    parent_src = default_video_store.source_path(parent_job_id)
    parent_preview = default_video_store.preview_path(parent_job_id)
    parent_status = default_video_store.get_status(parent_job_id) or {}
    parent_clusters = parent_status.get("clusters") or []
    parent_title = parent_status.get("title") or parent_job_id

    for idx, entry in enumerate(goal_entries):
        goal_num = idx + 1
        child_id = entry["child_job_id"]
        entry["status"] = "processing"
        default_video_store.update_status(
            parent_job_id,
            status="processing",
            progress_pct=round(100.0 * idx / max(total, 1), 1),
            progress_message=f"Analyzing Goal {goal_num} of {total}...",
            multi_goal_jobs=list(goal_entries),
        )

        # Ensure child job directory shares the parent video (hardlink or copy fallback)
        child_src = default_video_store.source_path(child_id)
        if not child_src.exists():
            child_src.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(str(parent_src), str(child_src))
            except OSError:
                shutil.copy2(str(parent_src), str(child_src))
        child_preview = default_video_store.preview_path(child_id)
        if parent_preview.exists() and not child_preview.exists():
            try:
                shutil.copy2(str(parent_preview), str(child_preview))
            except OSError:
                pass

        default_video_store.update_status(
            child_id,
            clusters=parent_clusters,
            home_cluster_id=home_cluster_id,
            home_lab_center=home_lab,
            away_lab_center=away_lab,
            defending_team="Home",
            home_defending_side=entry.get("home_defending_side"),
            goal_timestamp_s=entry["goal_timestamp_s"],
            clip_window={"start_time_s": entry["clip_start_s"], "end_time_s": entry["clip_end_s"]},
            manual_corners=cal_dict,
            is_multi_goal_child=True,
            parent_job_id=parent_job_id,
            title=f"{parent_title} — {entry['label']}",
        )

        child_final = pipeline.run_job(
            job_id=child_id,
            home_cluster_id=home_cluster_id,
            defending_team="Home",
            home_defending_side=entry.get("home_defending_side"),
            goal_timestamp_s=entry["goal_timestamp_s"],
            start_time_s=entry["clip_start_s"],
            end_time_s=entry["clip_end_s"],
            calibration_points=cal_dict,
            sample_fps=10.0,
            use_yolo=use_yolo,
            yolo_model=yolo_model,
            analysis_run_id=f"{analysis_run_id}_g{goal_num}",
            home_lab_center=home_lab,
            away_lab_center=away_lab,
        )

        entry["status"] = child_final.get("status", "failed")
        mistakes_data = default_video_store.get_mistakes(child_id) or {}
        plb = (mistakes_data.get("simple_summary") or {}).get("plain_language_breakdown") or {}
        pm = plb.get("primary_mistake") or {}
        entry["one_line_story"] = plb.get("one_line_story")
        entry["who_plain"] = pm.get("who_plain")
        entry["mistake_title_plain"] = pm.get("mistake_title_plain")
        entry["what_went_wrong"] = pm.get("what_went_wrong")
        entry["why_opponent_scored"] = pm.get("why_opponent_scored")
        entry["simple_fix"] = pm.get("simple_fix")
        entry["error"] = child_final.get("error")

    any_ready = any(e["status"] == "ready" for e in goal_entries)
    default_video_store.update_status(
        parent_job_id,
        status="ready" if any_ready else "failed",
        progress_pct=100.0,
        progress_message=f"Analyzed {sum(1 for e in goal_entries if e['status'] == 'ready')} of {total} goals",
        multi_goal_jobs=goal_entries,
        error=None if any_ready else "All goal windows failed to analyze.",
    )


@router.post("/jobs/{job_id}/analyze-multi-goals")
def analyze_multi_goals_job(
    job_id: str,
    req: AnalyzeMultiGoalsRequest,
    background_tasks: BackgroundTasks,
):
    """
    Phase 15: Analyzes 1–5 conceded-goal windows inside ONE uploaded video file.
    Stores each goal as a linked child job (`{job_id}_g{i}`, `vid_{job_id}_g{i}`)
    and persists all of them into SQLite for Cross-Goal analytics.
    """
    _validate_job_id_param(job_id)
    status = default_video_store.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    source_path = default_video_store.source_path(job_id)
    if not source_path.exists():
        raise HTTPException(status_code=400, detail=f"Source video missing for job {job_id}")

    duration_s = float((status.get("video_meta") or {}).get("duration_s") or 0.0)
    try:
        safe_yolo_model = validate_yolo_model(req.yolo_model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Validate each goal window against duration_s
    validated_goals: List[Dict[str, Any]] = []
    for idx, g in enumerate(req.goals):
        if g.clip_end_s <= g.clip_start_s:
            raise HTTPException(status_code=400, detail=f"Goal {idx + 1}: clip_end_s must be > clip_start_s.")
        if duration_s > 0 and g.clip_end_s > duration_s + 0.5:
            raise HTTPException(
                status_code=400,
                detail=f"Goal {idx + 1}: clip_end_s ({g.clip_end_s:.1f}s) exceeds video duration ({duration_s:.1f}s).",
            )
        if g.goal_timestamp_s < g.clip_start_s - 0.5 or g.goal_timestamp_s > g.clip_end_s + 0.5:
            raise HTTPException(
                status_code=400,
                detail=f"Goal {idx + 1}: goal_timestamp_s ({g.goal_timestamp_s:.1f}s) must lie within the clip window.",
            )
        try:
            win_s, win_e = resolve_clip_window(duration_s, g.clip_start_s, min(g.clip_end_s, duration_s if duration_s > 0 else g.clip_end_s))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Goal {idx + 1}: {exc}") from exc
        validated_goals.append(
            {
                "goal_number": idx + 1,
                "label": (g.label or f"Goal {idx + 1}").strip(),
                "child_job_id": f"{job_id}_g{idx + 1}",
                "sequence_id": f"vid_{job_id}_g{idx + 1}",
                "clip_start_s": win_s,
                "clip_end_s": win_e,
                "goal_timestamp_s": round(max(win_s, min(win_e, g.goal_timestamp_s)), 2),
                "home_defending_side": g.home_defending_side or status.get("home_defending_side") or "left",
                "status": "queued",
                "one_line_story": None,
                "who_plain": None,
                "mistake_title_plain": None,
                "what_went_wrong": None,
                "why_opponent_scored": None,
                "simple_fix": None,
            }
        )

    # Clean up any prior child jobs from an earlier multi-goal run on this parent
    for old_entry in (status.get("multi_goal_jobs") or []):
        old_cid = old_entry.get("child_job_id")
        if old_cid:
            default_video_store.delete_job(old_cid)
            evict_sequence_cache(f"vid_{old_cid}")
            try:
                from app.modules.analytics_db import default_analytics_db
                default_analytics_db.delete_by_sequence(f"vid_{old_cid}")
            except Exception:
                pass

    # Create fresh child job records synchronously before queueing
    for entry in validated_goals:
        default_video_store.create_job(
            original_filename=status.get("original_filename") or "source.mp4",
            title=f"{status.get('title') or job_id} — {entry['label']}",
            job_id=entry["child_job_id"],
        )

    clusters = status.get("clusters") or []
    home_lab, away_lab = resolve_team_lab_centers(clusters, req.home_cluster_id)
    cal_dict = (
        req.manual_corners.model_dump()
        if req.manual_corners is not None
        else (status.get("manual_corners") or None)
    )
    analysis_run_id = uuid.uuid4().hex
    eff_yolo = _effective_use_yolo(req.use_yolo)

    updated = default_video_store.update_status(
        job_id,
        status="processing",
        progress_pct=0.0,
        progress_message=f"Analyzing Goal 1 of {len(validated_goals)}...",
        error=None,
        analysis_run_id=analysis_run_id,
        home_cluster_id=req.home_cluster_id,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        yolo_model=safe_yolo_model,
        manual_corners=cal_dict,
        multi_goal_jobs=validated_goals,
    )

    background_tasks.add_task(
        _run_multi_goal_batch,
        parent_job_id=job_id,
        goal_entries=validated_goals,
        home_cluster_id=req.home_cluster_id,
        home_lab=home_lab,
        away_lab=away_lab,
        cal_dict=cal_dict,
        use_yolo=eff_yolo,
        yolo_model=safe_yolo_model,
        analysis_run_id=analysis_run_id,
    )
    return updated


@router.delete("/jobs/{job_id}")
def delete_video_upload_job(job_id: str):
    """Deletes an uploaded video job, any multi-goal child jobs, caches, and matching SQLite rows."""
    _validate_job_id_param(job_id)
    existing = default_video_store.get_status(job_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")

    # Cascade-delete linked multi-goal child jobs first
    child_ids = [
        str(entry["child_job_id"])
        for entry in (existing.get("multi_goal_jobs") or [])
        if entry.get("child_job_id")
    ]
    for cid in child_ids:
        default_video_store.delete_job(cid)
        evict_sequence_cache(f"vid_{cid}")
        try:
            from app.modules.analytics_db import default_analytics_db
            default_analytics_db.delete_by_sequence(f"vid_{cid}")
        except Exception:
            pass

    deleted = default_video_store.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Video job {job_id} not found")
    seq_id = f"vid_{job_id}"
    evict_sequence_cache(seq_id)
    try:
        from app.modules.analytics_db import default_analytics_db
        default_analytics_db.delete_by_sequence(seq_id)
    except Exception:
        pass
    resp: Dict[str, Any] = {"deleted": True, "job_id": job_id}
    if child_ids:
        resp["deleted_children"] = child_ids
    return resp


def _generate_demo_broadcast_clip(output_path: Path, fps: float = 15.0, duration_s: float = 10.0) -> None:
    """
    Renders a crisp 10-second 1280x720 synthetic wide-angle broadcast football clip:
    6 Home defenders (sky-blue) vs 4 Away attackers (white) executing a double-commit
    seam break and shot into the left goal at t=8.2s.
    """
    import cv2
    import numpy as np

    w, h = 1280, 720
    n_frames = int(round(fps * duration_s))
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"Failed to open VideoWriter for demo clip: {output_path}")

    # Pre-render pitch background with alternating mowing stripes & crisp box markings
    bg = np.full((h, w, 3), (42, 128, 48), dtype=np.uint8)
    stripe_w = 80
    for sx in range(0, w, stripe_w * 2):
        bg[:, sx : sx + stripe_w] = (48, 138, 54)
    # Dark stadium stand band at top (outside pitch)
    bg[0:76, :] = (28, 30, 34)
    # White touchlines, left penalty box, 6-yard box, goalposts & halfway line
    cv2.rectangle(bg, (70, 92), (1210, 668), (235, 235, 235), 3)
    cv2.line(bg, (1080, 92), (1080, 668), (235, 235, 235), 2)
    cv2.rectangle(bg, (70, 178), (370, 582), (235, 235, 235), 3)
    cv2.rectangle(bg, (70, 290), (175, 470), (235, 235, 235), 3)
    cv2.circle(bg, (275, 380), 5, (235, 235, 235), -1)
    cv2.ellipse(bg, (275, 380), (110, 110), 0, -48, 48, (235, 235, 235), 2)
    # Left goal frame
    cv2.rectangle(bg, (42, 326), (70, 434), (240, 240, 240), 4)

    home_bgr = (235, 165, 35)   # Sky-blue Home kit
    away_bgr = (242, 242, 246)  # Crisp white Away kit
    ball_bgr = (30, 155, 255)   # High-visibility orange-gold match ball

    def _lerp(a: float, b: float, u: float) -> float:
        return a + (b - a) * max(0.0, min(1.0, u))

    def _draw_player(canvas: np.ndarray, cx: float, cy: float, color: tuple, outline: tuple) -> None:
        ix, iy = int(round(cx)), int(round(cy))
        cv2.ellipse(canvas, (ix, iy + 26), (14, 5), 0, 0, 360, (25, 70, 30), -1)
        cv2.rectangle(canvas, (ix - 12, iy - 28), (ix + 12, iy + 24), color, -1)
        cv2.rectangle(canvas, (ix - 12, iy - 28), (ix + 12, iy + 24), outline, 2)
        cv2.circle(canvas, (ix, iy - 34), 7, (215, 185, 160), -1)

    for i in range(n_frames):
        t = i / fps
        u = t / duration_s
        frame = bg.copy()

        # Phase of the breakdown: 0..0.45 build-up, 0.45..0.75 double-commit seam open, 0.75..1.0 shot
        commit_u = max(0.0, min(1.0, (u - 0.30) / 0.35))
        shot_u = max(0.0, min(1.0, (u - 0.78) / 0.14))

        # 6 Home sky-blue defenders
        home_positions = [
            (92, _lerp(378, 366, u)),                                      # GK
            (_lerp(295, 245, u), _lerp(185, 200, u)),                      # RB
            (_lerp(310, 265, u), _lerp(315, 250, commit_u)),               # RCB (chases ball wide!)
            (_lerp(315, 275, u), _lerp(420, 292, commit_u)),               # LCB (double-commits toward ball!)
            (_lerp(305, 265, u), _lerp(540, 520, u)),                      # LB
            (_lerp(500, 425, u), _lerp(370, 325, u)),                      # Holding Mid
        ]
        # 4 Away white attackers
        carrier_x = _lerp(660, 355, min(1.0, u / 0.70))
        carrier_y = _lerp(245, 255, min(1.0, u / 0.70))
        striker_x = _lerp(560, 255, min(1.0, u / 0.80))
        striker_y = _lerp(445, 385, min(1.0, u / 0.80))
        away_positions = [
            (carrier_x, carrier_y),                                        # Ball carrier / Assister
            (striker_x, striker_y),                                        # Scorer darting into opened seam
            (_lerp(680, 440, u), _lerp(530, 495, u)),                      # Left Winger
            (_lerp(760, 510, u), _lerp(350, 365, u)),                      # Support Mid
        ]

        for hx, hy in home_positions:
            _draw_player(frame, hx, hy, home_bgr, (20, 60, 120))
        for ax, ay in away_positions:
            _draw_player(frame, ax, ay, away_bgr, (60, 60, 70))

        # Match ball: with carrier -> through-ball pass (0.68..0.78) -> shot into left goal (0.78..0.92)
        if u < 0.68:
            bx, by = carrier_x - 16, carrier_y + 18
        elif u < 0.78:
            pu = (u - 0.68) / 0.10
            bx = _lerp(carrier_x - 16, striker_x - 12, pu)
            by = _lerp(carrier_y + 18, striker_y + 14, pu)
        else:
            bx = _lerp(striker_x - 12, 58.0, shot_u)
            by = _lerp(striker_y + 14, 362.0, shot_u)
        cv2.circle(frame, (int(round(bx)), int(round(by))), 7, ball_bgr, -1)
        cv2.circle(frame, (int(round(bx)), int(round(by))), 7, (255, 255, 255), 1)

        writer.write(frame)

    writer.release()


def _demo_clip_detector(frame_bgr):
    """Fast deterministic chromatic detector tailored for the built-in sky-blue vs white demo clip."""
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    # Sky-blue Home kit
    m_blue = cv2.inRange(hsv, np.array([92, 110, 100]), np.array([125, 255, 255]))
    # White Away kit (ignore thin white pitch lines via solid area >= 600 & height >= 36)
    m_white = cv2.inRange(hsv, np.array([0, 0, 220]), np.array([180, 28, 255]))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    m_white = cv2.morphologyEx(m_white, cv2.MORPH_OPEN, kernel)

    players = []
    for mask in (m_blue, m_white):
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            area = cv2.contourArea(c)
            if area < 550 or area > 6000:
                continue
            x, y, bw, bh = cv2.boundingRect(c)
            if bh >= 32 and bw <= 65 and y >= 70:
                players.append([float(x), float(y), float(x + bw), float(y + bh)])

    # Orange-gold match ball
    m_ball = cv2.inRange(hsv, np.array([10, 160, 180]), np.array([28, 255, 255]))
    cnts_b, _ = cv2.findContours(m_ball, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ball_box = None
    best_area = 0.0
    for c in cnts_b:
        area = cv2.contourArea(c)
        if 25 <= area <= 450 and area > best_area:
            x, y, bw, bh = cv2.boundingRect(c)
            best_area = area
            ball_box = [float(x), float(y), float(x + bw), float(y + bh)]

    return players, ball_box


@router.post("/demo-clip")
def create_or_load_demo_clip():
    """
    Generates (or reuses cached) 10-second 1280x720 synthetic wide-angle broadcast
    goal clip (`demo_broadcast_goal`), runs tracking + role labels + calibrated xG
    mistake analysis immediately, and returns the ready job for 1-click exploration.
    """
    demo_job_id = "demo_broadcast_goal"
    existing = default_video_store.get_status(demo_job_id)
    if existing and existing.get("status") == "ready" and default_video_store.source_path(demo_job_id).exists():
        return existing

    if not existing:
        default_video_store.create_job(
            original_filename="demo_broadcast_goal.mp4",
            title="Built-In Demo — Double-Commit Seam Break Goal",
            job_id=demo_job_id,
        )

    source_path = default_video_store.source_path(demo_job_id)
    preview_path = default_video_store.preview_path(demo_job_id)

    _generate_demo_broadcast_clip(source_path, fps=15.0, duration_s=10.0)
    video_meta, clusters, _ = extract_video_metadata_and_preview(
        source_path=str(source_path),
        preview_path=str(preview_path),
        use_yolo=False,
        detector_fn=_demo_clip_detector,
    )

    # Sky-blue Home cluster has higher Blue than Red (rgb[2] > rgb[0])
    home_cid = 0
    if clusters:
        home_cid = min(clusters, key=lambda c: c["rgb"][0] - c["rgb"][2])["cluster_id"]
    home_lab, away_lab = resolve_team_lab_centers(clusters, home_cid)
    run_id = uuid.uuid4().hex

    default_video_store.update_status(
        demo_job_id,
        status="queued",
        progress_pct=0.0,
        error=None,
        analysis_run_id=run_id,
        video_meta=video_meta,
        clusters=clusters,
        home_cluster_id=home_cid,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_defending_side="left",
        goal_timestamp_s=8.2,
        clip_window={"start_time_s": 0.0, "end_time_s": 10.0},
        detector_backend="demo_chromatic",
    )

    final_status = pipeline.run_job(
        job_id=demo_job_id,
        home_cluster_id=home_cid,
        defending_team="Home",
        home_defending_side="left",
        goal_timestamp_s=8.2,
        start_time_s=0.0,
        end_time_s=10.0,
        sample_fps=10.0,
        use_yolo=False,
        detector_fn=_demo_clip_detector,
        analysis_run_id=run_id,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    return final_status
