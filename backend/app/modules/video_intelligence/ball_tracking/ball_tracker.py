"""
Ball Detector and Spatiotemporal Tracker.
Employs temporal frame differencing, circularity filtering, and Kalman prediction.
Distinguishes detected vs predicted vs missing observations with zero data fabrication.
"""

from typing import Optional, Tuple, List, Dict
import numpy as np
import cv2

from app.modules.video_intelligence.video_schemas import EvidenceLevel
from app.modules.video_intelligence.tracking.kalman_tracker import KalmanPlayerTracker


class BallTracker:
    """
    Dedicated ball detection and tracking engine.
    Detects high-contrast moving spherical candidates on the pitch surface.
    """

    def __init__(self, max_missing_frames: int = 15):
        self.max_missing_frames = max_missing_frames
        self.prev_gray: Optional[np.ndarray] = None
        self.kalman: Optional[KalmanPlayerTracker] = None
        self.missing_counter = 0
        self.total_frames = 0
        self.detected_frames = 0
        self.trajectory_history: List[Dict[str, any]] = []

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        frame_idx: int,
        timestamp_s: float
    ) -> Optional[Dict[str, any]]:
        """
        Processes a frame for ball detection and state updates.
        Returns dictionary with ball coordinates, observation type, and confidence,
        or None if ball is completely unobserved/lost.
        """
        self.total_frames += 1
        h, w = frame_bgr.shape[:2]
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)

        detected_pos: Optional[Tuple[float, float, float]] = None

        if self.prev_gray is not None:
            # 1. Frame differencing for high-velocity ball candidate detection
            diff = cv2.absdiff(gray, self.prev_gray)
            _, thresh = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)

            # Mask out non-green areas to only search inside the pitch
            hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
            lower_green = np.array([30, 30, 30], dtype=np.uint8)
            upper_green = np.array([90, 255, 255], dtype=np.uint8)
            pitch_mask = cv2.inRange(hsv, lower_green, upper_green)

            moving_on_pitch = cv2.bitwise_and(thresh, thresh, mask=pitch_mask)

            # Morphological opening to isolate small compact circular components
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            cleaned = cv2.morphologyEx(moving_on_pitch, cv2.MORPH_OPEN, kernel)

            contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            best_candidate = None
            highest_score = 0.0

            for cnt in contours:
                area = cv2.contourArea(cnt)
                # Ball occupies few pixels (typically 3 to 120 pixels depending on resolution)
                if area < 3.0 or area > 200.0:
                    continue

                perimeter = cv2.arcLength(cnt, True)
                if perimeter == 0:
                    continue

                # Circularity: 4 * pi * area / (perimeter^2)
                circularity = (4.0 * np.pi * area) / (perimeter * perimeter)
                if circularity < 0.45:
                    continue

                # Center of mass
                M = cv2.moments(cnt)
                if M["m00"] != 0:
                    cx = float(M["m10"] / M["m00"])
                    cy = float(M["m01"] / M["m00"])

                    # Brightness test: Ball is typically high luminance
                    x_i, y_i = int(round(cx)), int(round(cy))
                    val = float(gray[max(0, min(h-1, y_i)), max(0, min(w-1, x_i))])
                    score = (circularity * 0.5) + (val / 255.0 * 0.5)

                    # Distance penalty from Kalman prediction if tracking is active
                    if self.kalman is not None:
                        pred_x, pred_y = self.kalman.position
                        dist = float(np.hypot(cx - pred_x, cy - pred_y))
                        if dist > 150.0:  # Physical acceleration limit
                            score *= 0.2

                    if score > highest_score and score > 0.40:
                        highest_score = score
                        best_candidate = (cx, cy, score)

            if best_candidate:
                detected_pos = best_candidate

        self.prev_gray = gray

        # Step 2: Kalman state update or coasting
        if detected_pos is not None:
            cx, cy, conf = detected_pos
            if self.kalman is None:
                self.kalman = KalmanPlayerTracker(cx, cy, dt=0.1)
            else:
                self.kalman.predict()
                self.kalman.update(cx, cy)

            self.missing_counter = 0
            self.detected_frames += 1
            obs_type = EvidenceLevel.OBSERVED_VIDEO_DETECTION.value

            res = {
                "frame_idx": frame_idx,
                "timestamp_s": round(timestamp_s, 3),
                "x_pixel": round(cx, 1),
                "y_pixel": round(cy, 1),
                "confidence": round(conf, 3),
                "observation_type": obs_type
            }
            self.trajectory_history.append(res)
            return res

        elif self.kalman is not None and self.missing_counter < self.max_missing_frames:
            # Coasted prediction
            pred_x, pred_y = self.kalman.predict()
            self.missing_counter += 1
            obs_type = EvidenceLevel.PREDICTED_TRACKING_POSITION.value
            decay_conf = max(0.1, 0.60 - (self.missing_counter * 0.04))

            res = {
                "frame_idx": frame_idx,
                "timestamp_s": round(timestamp_s, 3),
                "x_pixel": round(pred_x, 1),
                "y_pixel": round(pred_y, 1),
                "confidence": round(decay_conf, 3),
                "observation_type": obs_type
            }
            self.trajectory_history.append(res)
            return res

        else:
            # Lost / completely missing observation
            self.missing_counter += 1
            return None

    @property
    def detection_quality_score(self) -> float:
        """Percentage of processed frames with valid ball localization."""
        if self.total_frames == 0:
            return 0.0
        return round(self.detected_frames / float(self.total_frames), 3)
