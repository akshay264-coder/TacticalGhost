"""
Planar Pitch Homography Calibration & Projection (Phase 2A).

Maps pixel foot-points ((x1 + x2) / 2, y2) onto TacticalGhost's standard
105m x 68m metric pitch coordinate system.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np

from app.core.pitch import PITCH_DIMS


class PitchHomographyCalibrator:
    """Computes and applies pixel-to-pitch planar homography transforms."""

    def __init__(
        self,
        pitch_length: float = PITCH_DIMS.length,
        pitch_width: float = PITCH_DIMS.width,
    ):
        self.pitch_length = float(pitch_length)
        self.pitch_width = float(pitch_width)
        self.H: Optional[np.ndarray] = None
        self.image_points: List[List[float]] = []
        self.pitch_points: List[List[float]] = []
        self.is_fallback: bool = False
        self.reprojection_error_m: Optional[float] = None
        self.calibrated_region: str = "full_pitch"

    def fit(
        self,
        image_points: Sequence[Sequence[float]],
        pitch_points: Optional[Sequence[Sequence[float]]] = None,
    ) -> Dict[str, Any]:
        """
        Fits homography from >= 4 corresponding (u, v) image pixels to (X, Y) pitch metres.
        If `pitch_points` is omitted and exactly 4 image points are supplied, assumes
        clockwise pitch corners: top-left, top-right, bottom-right, bottom-left.
        """
        if len(image_points) < 4:
            raise ValueError("At least 4 image points are required for planar homography.")

        src = np.asarray(image_points, dtype=np.float32).reshape(-1, 2)
        if pitch_points is None:
            if len(src) != 4:
                raise ValueError("pitch_points must be provided when more than 4 image points are supplied.")
            dst = np.array(
                [
                    [0.0, self.pitch_width],
                    [self.pitch_length, self.pitch_width],
                    [self.pitch_length, 0.0],
                    [0.0, 0.0],
                ],
                dtype=np.float32,
            )
        else:
            dst = np.asarray(pitch_points, dtype=np.float32).reshape(-1, 2)
            if len(src) != len(dst):
                raise ValueError("image_points and pitch_points must have the same length.")

        if len(src) == 4:
            H = cv2.getPerspectiveTransform(src, dst)
        else:
            H, _ = cv2.findHomography(src, dst, method=cv2.RANSAC, ransacReprojThreshold=1.5)

        if H is None:
            raise ValueError("Failed to compute a valid homography matrix from the given points.")

        self.H = H
        self.image_points = [[round(float(x), 2), round(float(y), 2)] for x, y in src]
        self.pitch_points = [[round(float(x), 2), round(float(y), 2)] for x, y in dst]
        self.is_fallback = False
        self.reprojection_error_m = self._compute_rmse(src, dst)
        return self.to_dict()

    def fit_default_trapezoid(self, width: int, height: int) -> Dict[str, Any]:
        """
        Applies an approximate wide-camera fallback homography when manual pitch
        corners have not been provided. Explicitly flags `is_fallback=True`.
        """
        w = float(max(width, 1))
        h = float(max(height, 1))
        src = [
            [w * 0.14, h * 0.22],
            [w * 0.86, h * 0.22],
            [w * 0.98, h * 0.94],
            [w * 0.02, h * 0.94],
        ]
        result = self.fit(src)
        self.is_fallback = True
        self.calibrated_region = "full_pitch"
        result["is_fallback"] = True
        result["calibrated_region"] = "full_pitch"
        return result

    def fit_defending_half_trapezoid(
        self,
        width: int,
        height: int,
        defending_side: str,
    ) -> Dict[str, Any]:
        """
        Broadcast goal clips usually frame ONE half of the pitch rather than all 105m.
        Maps the default wide-camera trapezoid onto the defending half:
        - 'left'  -> x in [0, 58],   y in [0, 68]
        - 'right' -> x in [47, 105], y in [0, 68]
        """
        w = float(max(width, 1))
        h = float(max(height, 1))
        src = [
            [w * 0.10, h * 0.22],
            [w * 0.90, h * 0.22],
            [w * 0.98, h * 0.94],
            [w * 0.02, h * 0.94],
        ]
        if defending_side == "left":
            x_min, x_max = 0.0, 58.0
            region = "left_half"
        elif defending_side == "right":
            x_min, x_max = 47.0, 105.0
            region = "right_half"
        else:
            return self.fit_default_trapezoid(width, height)

        dst = [
            [x_min, self.pitch_width],
            [x_max, self.pitch_width],
            [x_max, 0.0],
            [x_min, 0.0],
        ]
        result = self.fit(src, pitch_points=dst)
        self.is_fallback = True
        self.calibrated_region = region
        result["is_fallback"] = True
        result["calibrated_region"] = region
        return result

    def _compute_rmse(self, src: np.ndarray, dst: np.ndarray) -> float:
        if self.H is None or len(src) == 0:
            return 0.0
        pts = src.reshape(-1, 1, 2).astype(np.float32)
        projected = cv2.perspectiveTransform(pts, self.H).reshape(-1, 2)
        errors = np.linalg.norm(projected - dst, axis=1)
        return round(float(np.sqrt(np.mean(errors ** 2))), 3)

    def project_point(self, u: float, v: float, clamp: bool = True) -> Tuple[float, float]:
        if self.H is None:
            raise RuntimeError("Homography has not been fitted yet.")
        pt = np.array([[[float(u), float(v)]]], dtype=np.float32)
        out = cv2.perspectiveTransform(pt, self.H).reshape(2)
        x, y = float(out[0]), float(out[1])
        if clamp:
            x = float(np.clip(x, 0.0, self.pitch_length))
            y = float(np.clip(y, 0.0, self.pitch_width))
        return round(x, 2), round(y, 2)

    def project_foot_point(self, box_xyxy: Sequence[float], clamp: bool = True) -> Tuple[float, float]:
        x1, _, x2, y2 = [float(v) for v in box_xyxy]
        u = (x1 + x2) / 2.0
        v = y2
        return self.project_point(u, v, clamp=clamp)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.H is not None,
            "is_fallback": self.is_fallback,
            "homography_matrix": self.H.tolist() if self.H is not None else None,
            "reprojection_error_m": self.reprojection_error_m,
            "image_points": self.image_points,
            "pitch_points": self.pitch_points,
            "calibrated_region": self.calibrated_region,
            "pitch_dimensions": {"length": self.pitch_length, "width": self.pitch_width},
        }
