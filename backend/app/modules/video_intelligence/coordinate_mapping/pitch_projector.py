"""
Pitch Coordinate Projector.
Projects 2D image coordinates (pixel foot points) into metric pitch meters [0, 105] x [0, 68]
via planar homography perspective transformation.
"""

from typing import Tuple, Optional, List
import numpy as np
import cv2


class PitchProjector:
    """
    Transforms pixel coordinates into metric pitch positions (X, Y) in meters.
    """

    def __init__(self, homography_matrix: Optional[np.ndarray] = None, pitch_len: float = 105.0, pitch_wid: float = 68.0):
        self.H = np.array(homography_matrix, dtype=np.float32) if homography_matrix is not None else None
        self.pitch_length = pitch_len
        self.pitch_width = pitch_wid

    def set_homography(self, H: np.ndarray):
        self.H = np.array(H, dtype=np.float32)

    def project_point(self, u: float, v: float) -> Tuple[Optional[float], Optional[float], float]:
        """
        Projects pixel point (u, v) onto pitch plane.
        Returns: (x_pitch_m, y_pitch_m, calibration_confidence).
        """
        if self.H is None:
            return None, None, 0.0

        pt = np.array([[[u, v]]], dtype=np.float32)
        try:
            res = cv2.perspectiveTransform(pt, self.H)
            x_m = float(res[0][0][0])
            y_m = float(res[0][0][1])

            # Check if point falls within reasonable pitch bounds (allowing 5m buffer around touchlines)
            if -8.0 <= x_m <= (self.pitch_length + 8.0) and -8.0 <= y_m <= (self.pitch_width + 8.0):
                # Clamp within pitch boundaries
                x_clamped = max(0.0, min(self.pitch_length, x_m))
                y_clamped = max(0.0, min(self.pitch_width, y_m))
                conf = 0.90 if (0.0 <= x_m <= self.pitch_length and 0.0 <= y_m <= self.pitch_width) else 0.65
                return round(x_clamped, 2), round(y_clamped, 2), conf
            else:
                # Far outside field
                return None, None, 0.20
        except Exception:
            return None, None, 0.0
