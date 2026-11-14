"""
TacticalGhost Video Intelligence Engine (Phase 21).
Transforms raw football match footage into spatiotemporal tracking data and tactical intelligence.
"""

from app.modules.video_intelligence.video_config import VIDEO_CONFIG
from app.modules.video_intelligence.video_schemas import (
    VideoProcessingStage,
    CameraType,
    EvidenceLevel,
    VideoMetadata,
    UnifiedTrackingRecord,
    VideoJobStatus,
    VideoProcessRequest,
    VideoLinkedTacticalInsight,
)
from app.modules.video_intelligence.ingestion.job_manager import JOB_MANAGER
from app.modules.video_intelligence.video_pipeline import VIDEO_PIPELINE
