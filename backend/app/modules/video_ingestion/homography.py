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


class CameraMotionCompensator:
    """
    Lightweight sparse Lucas-Kanade optical-flow camera pan compensator (Phase 10).

    Tracks pitch/background keypoints (masking out detected player bounding boxes)
    to estimate cumulative frame-to-frame translation (dx, dy) within a continuous
    camera shot. Resets cleanly on every scene cut and clamps cumulative shifts to
    `max_shift_ratio * frame_dim` so noisy frames cannot blow up homography projections.
    """

    def __init__(self, max_shift_ratio: float = 0.35, max_corners: int = 120):
        self.max_shift_ratio = float(min(0.35, max(0.05, max_shift_ratio)))
        self.max_corners = int(max(20, max_corners))
        self._prev_gray: Optional[np.ndarray] = None
        self.cum_dx: float = 0.0
        self.cum_dy: float = 0.0

    def reset(self) -> None:
        self._prev_gray = None
        self.cum_dx = 0.0
        self.cum_dy = 0.0

    def update(
        self,
        frame_bgr: np.ndarray,
        exclude_boxes: Optional[Sequence[Sequence[float]]] = None,
    ) -> Tuple[float, float]:
        """Updates cumulative pan offset (cum_dx, cum_dy) in pixels for `frame_bgr`."""
        if frame_bgr is None or frame_bgr.size == 0:
            return (self.cum_dx, self.cum_dy)

        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape[:2]

        if self._prev_gray is None or self._prev_gray.shape != gray.shape:
            self._prev_gray = gray
            self.cum_dx = 0.0
            self.cum_dy = 0.0
            return (0.0, 0.0)

        # Mask out detected player bounding boxes so only pitch/background drives flow
        mask = np.full((h, w), 255, dtype=np.uint8)
        if exclude_boxes:
            for box in exclude_boxes:
                if len(box) < 4:
                    continue
                x1 = max(0, min(w - 1, int(round(float(box[0]) - 4))))
                y1 = max(0, min(h - 1, int(round(float(box[1]) - 4))))
                x2 = max(0, min(w, int(round(float(box[2]) + 4))))
                y2 = max(0, min(h, int(round(float(box[3]) + 4))))
                if x2 > x1 and y2 > y1:
                    mask[y1:y2, x1:x2] = 0

        pts_prev = cv2.goodFeaturesToTrack(
            self._prev_gray,
            maxCorners=self.max_corners,
            qualityLevel=0.02,
            minDistance=12,
            blockSize=5,
            mask=mask,
        )
        dx, dy = 0.0, 0.0
        if pts_prev is not None and len(pts_prev) >= 4:
            pts_next, status, _ = cv2.calcOpticalFlowPyrLK(
                self._prev_gray,
                gray,
                pts_prev,
                None,
                winSize=(15, 15),
                maxLevel=2,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 0.03),
            )
            if pts_next is not None and status is not None:
                good_mask = status.reshape(-1) == 1
                good_prev = pts_prev.reshape(-1, 2)[good_mask]
                good_next = pts_next.reshape(-1, 2)[good_mask]
                if len(good_prev) >= 4:
                    deltas = good_next - good_prev
                    med_dx = float(np.median(deltas[:, 0]))
                    med_dy = float(np.median(deltas[:, 1]))
                    # Ignore absurd single-step jumps (> 12% frame width)
                    if abs(med_dx) <= w * 0.12 and abs(med_dy) <= h * 0.12:
                        dx, dy = med_dx, med_dy

        max_dx = w * self.max_shift_ratio
        max_dy = h * self.max_shift_ratio
        self.cum_dx = float(np.clip(self.cum_dx + dx, -max_dx, max_dx))
        self.cum_dy = float(np.clip(self.cum_dy + dy, -max_dy, max_dy))
        self._prev_gray = gray
        return (round(self.cum_dx, 2), round(self.cum_dy, 2))

    def compensate_point(self, u: float, v: float) -> Tuple[float, float]:
        """Shifts pixel (u, v) back into the shot's reference frame."""
        return (float(u) - self.cum_dx, float(v) - self.cum_dy)
