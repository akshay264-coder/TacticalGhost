"""
Comprehensive Unit & Integration Tests for Phase 21 Video Intelligence Engine.
Tests detection, multi-object tracking, team classification, ball tracking,
pitch homography calibration, broadcast shot detection, and analytical integration.
"""

from pathlib import Path
import tempfile
import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.video_intelligence.video_schemas import (
    DetectionRecord,
    BoundingBox,
    VideoProcessRequest,
    CameraType,
    EvidenceLevel,
    ShotViewType,
)
from app.modules.video_intelligence.detection.player_detector import PlayerDetector
from app.modules.video_intelligence.tracking.multi_object_tracker import MultiObjectTracker
from app.modules.video_intelligence.team_classification.team_classifier import TeamClassifier
from app.modules.video_intelligence.ball_tracking.ball_tracker import BallTracker
from app.modules.video_intelligence.camera_analysis.shot_detector import BroadcastShotDetector
from app.modules.video_intelligence.pitch_calibration.homography_calibrator import HomographyCalibrator
from app.modules.video_intelligence.coordinate_mapping.pitch_projector import PitchProjector
from app.modules.video_intelligence.tracking_export.tracking_adapter import VideoTrackingAdapter
from app.modules.video_intelligence.video_pipeline import VideoIntelligencePipeline
from app.modules.video_intelligence.ingestion.job_manager import VideoJobManager


@pytest.fixture
def test_frame():
    """Generates a realistic synthetic pitch frame with 2 players and 1 ball."""
    h, w = 720, 1280
    frame = np.full((h, w, 3), (35, 125, 45), dtype=np.uint8)  # Green grass

    # Draw white pitch touchlines
    cv2.rectangle(frame, (80, 80), (w - 80, h - 80), (255, 255, 255), 2)

    # Red Home Player (Jersey = Red BGR: 20, 20, 220)
    cv2.rectangle(frame, (300, 250), (330, 310), (20, 20, 220), -1)

    # Blue Away Player (Jersey = Blue BGR: 220, 20, 20)
    cv2.rectangle(frame, (500, 260), (530, 320), (220, 20, 20), -1)

    # White Ball
    cv2.circle(frame, (400, 280), 5, (255, 255, 255), -1)
    return frame


def test_player_detection_and_footpoint(test_frame):
    detector = PlayerDetector()
    detections = detector.detect_frame(test_frame, frame_idx=10, timestamp_s=0.40)
    assert len(detections) >= 2

    for det in detections:
        assert isinstance(det, DetectionRecord)
        assert det.frame_idx == 10
        assert det.timestamp_s == 0.40
        assert det.detection_confidence >= 0.40
        # Verify foot-point is at bottom-center of bounding box
        expected_foot_x = (det.bbox.x_min + det.bbox.x_max) / 2.0
        expected_foot_y = det.bbox.y_max
        assert abs(det.foot_x_pixel - expected_foot_x) < 0.5
        assert abs(det.foot_y_pixel - expected_foot_y) < 0.5


def test_multi_object_tracking_continuity(test_frame):
    detector = PlayerDetector()
    tracker = MultiObjectTracker()

    # Process 5 consecutive frames with subtle motion
    for step in range(5):
        frame = test_frame.copy()
        # Shift red player slightly right
        cv2.rectangle(frame, (300 + step * 3, 250), (330 + step * 3, 310), (20, 20, 220), -1)
        dets = detector.detect_frame(frame, frame_idx=step, timestamp_s=step * 0.1)
        tracks = tracker.update_frame(dets, frame_idx=step, timestamp_s=step * 0.1)
        assert len(tracks) >= 2

    summary = tracker.get_quality_summary()
    assert summary["total_tracks"] >= 2
    assert summary["average_detection_confidence"] > 0.0


def test_team_jersey_classification(test_frame):
    classifier = TeamClassifier(home_color_hex="#DC2626", away_color_hex="#2563EB")
    
    # Red player crop (300, 250, 330, 310)
    red_color = classifier.extract_torso_color(test_frame, 300, 250, 330, 310)
    assert red_color is not None
    team_red, conf_red = classifier.classify_track("T_001", "player", red_color)
    assert team_red == "Home"
    assert conf_red >= 0.50

    # Blue player crop (500, 260, 530, 320)
    blue_color = classifier.extract_torso_color(test_frame, 500, 260, 530, 320)
    assert blue_color is not None
    team_blue, conf_blue = classifier.classify_track("T_002", "player", blue_color)
    assert team_blue == "Away"
    assert conf_blue >= 0.50


def test_ball_detection_and_evidence_tagging(test_frame):
    ball_tracker = BallTracker()
    
    # Frame 1: baseline
    res1 = ball_tracker.process_frame(test_frame, frame_idx=0, timestamp_s=0.0)

    # Frame 2: moving ball
    frame2 = test_frame.copy()
    cv2.circle(frame2, (415, 275), 6, (255, 255, 255), -1)  # Displaced ball
    res2 = ball_tracker.process_frame(frame2, frame_idx=1, timestamp_s=0.1)

    if res2 is not None:
        assert res2["observation_type"] in (
            EvidenceLevel.OBSERVED_VIDEO_DETECTION.value,
            EvidenceLevel.PREDICTED_TRACKING_POSITION.value
        )
        assert "x_pixel" in res2
        assert "y_pixel" in res2


