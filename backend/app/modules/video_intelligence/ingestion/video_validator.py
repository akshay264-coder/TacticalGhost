"""
Video Validation & Format Verification.
Validates file extension, size limits, container integrity, and decodability.
"""

from pathlib import Path
from typing import Tuple
import cv2

from app.modules.video_intelligence.video_config import VIDEO_CONFIG


def validate_video_file(video_path: Path, max_size_bytes: int = VIDEO_CONFIG.max_file_size_bytes) -> Tuple[bool, str]:
    """
    Validates an uploaded video file:
    1. Checks existence
    2. Validates file extension
    3. Enforces size boundaries
    4. Validates that OpenCV can decode at least the first frame
    
    Returns:
    - (is_valid: bool, error_message: str)
    """
    if not video_path.exists():
        return False, f"File not found: {video_path.name}"

    suffix = video_path.suffix.lower()
    if suffix not in VIDEO_CONFIG.supported_extensions:
        return False, f"Unsupported format '{suffix}'. Supported formats are: {', '.join(VIDEO_CONFIG.supported_extensions)}"

    file_size = video_path.stat().st_size
    if file_size == 0:
        return False, "File is empty (0 bytes)."

    if file_size > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        actual_mb = file_size / (1024 * 1024)
        return False, f"File size exceeds limit ({actual_mb:.1f} MB > {max_mb:.1f} MB)."

    # Verify stream decodability
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False, "Corrupt or unreadable video container."

    try:
        ret, frame = cap.read()
        if not ret or frame is None or frame.size == 0:
            return False, "Video container could not decode any visual frames."
        return True, ""
    finally:
        cap.release()
