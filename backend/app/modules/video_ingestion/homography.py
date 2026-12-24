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
        self.calibration_warning: Optional[str] = None

    @staticmethod
    def _narrow_aspect_warning(width: int, height: int) -> Optional[str]:
        w = float(max(width, 1))
        h = float(max(height, 1))
        if h > w or (w / h) < 1.25:
            return (
                "Portrait/narrow aspect video detected — use wide-angle 16:9 broadcast clips "
                "or manual 4-point pitch corners for accurate distances"
            )
        return None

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
        self.calibration_warning = self._narrow_aspect_warning(width, height)
        result["is_fallback"] = True
        result["calibrated_region"] = "full_pitch"
        result["calibration_warning"] = self.calibration_warning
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
        self.calibration_warning = self._narrow_aspect_warning(width, height)
        result["is_fallback"] = True
        result["calibrated_region"] = region
        result["calibration_warning"] = self.calibration_warning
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
            "calibration_warning": self.calibration_warning,
            "pitch_dimensions": {"length": self.pitch_length, "width": self.pitch_width},
        }


class CameraMotionCompensator:
    """
    4-DoF similarity transform (pan + uniform zoom + small rotation) optical-flow
    camera compensator (Phase 10B).

    Tracks pitch/background keypoints (masking out detected player bounding boxes)
    via sparse Lucas-Kanade optical flow + RANSAC `cv2.estimateAffinePartial2D`,
    maintaining a cumulative 3x3 current-frame-to-anchor warp matrix `M_cum`.

    Resets cleanly on every scene cut and rejects degenerate updates.
    """

    def __init__(
        self,
        max_shift_ratio: float = 0.35,
        max_corners: int = 160,
        min_inliers: int = 8,
        min_scale_step: float = 0.92,
        max_scale_step: float = 1.08,
        min_cum_zoom: float = 0.65,
        max_cum_zoom: float = 1.55,
    ):
        self.max_shift_ratio = float(min(0.35, max(0.05, max_shift_ratio)))
        self.max_corners = int(max(20, max_corners))
        self.min_inliers = int(max(4, min_inliers))
        self.min_scale_step = float(min_scale_step)
        self.max_scale_step = float(max_scale_step)
        self.min_cum_zoom = float(min_cum_zoom)
        self.max_cum_zoom = float(max_cum_zoom)
        self._prev_gray: Optional[np.ndarray] = None
        self.M_cum: np.ndarray = np.eye(3, dtype=np.float64)
        self.cum_dx: float = 0.0
        self.cum_dy: float = 0.0
        self.cum_scale: float = 1.0
        # Stabilization telemetry
        self.pan_zoom_frames_stabilized: int = 0
        self.max_cumulative_shift_px: float = 0.0
        self.min_zoom_seen: float = 1.0
        self.max_zoom_seen: float = 1.0

    def reset(self) -> None:
        self._prev_gray = None
        self.M_cum = np.eye(3, dtype=np.float64)
        self.cum_dx = 0.0
        self.cum_dy = 0.0
        self.cum_scale = 1.0

    def update(
        self,
        frame_bgr: np.ndarray,
        exclude_boxes: Optional[Sequence[Sequence[float]]] = None,
    ) -> Tuple[float, float]:
        """
        Estimates the 4-DoF transform from `frame_bgr` back to the anchor frame
        and updates `self.M_cum`. Returns backward-compatible `(cum_dx, cum_dy)`.
        """
        if frame_bgr is None or frame_bgr.size == 0:
            return (self.cum_dx, self.cum_dy)

        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape[:2]

        if self._prev_gray is None or self._prev_gray.shape != gray.shape:
            self._prev_gray = gray
            self.M_cum = np.eye(3, dtype=np.float64)
            self.cum_dx = 0.0
            self.cum_dy = 0.0
            self.cum_scale = 1.0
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
            minDistance=10,
            blockSize=5,
            mask=mask,
        )
        accepted = False
        if pts_prev is not None and len(pts_prev) >= self.min_inliers:
            pts_next, status, _ = cv2.calcOpticalFlowPyrLK(
                self._prev_gray,
                gray,
                pts_prev,
                None,
                winSize=(17, 17),
                maxLevel=3,
                criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 15, 0.03),
            )
            if pts_next is not None and status is not None:
                good_mask = status.reshape(-1) == 1
                good_prev = pts_prev.reshape(-1, 2)[good_mask]
                good_next = pts_next.reshape(-1, 2)[good_mask]
                if len(good_prev) >= self.min_inliers:
                    # Estimate current -> previous similarity transform (4-DoF)
                    A_n2p, inliers = cv2.estimateAffinePartial2D(
                        good_next,
                        good_prev,
                        method=cv2.RANSAC,
                        ransacReprojThreshold=3.0,
                        maxIters=2000,
                    )
                    if A_n2p is not None and inliers is not None and int(np.sum(inliers)) >= self.min_inliers:
                        step_scale = float(np.hypot(A_n2p[0, 0], A_n2p[1, 0]))
                        if self.min_scale_step <= step_scale <= self.max_scale_step:
                            A3 = np.eye(3, dtype=np.float64)
                            A3[:2, :] = A_n2p
                            cand_M = self.M_cum @ A3
                            cand_scale = float(np.hypot(cand_M[0, 0], cand_M[1, 0]))
                            # Evaluate translation at frame center for zoom-invariant shift check
                            center_vec = np.array([w * 0.5, h * 0.5, 1.0], dtype=np.float64)
                            mapped_center = cand_M @ center_vec
                            cand_dx = -(mapped_center[0] - center_vec[0])
                            cand_dy = -(mapped_center[1] - center_vec[1])
                            max_dx = w * self.max_shift_ratio
                            max_dy = h * self.max_shift_ratio
                            if (
                                self.min_cum_zoom <= cand_scale <= self.max_cum_zoom
                                and abs(cand_dx) <= max_dx
                                and abs(cand_dy) <= max_dy
                            ):
                                self.M_cum = cand_M
                                self.cum_dx = float(cand_dx)
                                self.cum_dy = float(cand_dy)
                                self.cum_scale = cand_scale
                                shift_mag = float(np.hypot(self.cum_dx, self.cum_dy))
                                self.max_cumulative_shift_px = max(self.max_cumulative_shift_px, shift_mag)
                                self.min_zoom_seen = min(self.min_zoom_seen, cand_scale)
                                self.max_zoom_seen = max(self.max_zoom_seen, cand_scale)
                                self.pan_zoom_frames_stabilized += 1
                                accepted = True

        # Fallback: pure median translation if RANSAC lacked inliers on low-texture frames
        if not accepted and pts_prev is not None and len(pts_prev) >= 4:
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
                    if abs(med_dx) <= w * 0.12 and abs(med_dy) <= h * 0.12:
                        step_T = np.array([[1.0, 0.0, -med_dx], [0.0, 1.0, -med_dy], [0.0, 0.0, 1.0]], dtype=np.float64)
                        cand_M = self.M_cum @ step_T
                        cand_dx = self.cum_dx + med_dx
                        cand_dy = self.cum_dy + med_dy
                        if abs(cand_dx) <= w * self.max_shift_ratio and abs(cand_dy) <= h * self.max_shift_ratio:
                            self.M_cum = cand_M
                            self.cum_dx = float(cand_dx)
                            self.cum_dy = float(cand_dy)
                            shift_mag = float(np.hypot(self.cum_dx, self.cum_dy))
                            self.max_cumulative_shift_px = max(self.max_cumulative_shift_px, shift_mag)
                            self.pan_zoom_frames_stabilized += 1

        self._prev_gray = gray
        return (round(self.cum_dx, 2), round(self.cum_dy, 2))

    def get_warped_homography(self, base_H: np.ndarray) -> np.ndarray:
        """Returns the dynamically warped homography matrix `base_H @ M_cum`."""
        return np.asarray(base_H, dtype=np.float64) @ self.M_cum

    def project_point(
        self,
        base_H: np.ndarray,
        u: float,
        v: float,
        clamp: bool = True,
        pitch_length: float = PITCH_DIMS.length,
        pitch_width: float = PITCH_DIMS.width,
    ) -> Tuple[float, float]:
        """Projects pixel (u, v) through `get_warped_homography(base_H)` into pitch metres."""
        warped_H = self.get_warped_homography(base_H)
        pt = np.array([[[float(u), float(v)]]], dtype=np.float32)
        out = cv2.perspectiveTransform(pt, warped_H.astype(np.float64)).reshape(2)
        x, y = float(out[0]), float(out[1])
        if clamp:
            x = float(np.clip(x, 0.0, pitch_length))
            y = float(np.clip(y, 0.0, pitch_width))
        return round(x, 2), round(y, 2)

    def compensate_point(self, u: float, v: float) -> Tuple[float, float]:
        """Maps pixel (u, v) back into the shot's anchor frame using `M_cum`."""
        vec = self.M_cum @ np.array([float(u), float(v), 1.0], dtype=np.float64)
        w = vec[2] if abs(vec[2]) > 1e-9 else 1.0
        return (float(vec[0] / w), float(vec[1] / w))

    def get_quality_metrics(self) -> Dict[str, Any]:
        return {
            "pan_zoom_frames_stabilized": int(self.pan_zoom_frames_stabilized),
            "max_cumulative_shift_px": round(float(self.max_cumulative_shift_px), 1),
            "zoom_range": [round(float(self.min_zoom_seen), 3), round(float(self.max_zoom_seen), 3)],
        }
