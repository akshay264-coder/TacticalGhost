"""
Video Intelligence Configuration & System Defaults.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple


@dataclass
class VideoIntelligenceConfig:
    # Storage directories
    base_data_dir: Path = Path("backend/data")
    videos_dir: Path = Path("backend/data/videos")
    jobs_dir: Path = Path("backend/data/video_jobs")
    
    # Supported video formats
    supported_extensions: List[str] = field(default_factory=lambda: [".mp4", ".mov", ".webm"])
    max_file_size_bytes: int = 500 * 1024 * 1024  # 500 MB default upload ceiling
    
    # Sampling & Preprocessing
    default_sampling_fps: float = 10.0  # Configurable processing frame rate (5.0, 10.0, 25.0)
    target_inference_width: int = 1280
    target_inference_height: int = 720
    
    # Detection thresholds
    player_confidence_threshold: float = 0.35
    ball_confidence_threshold: float = 0.20
    nms_iou_threshold: float = 0.45
    
    # Tracking thresholds
    max_cosine_distance: float = 0.2
    max_track_lost_frames: int = 30  # Max frames to keep lost track alive
    min_track_hits: int = 3          # Detections before track is confirmed
    
    # Pitch Calibration
    pitch_length_m: float = 105.0
    pitch_width_m: float = 68.0
    max_reprojection_error_m: float = 3.5  # Calibration rejection threshold
    
    # Broadcast shot detection
    scene_change_threshold: float = 30.0  # Histogram distance for shot cuts
    min_shot_duration_frames: int = 25    # Minimum frames to classify as distinct shot


VIDEO_CONFIG = VideoIntelligenceConfig()