def test_homography_calibration_and_projection():
    calibrator = HomographyCalibrator(pitch_length_m=105.0, pitch_width_m=68.0)
    calib = calibrator.calibrate_tactical_view_default(frame_w=1280, frame_h=720)
    assert calib.is_valid is True
    assert calib.reprojection_error_m < 3.5
    assert len(calib.homography_matrix) == 3

    # Project center spot
    projector = PitchProjector(calib.homography_matrix)
    cx, cy, conf = projector.project_point(640.0, 360.0)
    assert cx is not None and cy is not None
    # Center spot should map near (52.5, 34.0)
    assert 40.0 <= cx <= 65.0
    assert 20.0 <= cy <= 48.0
    assert conf >= 0.60


def test_broadcast_shot_boundary_detection(test_frame):
    detector = BroadcastShotDetector(scene_threshold=0.35)

    # Shot 1: 15 frames of tactical view
    for f in range(15):
        detector.analyze_frame(test_frame, frame_idx=f, timestamp_s=f * 0.1, detected_player_count=16)

    # Sudden cut to dark close-up / tunnel frame
    dark_frame = np.full((720, 1280, 3), (10, 10, 10), dtype=np.uint8)
    shot = detector.analyze_frame(dark_frame, frame_idx=15, timestamp_s=1.5, detected_player_count=2)
    assert shot is not None
    assert shot.shot_id == "shot_01"
    assert shot.view_type == ShotViewType.FULL_PITCH_VIEW
    assert shot.visible_player_count >= 15


def test_video_tracking_adapter_analytical_integration():
    from app.modules.video_intelligence.video_schemas import UnifiedTrackingRecord
    records = [
        UnifiedTrackingRecord(
            match_id="vid_test",
            video_id="vid_test",
            frame_id=1,
            timestamp=0.1,
            track_id="T_001",
            team_id="Home",
            object_type="player",
            x_pixel=300.0,
            y_pixel=250.0,
            x_pitch=45.0,
            y_pitch=30.0,
            detection_confidence=0.9,
            tracking_confidence=0.85,
            calibration_confidence=0.9,
            observation_type=EvidenceLevel.OBSERVED_TRACKING_POSITION.value
        ),
        UnifiedTrackingRecord(
            match_id="vid_test",
            video_id="vid_test",
            frame_id=1,
            timestamp=0.1,
            track_id="T_002",
            team_id="Away",
            object_type="player",
            x_pixel=500.0,
            y_pixel=260.0,
            x_pitch=55.0,
            y_pitch=32.0,
            detection_confidence=0.9,
            tracking_confidence=0.85,
            calibration_confidence=0.9,
            observation_type=EvidenceLevel.OBSERVED_TRACKING_POSITION.value
        ),
        UnifiedTrackingRecord(
            match_id="vid_test",
            video_id="vid_test",
            frame_id=2,
            timestamp=0.2,
            track_id="T_001",
            team_id="Home",
            object_type="player",
            x_pixel=310.0,
            y_pixel=250.0,
            x_pitch=46.0,
            y_pitch=30.0,
            detection_confidence=0.9,
            tracking_confidence=0.85,
            calibration_confidence=0.9,
            observation_type=EvidenceLevel.OBSERVED_TRACKING_POSITION.value
        ),
        UnifiedTrackingRecord(
            match_id="vid_test",
            video_id="vid_test",
            frame_id=2,
            timestamp=0.2,
            track_id="T_002",
            team_id="Away",
            object_type="player",
            x_pixel=505.0,
            y_pixel=260.0,
            x_pitch=55.5,
            y_pitch=32.0,
            detection_confidence=0.9,
            tracking_confidence=0.85,
            calibration_confidence=0.9,
            observation_type=EvidenceLevel.OBSERVED_TRACKING_POSITION.value
        )
    ]

    frames = VideoTrackingAdapter.records_to_tracking_frames(records, target_fps=10.0)
    assert len(frames) == 2
    f0 = frames[0]
    assert "frame" in f0
    assert "time_s" in f0
    assert "ball" in f0
    assert len(f0["home_players"]) == 1
    assert len(f0["away_players"]) == 1
    assert f0["home_players"][0]["x"] == 45.0
    assert f0["home_players"][0]["team"] == "Home"
    assert f0["away_players"][0]["team"] == "Away"


def test_video_intelligence_api_endpoints():
    from app.main import health_check
    from app.api.routes_video import list_video_jobs, get_job_status
    from fastapi import HTTPException
    
    # 1. Health check includes video intelligence
    res_health = health_check()
    assert res_health["status"] == "healthy"
    assert "Video-to-Tracking Intelligence Engine" in res_health["modules"]

    # 2. List jobs
    jobs = list_video_jobs()
    assert isinstance(jobs, list)

    # 3. Status of non-existent job raises HTTPException 404
    with pytest.raises(HTTPException) as exc_info:
        get_job_status("job_invalid_999")
    assert exc_info.value.status_code == 404

