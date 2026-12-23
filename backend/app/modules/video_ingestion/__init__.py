"""
Phase 2A: Video Ingestion Package for TacticalGhost.
Provides upload job persistence, Lab/K-Means jersey colour clustering,
planar pitch homography projection, and YOLO/tracking-to-mistake orchestration.
"""

from app.modules.video_ingestion.video_store import (
    VIDEO_UPLOADS_DIR,
    VALID_STATUSES,
    VideoUploadStore,
    UploadedVideoSequenceManager,
    default_video_store,
)
from app.modules.video_ingestion.team_classifier import (
    extract_torso_lab_color,
    cluster_jersey_colors,
    assign_track_teams,
)
from app.modules.video_ingestion.homography import (
    PitchHomographyCalibrator,
)
from app.modules.video_ingestion.tracker_pipeline import (
    VideoTrackerPipeline,
    extract_video_metadata_and_preview,
    detect_players_in_frame,
)

__all__ = [
    "VIDEO_UPLOADS_DIR",
    "VALID_STATUSES",
    "VideoUploadStore",
    "UploadedVideoSequenceManager",
    "default_video_store",
    "extract_torso_lab_color",
    "cluster_jersey_colors",
    "assign_track_teams",
    "PitchHomographyCalibrator",
    "VideoTrackerPipeline",
    "extract_video_metadata_and_preview",
    "detect_players_in_frame",
]
