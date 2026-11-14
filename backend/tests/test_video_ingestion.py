"""
Tests for Phase 21 Video Ingestion Subsystem.
Validates upload verification, metadata extraction, frame sampling, and job lifecycle.
"""

import os
from pathlib import Path
import tempfile
import cv2
import numpy as np
import pytest

from app.modules.video_intelligence.ingestion.video_metadata import extract_video_metadata
from app.modules.video_intelligence.ingestion.video_validator import validate_video_file
from app.modules.video_intelligence.ingestion.frame_sampler import FrameSampler
from app.modules.video_intelligence.ingestion.job_manager import VideoJobManager
from app.modules.video_intelligence.video_schemas import VideoProcessingStage, CameraType


@pytest.fixture
def synthetic_test_video():
    """Generates a small valid MP4 test video in a temporary directory."""
    temp_dir = tempfile.mkdtemp()
    video_path = Path(temp_dir) / "test_pitch_match.mp4"
    width, height, fps, num_frames = 640, 480, 25.0, 50

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(video_path), fourcc, fps, (width, height))

    for i in range(num_frames):
        # Green pitch-like frame
        frame = np.full((height, width, 3), (30, 120, 40), dtype=np.uint8)
        # Draw white pitch markings
        cv2.rectangle(frame, (50, 50), (width - 50, height - 50), (255, 255, 255), 2)
        # Draw a moving player blob
        cv2.circle(frame, (100 + i * 4, 200), 10, (0, 0, 255), -1)
        out.write(frame)

    out.release()
    yield video_path

    if video_path.exists():
        video_path.unlink()
    try:
        Path(temp_dir).rmdir()
    except Exception:
        pass


def test_video_metadata_extraction(synthetic_test_video):
    metadata = extract_video_metadata(synthetic_test_video, "vid_test_01")
    assert metadata.video_id == "vid_test_01"
    assert metadata.width == 640
    assert metadata.height == 480
    assert metadata.fps == 25.0
    assert metadata.total_frames >= 48
    assert metadata.duration_s > 1.8
    assert metadata.file_size_bytes > 1000


def test_video_validator_valid_file(synthetic_test_video):
    is_valid, err = validate_video_file(synthetic_test_video)
    assert is_valid is True
    assert err == ""


def test_video_validator_unsupported_format(tmp_path):
    bad_file = tmp_path / "match_notes.txt"
    bad_file.write_text("Not a video")
    is_valid, err = validate_video_file(bad_file)
    assert is_valid is False
    assert "Unsupported format" in err


def test_video_validator_empty_file(tmp_path):
    empty_file = tmp_path / "corrupt_match.mp4"
    empty_file.touch()
    is_valid, err = validate_video_file(empty_file)
    assert is_valid is False
    assert "0 bytes" in err


def test_frame_sampler_temporal_accuracy(synthetic_test_video):
    metadata = extract_video_metadata(synthetic_test_video, "vid_sample_01")
    # Request sampling at 10 Hz from 25 Hz source
    sampler = FrameSampler(synthetic_test_video, metadata, target_fps=10.0)
    assert sampler.step in (2, 3)  # 25 / 10 = 2.5 (banker's round gives 2)

    sampled_frames = list(sampler.sample_frames())
    assert len(sampled_frames) > 0
    # Verify frame tuple format and timestamp monotonic progression
    prev_time = -0.001
    for f_idx, t_s, frame_bgr in sampled_frames:
        assert isinstance(f_idx, int)
        assert isinstance(t_s, float)
        assert frame_bgr.shape == (480, 640, 3)
        assert t_s >= prev_time
        prev_time = t_s


def test_job_manager_lifecycle(tmp_path):
    manager = VideoJobManager(jobs_dir=tmp_path / "jobs")
    job = manager.create_job("tactical_derby.mp4", camera_type=CameraType.TACTICAL)
    assert job.status == VideoProcessingStage.UPLOADED
    assert job.progress_pct == 0.0

    # Advance stage
    updated = manager.update_job_stage(
        job.job_id,
        stage=VideoProcessingStage.DETECTING,
        description="Detecting players on tactical pitch",
        progress_pct=35.0,
        processed_frames=150,
        total_frames=450,
        processing_fps=18.5
    )
    assert updated.status == VideoProcessingStage.DETECTING
    assert updated.progress_pct == 35.0
    assert updated.processed_frames == 150

    # Reload from disk to verify persistence
    reloaded_manager = VideoJobManager(jobs_dir=tmp_path / "jobs")
    reloaded_job = reloaded_manager.get_job(job.job_id)
    assert reloaded_job is not None
    assert reloaded_job.status == VideoProcessingStage.DETECTING
    assert reloaded_job.progress_pct == 35.0

    # Delete job
    deleted = manager.delete_job(job.job_id)
    assert deleted is True
    assert manager.get_job(job.job_id) is None
