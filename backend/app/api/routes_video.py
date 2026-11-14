"""
Video Intelligence FastAPI Endpoints (Phase 21).
Provides endpoints for video upload, asynchronous processing, calibration, tracking retrieval,
and video-linked tactical analytics.
"""

import json
import os
import shutil
from pathlib import Path
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, File, UploadFile, HTTPException, Query, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse

from app.modules.video_intelligence.video_config import VIDEO_CONFIG
from app.modules.video_intelligence.video_schemas import (
    VideoJobStatus,
    VideoProcessingStage,
    VideoProcessRequest,
    CameraType,
    UnifiedTrackingRecord,
    TrackQualitySummary,
    BroadcastShotMetadata,
    VideoLinkedTacticalInsight,
    PitchCalibrationData
)
from app.modules.video_intelligence.ingestion.job_manager import JOB_MANAGER
from app.modules.video_intelligence.ingestion.video_validator import validate_video_file
from app.modules.video_intelligence.ingestion.video_metadata import extract_video_metadata
from app.modules.video_intelligence.pitch_calibration.homography_calibrator import HomographyCalibrator
from app.modules.video_intelligence.video_pipeline import VIDEO_PIPELINE

router = APIRouter(prefix="/video-intelligence", tags=["Video Intelligence"])


@router.post("/upload", response_model=VideoJobStatus)
async def upload_video(file: UploadFile = File(...)):
    """
    Uploads a football match video file (MP4, MOV, WebM).
    Validates file extension, size boundaries, and container decodability.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename missing in upload.")

    suffix = Path(file.filename).suffix.lower()
    if suffix not in VIDEO_CONFIG.supported_extensions:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{suffix}'. Supported formats: {', '.join(VIDEO_CONFIG.supported_extensions)}"
        )

    # Initialize job ticket
    job = JOB_MANAGER.create_job(filename=file.filename)

    # Safe destination path
    safe_filename = f"{job.job_id}_{Path(file.filename).name}"
    video_dest_path = VIDEO_CONFIG.videos_dir / safe_filename
    VIDEO_CONFIG.videos_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Stream file to disk enforcing max size
        bytes_written = 0
        with open(video_dest_path, "wb") as buffer:
            while chunk := await file.read(1024 * 1024):  # 1 MB chunks
                bytes_written += len(chunk)
                if bytes_written > VIDEO_CONFIG.max_file_size_bytes:
                    buffer.close()
                    video_dest_path.unlink()
                    JOB_MANAGER.delete_job(job.job_id)
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file exceeds {VIDEO_CONFIG.max_file_size_bytes // (1024*1024)} MB limit."
                    )
                buffer.write(chunk)

        # Validate video decodability
        is_valid, err_msg = validate_video_file(video_dest_path)
        if not is_valid:
            video_dest_path.unlink(missing_ok=True)
            JOB_MANAGER.delete_job(job.job_id)
            raise HTTPException(status_code=400, detail=f"Corrupt or invalid video file: {err_msg}")

        # Extract metadata
        metadata = extract_video_metadata(video_dest_path, job.job_id)
        JOB_MANAGER.attach_metadata(job.job_id, metadata)
        JOB_MANAGER.update_job_stage(
            job.job_id,
            stage=VideoProcessingStage.VALIDATING,
            description=f"Video uploaded successfully. Duration: {metadata.duration_s}s, {metadata.fps} FPS, {metadata.width}x{metadata.height}."
        )

        return JOB_MANAGER.get_job(job.job_id)

    except HTTPException:
        raise
    except Exception as e:
        video_dest_path.unlink(missing_ok=True)
        JOB_MANAGER.delete_job(job.job_id)
        raise HTTPException(status_code=500, detail=f"Internal error processing upload: {str(e)}")


@router.get("/jobs", response_model=List[VideoJobStatus])
def list_video_jobs():
    """Returns all registered video intelligence jobs."""
    return JOB_MANAGER.list_jobs()


@router.get("/jobs/{job_id}", response_model=VideoJobStatus)
def get_video_job(job_id: str):
    """Retrieves full status and metadata for a specific video job."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")
    return job


