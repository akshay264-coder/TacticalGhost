"""
Processes the two sample video clips through the video intelligence pipeline
to generate authentic jobs, tracking artifacts, calibration data, and tactical insights.
"""

import sys
from pathlib import Path

# Add backend directory to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import time
from app.modules.video_intelligence.ingestion.job_manager import JOB_MANAGER
from app.modules.video_intelligence.ingestion.video_metadata import extract_video_metadata
from app.modules.video_intelligence.video_schemas import VideoProcessRequest, CameraType
from app.modules.video_intelligence.video_pipeline import VIDEO_PIPELINE

VIDEOS_DIR = Path("backend/data/videos")


def process_sample(filename: str, cam_type: CameraType):
    video_path = VIDEOS_DIR / filename
    if not video_path.exists():
        print(f"File not found: {video_path}")
        return

    # Create job
    job = JOB_MANAGER.create_job(filename=filename, camera_type=cam_type)
    metadata = extract_video_metadata(video_path, job.job_id)
    JOB_MANAGER.attach_metadata(job.job_id, metadata)
    print(f"Created job {job.job_id} for {filename} ({metadata.duration_s}s, {metadata.fps} FPS)")

    req = VideoProcessRequest(
        camera_type=cam_type,
        sampling_fps=10.0,
        home_team_color="#DC2626",
        away_team_color="#2563EB",
        enable_ball_tracking=True
    )

    # Run synchronously in main thread for verification
    VIDEO_PIPELINE._run_pipeline(job.job_id, video_path, req)

    final_job = JOB_MANAGER.get_job(job.job_id)
    print(f"Job {job.job_id} finished: status={final_job.status}, frames={final_job.processed_frames}, shots={final_job.shot_count}")


if __name__ == "__main__":
    process_sample("tactical_sample_match.mp4", CameraType.TACTICAL)
    process_sample("broadcast_sample_match.mp4", CameraType.BROADCAST)
