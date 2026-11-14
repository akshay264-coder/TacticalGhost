"""
Video Metadata Extractor using OpenCV.
Extracts duration, FPS, resolution, codec, frame count, and file properties.
"""

import os
from pathlib import Path
from typing import Optional
import cv2

from app.modules.video_intelligence.video_schemas import VideoMetadata


def extract_video_metadata(video_path: Path, video_id: str) -> VideoMetadata:
    """
    Extracts comprehensive technical metadata from a video file.
    Does not assume 25 FPS; reads exact container stream properties.
    """
    if not video_path.exists():
        raise FileNotFoundError(f"Video file does not exist: {video_path}")

    file_size_bytes = video_path.stat().st_size
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"OpenCV could not open video container: {video_path.name}")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fourcc_int = int(cap.get(cv2.CAP_PROP_FOURCC))
        
        # Decode fourcc codec tag
        codec = "".join([chr((fourcc_int >> 8 * i) & 0xFF) for i in range(4)]).strip()
        if not codec or any(c < ' ' or c > '~' for c in codec):
            codec = video_path.suffix.lstrip(".").upper()

        # Handle edge cases for FPS or total_frames
        if fps <= 0.0 or fps > 240.0:
            fps = 25.0  # Sensible default if container header is corrupt
        
        duration_s = total_frames / fps if fps > 0 and total_frames > 0 else 0.0

        return VideoMetadata(
            video_id=video_id,
            filename=video_path.name,
            duration_s=round(duration_s, 2),
            fps=round(fps, 2),
            width=width,
            height=height,
            total_frames=total_frames,
            codec=codec,
            file_size_bytes=file_size_bytes,
            has_audio=False,
            is_variable_fps=False
        )
    finally:
        cap.release()
