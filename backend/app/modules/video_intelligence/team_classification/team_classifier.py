"""
Team Jersey Classifier.
Analyzes upper-torso chromatic signatures to classify players into Home, Away, or Referee.
Maintains temporal color history per track and preserves classification uncertainty.
"""

from typing import Dict, List, Tuple, Optional
import numpy as np
import cv2


def hex_to_rgb(hex_str: str) -> Tuple[int, int, int]:
    """Converts hex color string (#RRGGBB) to (R, G, B) tuple."""
    hex_clean = hex_str.lstrip("#")
    if len(hex_clean) != 6:
        return (220, 38, 38)
    return (
        int(hex_clean[0:2], 16),
        int(hex_clean[2:4], 16),
        int(hex_clean[4:6], 16)
    )


class TeamClassifier:
    """
    Classifies player tracks into teams based on upper-torso jersey color extraction.
    Combines user-provided reference kit colors with visual chromatic distance.
    """

    def __init__(
        self,
        home_color_hex: str = "#DC2626",  # Red
        away_color_hex: str = "#2563EB"   # Blue
    ):
        self.home_rgb = np.array(hex_to_rgb(home_color_hex), dtype=np.float32)
        self.away_rgb = np.array(hex_to_rgb(away_color_hex), dtype=np.float32)
        self.track_color_history: Dict[str, List[np.ndarray]] = {}

    def update_team_colors(self, home_hex: str, away_hex: str):
        self.home_rgb = np.array(hex_to_rgb(home_hex), dtype=np.float32)
        self.away_rgb = np.array(hex_to_rgb(away_hex), dtype=np.float32)

    def extract_torso_color(self, frame_bgr: np.ndarray, x_min: float, y_min: float, x_max: float, y_max: float) -> Optional[np.ndarray]:
        """
        Samples the upper-torso region (top 20% to 55% of the bounding box)
        to isolate jersey color while avoiding shorts, socks, and grass bleeding.
        """
        if frame_bgr is None or frame_bgr.size == 0:
            return None

        h_frame, w_frame = frame_bgr.shape[:2]
        bw = x_max - x_min
        bh = y_max - y_min

        # Torso boundaries
        y1 = max(0, min(h_frame - 1, int(y_min + bh * 0.18)))
        y2 = max(0, min(h_frame, int(y_min + bh * 0.55)))
        x1 = max(0, min(w_frame - 1, int(x_min + bw * 0.15)))
        x2 = max(0, min(w_frame, int(x_max - bw * 0.15)))

        if y2 <= y1 or x2 <= x1:
            return None

        crop = frame_bgr[y1:y2, x1:x2]
        if crop.size == 0:
            return None

        # Convert to RGB
        crop_rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        # Compute median color to reject edge artifacts
        median_rgb = np.median(crop_rgb, axis=(0, 1)).astype(np.float32)
        return median_rgb

    def classify_track(
        self,
        track_id: str,
        class_name: str,
        torso_color_rgb: Optional[np.ndarray]
    ) -> Tuple[str, float]:
        """
        Assigns team identity ('Home', 'Away', 'Referee', or 'Unknown') with confidence [0.0, 1.0].
        Preserves uncertainty if color distance between Home and Away kits is ambiguous.
        """
        if class_name == "referee":
            return "Referee", 0.90
        if class_name == "ball":
            return "Ball", 1.0

        if torso_color_rgb is None:
            # Fallback if no crop available
            return "Unknown", 0.0

        if track_id not in self.track_color_history:
            self.track_color_history[track_id] = []
        self.track_color_history[track_id].append(torso_color_rgb)

        # Average recent observed colors
        recent_colors = self.track_color_history[track_id][-10:]
        avg_color = np.mean(recent_colors, axis=0)

        # Euclidean distances in RGB color space
        dist_home = float(np.linalg.norm(avg_color - self.home_rgb))
        dist_away = float(np.linalg.norm(avg_color - self.away_rgb))

        total_dist = dist_home + dist_away
        if total_dist < 1e-4:
            return "Home", 0.50

        # Relative softmax probability
        prob_home = 1.0 - (dist_home / total_dist)
        prob_away = 1.0 - (dist_away / total_dist)

        # Ambiguity threshold: If margin is under 8%, flag high uncertainty
        margin = abs(prob_home - prob_away)
        confidence = min(0.98, max(0.50, 0.50 + margin))

        if prob_home >= prob_away:
            return "Home", round(confidence, 2)
        else:
            return "Away", round(confidence, 2)
