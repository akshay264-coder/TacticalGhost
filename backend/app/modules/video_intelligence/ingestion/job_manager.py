"""
Video Processing Job Manager.
Maintains persistent state, metadata, and progress for asynchronous video processing jobs.
"""

import json
import os
import threading
from pathlib import Path
from typing import Dict, List, Optional
import uuid

from app.modules.video_intelligence.video_config import VIDEO_CONFIG
from app.modules.video_intelligence.video_schemas import (
    VideoJobStatus,
    VideoProcessingStage,
    VideoMetadata,
    CameraType,
)


class VideoJobManager:
    """
    Thread-safe manager for tracking video intelligence processing jobs.
    Persists state to backend/data/video_jobs/{job_id}.json.
    """

    def __init__(self, jobs_dir: Path = VIDEO_CONFIG.jobs_dir):
        self.jobs_dir = jobs_dir
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._jobs: Dict[str, VideoJobStatus] = {}
        self._load_all_jobs()

    def _get_job_file(self, job_id: str) -> Path:
        return self.jobs_dir / f"{job_id}.json"

    def _load_all_jobs(self):
        with self._lock:
            for job_file in self.jobs_dir.glob("*.json"):
                try:
                    with open(job_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        job = VideoJobStatus(**data)
                        self._jobs[job.job_id] = job
                except Exception as e:
                    print(f"Warning: Failed to load job file {job_file.name}: {e}")

    def create_job(self, filename: str, camera_type: CameraType = CameraType.AUTO) -> VideoJobStatus:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        job = VideoJobStatus(
            job_id=job_id,
            filename=filename,
            status=VideoProcessingStage.UPLOADED,
            progress_pct=0.0,
            current_stage_description="Video uploaded. Waiting for validation.",
            processed_frames=0,
            total_frames=0,
            processing_fps=0.0,
            camera_type=camera_type
        )
        with self._lock:
            self._jobs[job_id] = job
            self._save_job_to_disk(job)
        return job

    def get_job(self, job_id: str) -> Optional[VideoJobStatus]:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> List[VideoJobStatus]:
        with self._lock:
            return list(self._jobs.values())

    def update_job_stage(
        self,
        job_id: str,
        stage: VideoProcessingStage,
        description: str,
        progress_pct: Optional[float] = None,
        processed_frames: Optional[int] = None,
        total_frames: Optional[int] = None,
        processing_fps: Optional[float] = None,
        error_message: Optional[str] = None
    ) -> Optional[VideoJobStatus]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.status = stage
            job.current_stage_description = description
            if progress_pct is not None:
                job.progress_pct = max(0.0, min(100.0, progress_pct))
            if processed_frames is not None:
                job.processed_frames = processed_frames
            if total_frames is not None:
                job.total_frames = total_frames
            if processing_fps is not None:
                job.processing_fps = processing_fps
            if error_message is not None:
                job.error_message = error_message
            self._save_job_to_disk(job)
            return job

    def attach_metadata(self, job_id: str, metadata: VideoMetadata) -> Optional[VideoJobStatus]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.metadata = metadata
            job.total_frames = metadata.total_frames
            self._save_job_to_disk(job)
            return job

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            if job_id in self._jobs:
                del self._jobs[job_id]
                job_file = self._get_job_file(job_id)
                if job_file.exists():
                    job_file.unlink()
                return True
            return False

    def _save_job_to_disk(self, job: VideoJobStatus):
        job_file = self._get_job_file(job.job_id)
        with open(job_file, "w", encoding="utf-8") as f:
            f.write(job.model_dump_json(indent=2))


# Global singleton
JOB_MANAGER = VideoJobManager()
