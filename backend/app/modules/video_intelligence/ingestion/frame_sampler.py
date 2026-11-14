"""
Video Frame Sampler & Temporal Synchronizer.
Iterates through video frames according to a configurable target sampling FPS
while preserving the exact, authentic video timestamp.
"""

from pathlib import Path
from typing import Generator, Tuple, Optional
import numpy as np
import cv2

from app.modules.video_intelligence.video_schemas import VideoMetadata


class FrameSampler:
    """
    Samples frames from a video stream at a target FPS without discarding timing fidelity.
    """

    def __init__(self, video_path: Path, metadata: VideoMetadata, target_fps: Optional[float] = None):
        self.video_path = video_path
        self.metadata = metadata
        self.source_fps = max(1.0, metadata.fps)
        self.target_fps = target_fps if target_fps and target_fps > 0 else self.source_fps
        # Calculate step interval in source frames
        self.step = max(1, int(round(self.source_fps / self.target_fps)))

    def sample_frames(self) -> Generator[Tuple[int, float, np.ndarray], None, None]:
        """
        Yields (source_frame_idx, timestamp_seconds, frame_bgr).
        """
        cap = cv2.VideoCapture(str(self.video_path))
        if not cap.isOpened():
            raise ValueError(f"Could not open video file: {self.video_path}")

        current_frame_idx = 0
        try:
            while True:
                ret, frame = cap.read()
                if not ret or frame is None:
                    break

                if current_frame_idx % self.step == 0:
                    # Calculate exact authentic timestamp in seconds
                    timestamp_s = round(current_frame_idx / self.source_fps, 3)
                    yield (current_frame_idx, timestamp_s, frame)

                current_frame_idx += 1
        finally:
            cap.release()
