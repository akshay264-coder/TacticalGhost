"""
Pydantic Schemas for Phase 21 Video Intelligence Engine.
Defines strict data contracts for upload, detection, tracking, calibration, and analytics.
"""

from enum import Enum
from typing import Dict, List, Optional, Tuple, Any
from pydantic import BaseModel, Field


class VideoProcessingStage(str, Enum):
    UPLOADED = "UPLOADED"
    VALIDATING = "VALIDATING"
    PREPROCESSING = "PREPROCESSING"
    DETECTING = "DETECTING"
    TRACKING = "TRACKING"
    CALIBRATING = "CALIBRATING"
    ANALYZING = "ANALYZING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class CameraType(str, Enum):
    TACTICAL = "tactical"
    BROADCAST = "broadcast"
    AUTO = "auto"


class ShotViewType(str, Enum):
    FULL_PITCH_VIEW = "FULL_PITCH_VIEW"
    PARTIAL_PITCH_VIEW = "PARTIAL_PITCH_VIEW"
    CLOSE_UP = "CLOSE_UP"
    REPLAY = "REPLAY"
    UNCERTAIN_VIEW = "UNCERTAIN_VIEW"


class EvidenceLevel(str, Enum):
    OBSERVED_VIDEO_DETECTION = "OBSERVED_VIDEO_DETECTION"
    OBSERVED_TRACKING_POSITION = "OBSERVED_TRACKING_POSITION"
    INTERPOLATED_TRACKING_POSITION = "INTERPOLATED_TRACKING_POSITION"
    PREDICTED_TRACKING_POSITION = "PREDICTED_TRACKING_POSITION"
    CALIBRATED_PITCH_COORDINATE = "CALIBRATED_PITCH_COORDINATE"
    DETERMINISTIC_MODEL_ESTIMATE = "DETERMINISTIC_MODEL_ESTIMATE"
    TACTICAL_INTERPRETATION = "TACTICAL_INTERPRETATION"


class VideoMetadata(BaseModel):
    video_id: str
    filename: str
    duration_s: float
    fps: float
    width: int
    height: int
    total_frames: int
    codec: str
    file_size_bytes: int
    has_audio: bool = False
    is_variable_fps: bool = False


class BoundingBox(BaseModel):
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    confidence: float

    @property
    def foot_point(self) -> Tuple[float, float]:
        """Estimates the ground-contact foot point (bottom-center of bounding box)."""
        return ((self.x_min + self.x_max) / 2.0, self.y_max)


class DetectionRecord(BaseModel):
    frame_idx: int
    timestamp_s: float
    class_name: str  # "player", "goalkeeper", "referee", "ball"
    bbox: BoundingBox
    foot_x_pixel: float
    foot_y_pixel: float
    detection_confidence: float


class UnifiedTrackingRecord(BaseModel):
    match_id: str
    video_id: str
    frame_id: int
    timestamp: float
    track_id: str
    team_id: str  # "Home", "Away", "Referee", "Unknown"
    object_type: str  # "player", "goalkeeper", "referee", "ball"
    x_pixel: float
    y_pixel: float
    x_pitch: Optional[float] = None  # In meters [0, 105]
    y_pitch: Optional[float] = None  # In meters [0, 68]
    vx: float = 0.0
    vy: float = 0.0
    speed: float = 0.0
    acceleration: float = 0.0
    detection_confidence: float
    tracking_confidence: float
    calibration_confidence: float = 0.0
    observation_type: str = EvidenceLevel.OBSERVED_TRACKING_POSITION.value
    camera_shot_id: Optional[str] = None
    data_source: str = "video_derived"


class BroadcastShotMetadata(BaseModel):
    shot_id: str
    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float
    view_type: ShotViewType
    visible_player_count: int
    estimated_pitch_coverage_pct: float
    calibration_quality: float
    is_calibrated: bool = False


class PitchCalibrationData(BaseModel):
    is_valid: bool
    homography_matrix: Optional[List[List[float]]] = None
    reprojection_error_m: float = 0.0
    detected_landmarks_count: int = 0
    is_manual_override: bool = False
    quality_score: float = 0.0  # [0.0, 1.0]


class TrackQualitySummary(BaseModel):
    total_tracks: int
    average_track_duration_frames: float
    missing_frame_ratio: float
    id_switches: int
    fragmentation_score: float
    average_detection_confidence: float
    team_classification_confidence: float


class VideoJobStatus(BaseModel):
    job_id: str
    filename: str
    status: VideoProcessingStage
    progress_pct: float
    current_stage_description: str
    processed_frames: int
    total_frames: int
    processing_fps: float
    camera_type: CameraType = CameraType.AUTO
    metadata: Optional[VideoMetadata] = None
    error_message: Optional[str] = None
    calibration: Optional[PitchCalibrationData] = None
    quality: Optional[TrackQualitySummary] = None
    shot_count: int = 0
    shots: List[BroadcastShotMetadata] = []


class VideoProcessRequest(BaseModel):
    camera_type: CameraType = CameraType.AUTO
    sampling_fps: Optional[float] = 10.0
    home_team_color: Optional[str] = "#DC2626"  # Red default
    away_team_color: Optional[str] = "#2563EB"  # Blue default
    enable_ball_tracking: bool = True
    manual_calibration_points: Optional[List[Dict[str, float]]] = None


class VideoLinkedTacticalInsight(BaseModel):
    insight_id: str
    title: str
    tactical_theme: str
    start_time_s: float
    end_time_s: float
    start_frame: int
    end_frame: int
    supporting_shot_id: Optional[str] = None
    relevant_player_ids: List[str] = []
    description: str
    evidence_tier: str
    key_metrics: Dict[str, Any] = {}
