"""
Planar Homography Pitch Calibrator.
Maps 2D camera image coordinates (pixels) to metric FIFA pitch coordinates (105m x 68m)
using Direct Linear Transformation (DLT) with RANSAC outlier rejection.
"""

from typing import List, Tuple, Optional, Dict
import numpy as np
import cv2

from app.modules.video_intelligence.video_schemas import PitchCalibrationData
from app.modules.video_intelligence.video_config import VIDEO_CONFIG


class HomographyCalibrator:
    """
    Estimates perspective transformation matrix H mapping pixels (u, v) -> pitch (X, Y) in meters.
    Standard FIFA pitch coordinate convention:
    - (0.0, 0.0) = Home goal line / bottom touchline
    - (105.0, 0.0) = Away goal line / bottom touchline
    - (105.0, 68.0) = Away goal line / top touchline
    - (0.0, 68.0) = Home goal line / top touchline
    - (52.5, 34.0) = Center spot
    """

    def __init__(self, pitch_length_m: float = 105.0, pitch_width_m: float = 68.0):
        self.pitch_length = pitch_length_m
        self.pitch_width = pitch_width_m
        self.H: Optional[np.ndarray] = None
        self.H_inv: Optional[np.ndarray] = None
        self.reprojection_error_m: float = 0.0
        self.is_calibrated: bool = False

    def compute_from_point_pairs(
        self,
        pixel_points: List[Tuple[float, float]],
        pitch_points_m: List[Tuple[float, float]]
    ) -> PitchCalibrationData:
        """
        Computes planar homography matrix H from at least 4 point correspondences.
        """
        if len(pixel_points) < 4 or len(pitch_points_m) < 4:
            return PitchCalibrationData(
                is_valid=False,
                homography_matrix=None,
                reprojection_error_m=999.0,
                detected_landmarks_count=len(pixel_points),
                quality_score=0.0
            )

        src_pts = np.array(pixel_points, dtype=np.float32).reshape(-1, 1, 2)
        dst_pts = np.array(pitch_points_m, dtype=np.float32).reshape(-1, 1, 2)

        # Compute Homography with RANSAC
        H, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 5.0)

        if H is None or np.isnan(H).any():
            return PitchCalibrationData(
                is_valid=False,
                homography_matrix=None,
                reprojection_error_m=999.0,
                detected_landmarks_count=len(pixel_points),
                quality_score=0.0
            )

        self.H = H
        self.H_inv = np.linalg.pinv(H)

        # Calculate reprojection error
        projected = cv2.perspectiveTransform(src_pts, H)
        errors = np.linalg.norm(projected - dst_pts, axis=2).flatten()
        mean_error_m = float(np.mean(errors))
        self.reprojection_error_m = round(mean_error_m, 2)

        is_valid = mean_error_m <= VIDEO_CONFIG.max_reprojection_error_m
        self.is_calibrated = is_valid

        # Quality score [0.0, 1.0] inversely proportional to error
        quality = max(0.0, min(1.0, 1.0 - (mean_error_m / VIDEO_CONFIG.max_reprojection_error_m)))

        return PitchCalibrationData(
            is_valid=is_valid,
            homography_matrix=H.tolist(),
            reprojection_error_m=self.reprojection_error_m,
            detected_landmarks_count=len(pixel_points),
            is_manual_override=False,
            quality_score=round(quality, 2)
        )

    def calibrate_tactical_view_default(self, frame_w: int, frame_h: int) -> PitchCalibrationData:
        """
        Produces a canonical tactical wide-angle camera calibration baseline
        assuming standard elevated midpoint broadcast/tactical camera perspective.
        """
        # Pixel corners with standard tactical margin
        margin_x = frame_w * 0.08
        margin_y = frame_h * 0.12

        pixel_pts = [
            (margin_x, frame_h - margin_y),             # Bottom-left (Home goal line, bottom touchline)
            (frame_w - margin_x, frame_h - margin_y),     # Bottom-right (Away goal line, bottom touchline)
            (frame_w - margin_x * 1.5, margin_y),         # Top-right (Away goal line, top touchline)
            (margin_x * 1.5, margin_y),                   # Top-left (Home goal line, top touchline)
            (frame_w / 2.0, frame_h / 2.0)                # Center spot
        ]

        pitch_pts = [
            (0.0, 0.0),
            (self.pitch_length, 0.0),
            (self.pitch_length, self.pitch_width),
            (0.0, self.pitch_width),
            (self.pitch_length / 2.0, self.pitch_width / 2.0)
        ]

        return self.compute_from_point_pairs(pixel_pts, pitch_pts)