@router.get("/jobs/{job_id}/status")
def get_job_status(job_id: str):
    """Lightweight polling endpoint returning progress percentage and current stage."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")
    return {
        "job_id": job.job_id,
        "status": job.status,
        "progress_pct": job.progress_pct,
        "stage_description": job.current_stage_description,
        "processed_frames": job.processed_frames,
        "total_frames": job.total_frames,
        "processing_fps": job.processing_fps,
        "error_message": job.error_message
    }


@router.post("/jobs/{job_id}/process", response_model=VideoJobStatus)
def start_video_processing(job_id: str, request: VideoProcessRequest):
    """
    Initiates asynchronous computer vision detection, tracking, calibration, and analysis.
    """
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    # Locate uploaded video file
    safe_prefix = f"{job_id}_"
    matches = list(VIDEO_CONFIG.videos_dir.glob(f"{safe_prefix}*"))
    if not matches:
        raise HTTPException(status_code=404, detail="Underlying video file not found on disk.")
    video_path = matches[0]

    # Launch asynchronous pipeline
    launched = VIDEO_PIPELINE.start_processing(job_id, video_path, request)
    if not launched:
        raise HTTPException(status_code=500, detail="Failed to initialize processing pipeline.")

    return JOB_MANAGER.get_job(job_id)


@router.post("/jobs/{job_id}/calibrate", response_model=PitchCalibrationData)
def calibrate_pitch(
    job_id: str,
    pixel_points: List[List[float]],
    pitch_points_m: List[List[float]]
):
    """
    Accepts manual point correspondences to compute a verified planar homography.
    """
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    pts_px = [(p[0], p[1]) for p in pixel_points]
    pts_pitch = [(p[0], p[1]) for p in pitch_points_m]

    calibrator = HomographyCalibrator()
    calib = calibrator.compute_from_point_pairs(pts_px, pts_pitch)
    calib.is_manual_override = True

    # Update job record
    job.calibration = calib
    JOB_MANAGER._save_job_to_disk(job)
    return calib


@router.get("/jobs/{job_id}/shots", response_model=List[BroadcastShotMetadata])
def get_job_shots(job_id: str):
    """Returns detected broadcast shot segments with perspective classifications."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")
    return job.shots


@router.get("/jobs/{job_id}/tracks")
def get_job_tracks(
    job_id: str,
    format: str = Query("frames", description="Export format: 'frames' or 'records'")
):
    """
    Returns extracted tracking data either as sequential TacticalGhost TrackingFrames
    or flat UnifiedTrackingRecords.
    """
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    target_file = (
        VIDEO_CONFIG.jobs_dir / f"{job_id}_frames.json"
        if format == "frames"
        else VIDEO_CONFIG.jobs_dir / f"{job_id}_tracks.json"
    )

    if not target_file.exists():
        return []

    with open(target_file, "r", encoding="utf-8") as f:
        return json.load(f)


@router.get("/jobs/{job_id}/quality", response_model=Optional[TrackQualitySummary])
def get_job_quality(job_id: str):
    """Returns tracking continuity, fragmentation, missing ratio, and confidence scores."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")
    return job.quality


@router.get("/jobs/{job_id}/analytics", response_model=List[VideoLinkedTacticalInsight])
def get_job_analytics(job_id: str):
    """Returns video-linked tactical insights referencing exact source video timestamps."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    insights_file = VIDEO_CONFIG.jobs_dir / f"{job_id}_insights.json"
    if not insights_file.exists():
        return []

    with open(insights_file, "r", encoding="utf-8") as f:
        return json.load(f)


@router.get("/jobs/{job_id}/export")
def export_tracking_data(job_id: str):
    """Exports validated tracking dataset as downloadable JSON."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    frames_file = VIDEO_CONFIG.jobs_dir / f"{job_id}_frames.json"
    if not frames_file.exists():
        raise HTTPException(status_code=400, detail="Tracking frames have not been generated yet.")

    return FileResponse(
        path=str(frames_file),
        filename=f"tacticalghost_tracking_{job_id}.json",
        media_type="application/json"
    )


@router.delete("/jobs/{job_id}")
def delete_video_job(job_id: str):
    """Deletes job record, video file, and all associated tracking artifacts."""
    job = JOB_MANAGER.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Video job '{job_id}' not found.")

    # Remove video file
    for f in VIDEO_CONFIG.videos_dir.glob(f"{job_id}_*"):
        f.unlink(missing_ok=True)

    # Remove job artifact files
    for f in VIDEO_CONFIG.jobs_dir.glob(f"{job_id}*"):
        f.unlink(missing_ok=True)

    JOB_MANAGER.delete_job(job_id)
    return {"status": "deleted", "job_id": job_id}
