"""
Jersey Colour Clustering & Team Assignment (Phase 2A).

Extracts upper-torso colour features with HSV green-grass masking and clusters
detected players into 2 teams using K-Means in CIE Lab colour space.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import cv2
import numpy as np
from sklearn.cluster import KMeans


def _bgr_to_lab_vec(bgr: np.ndarray) -> np.ndarray:
    """Converts a 3-element BGR vector (0..255) into OpenCV CIE Lab float32."""
    pixel = np.clip(bgr, 0, 255).astype(np.uint8).reshape(1, 1, 3)
    lab = cv2.cvtColor(pixel, cv2.COLOR_BGR2LAB).reshape(3).astype(np.float32)
    return lab


def _lab_to_rgb_and_hex(lab: Sequence[float]) -> Tuple[List[int], str]:
    """Converts an OpenCV CIE Lab vector [0..255] back to RGB [0..255] and #rrggbb."""
    pixel = np.clip(np.array(lab, dtype=np.float32), 0, 255).astype(np.uint8).reshape(1, 1, 3)
    bgr = cv2.cvtColor(pixel, cv2.COLOR_LAB2BGR).reshape(3)
    r, g, b = int(bgr[2]), int(bgr[1]), int(bgr[0])
    return [r, g, b], f"#{r:02x}{g:02x}{b:02x}"


def extract_torso_lab_color(
    frame_bgr: np.ndarray,
    box_xyxy: Sequence[float],
) -> Optional[np.ndarray]:
    """
    Crops the upper-torso ROI (middle 40% width, top 15%-50% height), masks out
    green pitch pixels in HSV space, and returns the median colour in CIE Lab space.
    """
    if frame_bgr is None or frame_bgr.size == 0:
        return None
    h_img, w_img = frame_bgr.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in box_xyxy]

    bw = x2 - x1
    bh = y2 - y1
    if bw < 4 or bh < 6:
        return None

    rx1 = max(0, min(w_img - 1, int(round(x1 + 0.30 * bw))))
    rx2 = max(rx1 + 1, min(w_img, int(round(x1 + 0.70 * bw))))
    ry1 = max(0, min(h_img - 1, int(round(y1 + 0.15 * bh))))
    ry2 = max(ry1 + 1, min(h_img, int(round(y1 + 0.50 * bh))))

    roi = frame_bgr[ry1:ry2, rx1:rx2]
    if roi.size == 0:
        return None

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    # Mask out standard green turf hue/saturation range
    green_mask = cv2.inRange(
        hsv,
        np.array([32, 45, 35], dtype=np.uint8),
        np.array([86, 255, 255], dtype=np.uint8),
    )
    non_green = roi[green_mask == 0]

    # If nearly all pixels were masked (e.g. bright green goalkeeper/outfield kit), fall back gracefully
    if non_green.shape[0] >= 10:
        pixels_bgr = non_green
    else:
        pixels_bgr = roi.reshape(-1, 3)

    median_bgr = np.median(pixels_bgr, axis=0)
    return _bgr_to_lab_vec(median_bgr)


def cluster_jersey_colors(
    frame_bgr: np.ndarray,
    boxes_xyxy: Sequence[Sequence[float]],
    n_clusters: int = 2,
    max_sample_boxes: int = 12,
) -> List[Dict[str, Any]]:
    """
    Runs K-Means (n_clusters=2, n_init=10, random_state=42) in Lab space on the
    upper-torso colours of detected players in `frame_bgr`.

    Returns cluster dicts containing `cluster_id`, `hex_color`, `rgb`, `lab_center`,
    `sample_count`, and `sample_boxes` (`box_px` and normalized `box_norm`).
    """
    if frame_bgr is None or frame_bgr.size == 0:
        return []
    h_img, w_img = frame_bgr.shape[:2]

    valid_features: List[np.ndarray] = []
    valid_boxes: List[List[float]] = []

    for box in boxes_xyxy:
        feat = extract_torso_lab_color(frame_bgr, box)
        if feat is not None:
            valid_features.append(feat)
            valid_boxes.append([float(v) for v in box])

    if not valid_features:
        return []

    X = np.vstack(valid_features).astype(np.float32)

    if len(valid_features) < n_clusters:
        # Insufficient detections to split into 2 distinct clusters; return honest single cluster
        center = X.mean(axis=0)
        rgb, hex_c = _lab_to_rgb_and_hex(center)
        samples = [
            {
                "box_px": [round(v, 1) for v in b],
                "box_norm": [
                    round(b[0] / w_img, 4),
                    round(b[1] / h_img, 4),
                    round(b[2] / w_img, 4),
                    round(b[3] / h_img, 4),
                ],
            }
            for b in valid_boxes[:max_sample_boxes]
        ]
        return [
            {
                "cluster_id": 0,
                "hex_color": hex_c,
                "rgb": rgb,
                "lab_center": [round(float(c), 2) for c in center],
                "sample_count": len(valid_boxes),
                "sample_boxes": samples,
            }
        ]

    km_init = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
    init_labels = km_init.fit_predict(X)

    # Filter extreme colour outliers (referees / isolated goalkeepers far from both centroids)
    inlier_indices = list(range(len(valid_features)))
    if len(valid_features) >= 5 and n_clusters == 2:
        centers_init = km_init.cluster_centers_
        d_nearest = np.array([
            float(np.linalg.norm(X[i] - centers_init[int(init_labels[i])]))
            for i in range(len(X))
        ], dtype=np.float32)
        med = float(np.median(d_nearest))
        mad = float(np.median(np.abs(d_nearest - med)))
        cutoff = max(28.0, med + 2.5 * max(mad, 4.0))
        kept = [i for i in range(len(X)) if d_nearest[i] <= cutoff]
        if len(kept) >= 4:
            inlier_indices = kept

    if len(inlier_indices) < len(valid_features):
        X_fit = X[inlier_indices]
        fit_boxes = [valid_boxes[i] for i in inlier_indices]
        km = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
        labels = km.fit_predict(X_fit)
    else:
        fit_boxes = valid_boxes
        km = km_init
        labels = init_labels

    # Order clusters deterministically by cluster size desc, then L* brightness
    raw_order = sorted(
        range(n_clusters),
        key=lambda cid: (-int(np.sum(labels == cid)), float(km.cluster_centers_[cid][0])),
    )

    clusters: List[Dict[str, Any]] = []
    for new_cid, orig_cid in enumerate(raw_order):
        idxs = [i for i, lbl in enumerate(labels) if int(lbl) == orig_cid]
        center = km.cluster_centers_[orig_cid]
        rgb, hex_c = _lab_to_rgb_and_hex(center)

        # Sort sample boxes by area desc so best visual examples appear first
        c_boxes = sorted(
            [fit_boxes[i] for i in idxs],
            key=lambda b: (b[2] - b[0]) * (b[3] - b[1]),
            reverse=True,
        )[:max_sample_boxes]

        sample_boxes = [
            {
                "box_px": [round(v, 1) for v in b],
                "box_norm": [
                    round(max(0.0, min(1.0, b[0] / w_img)), 4),
                    round(max(0.0, min(1.0, b[1] / h_img)), 4),
                    round(max(0.0, min(1.0, b[2] / w_img)), 4),
                    round(max(0.0, min(1.0, b[3] / h_img)), 4),
                ],
            }
            for b in c_boxes
        ]

        clusters.append(
            {
                "cluster_id": new_cid,
                "hex_color": hex_c,
                "rgb": rgb,
                "lab_center": [round(float(c), 2) for c in center],
                "sample_count": len(idxs),
                "sample_boxes": sample_boxes,
            }
        )

    return clusters


def resolve_team_lab_centers(
    clusters: Sequence[Dict[str, Any]],
    home_cluster_id: int = 0,
) -> Tuple[Optional[List[float]], Optional[List[float]]]:
    """
    Extracts exact CIE Lab centers for (home, away) from preview clusters.
    Returns (home_lab_center, away_lab_center).
    """
    if not clusters:
        return None, None
    home_cid = int(home_cluster_id)
    home_c = next((c for c in clusters if int(c.get("cluster_id", -1)) == home_cid), None)
    away_c = next((c for c in clusters if int(c.get("cluster_id", -1)) != home_cid), None)
    home_lab = [float(v) for v in home_c["lab_center"]] if home_c and home_c.get("lab_center") else None
    away_lab = [float(v) for v in away_c["lab_center"]] if away_c and away_c.get("lab_center") else None
    return home_lab, away_lab


def assign_track_teams(
    track_torso_features: Dict[int, Union[np.ndarray, Sequence[np.ndarray], Sequence[float]]],
    clusters: Sequence[Dict[str, Any]],
    home_cluster_id: int = 0,
    home_lab_center: Optional[Sequence[float]] = None,
    away_lab_center: Optional[Sequence[float]] = None,
    outlier_lab_threshold: float = 38.0,
    track_median_positions: Optional[Dict[int, Tuple[float, float]]] = None,
    home_defending_side: Optional[str] = None,
) -> Dict[int, Dict[str, Any]]:
    """
    Assigns each `track_id` to 'Home', 'Away', or 'Official' by nearest CIE Lab distance.

    When `home_lab_center` and `away_lab_center` are provided, assignment is locked
    directly to the exact jersey colours selected by the user during preview (never
    re-fitting arbitrary K-Means 0/1 IDs). Otherwise falls back to `clusters`.

    Phase 12 Referee/GK outlier filter:
    When `min(delta_e_home, delta_e_away) > outlier_lab_threshold`:
    - If `track_median_positions` places the track as the deepest player inside a
      penalty box (x <= 18.0 or x >= 87.0, 13.0 <= y <= 55.0), preserve it as that
      box's defending team with `is_goalkeeper=True`.
    - Otherwise tag it as `team='Official'`.

    Accepts either a single Lab 3-vector per track or a sequence of per-frame Lab
    vectors per track (reduced via median for temporal robustness).
    """
    if not track_torso_features:
        return {}

    home_cid = int(home_cluster_id)
    away_cid = 1 - home_cid if home_cid in (0, 1) else 0

    if home_lab_center is not None and away_lab_center is not None:
        centers: List[Tuple[int, np.ndarray]] = [
            (home_cid, np.asarray(home_lab_center, dtype=np.float32)),
            (away_cid, np.asarray(away_lab_center, dtype=np.float32)),
        ]
    elif clusters:
        centers = [
            (int(c["cluster_id"]), np.asarray(c["lab_center"], dtype=np.float32))
            for c in clusters
        ]
    else:
        return {}

    # Precompute deepest track inside each penalty box (used to preserve outlier GKs)
    left_box_candidates: List[Tuple[int, float]] = []
    right_box_candidates: List[Tuple[int, float]] = []
    if track_median_positions:
        for tid_pos, (px, py) in track_median_positions.items():
            if 13.0 <= float(py) <= 55.0:
                if float(px) <= 18.0:
                    left_box_candidates.append((int(tid_pos), float(px)))
                elif float(px) >= 87.0:
                    right_box_candidates.append((int(tid_pos), 105.0 - float(px)))

    deepest_left_tid = min(left_box_candidates, key=lambda item: item[1])[0] if left_box_candidates else None
    deepest_right_tid = min(right_box_candidates, key=lambda item: item[1])[0] if right_box_candidates else None

    left_team = "Home" if home_defending_side != "right" else "Away"
    right_team = "Away" if left_team == "Home" else "Home"

    assignments: Dict[int, Dict[str, Any]] = {}
    for track_id, raw_feat in track_torso_features.items():
        arr = np.asarray(raw_feat, dtype=np.float32)
        if arr.size == 0:
            continue
        if arr.ndim == 2:
            vec = np.median(arr, axis=0)
        else:
            vec = arr.reshape(3)

        dists = [(cid, float(np.linalg.norm(vec - center))) for cid, center in centers]
        dists.sort(key=lambda item: item[1])
        best_cid, d_best = dists[0]

        delta_e_home = next((d for cid, d in dists if cid == home_cid), d_best)
        delta_e_away = next((d for cid, d in dists if cid == away_cid), d_best)

        if len(dists) >= 2:
            d_second = dists[1][1]
            margin = (d_second - d_best) / (d_second + d_best + 1e-6)
            confidence = float(np.clip(0.5 + 0.5 * margin, 0.5, 1.0))
        else:
            confidence = 0.5

        tid_int = int(track_id)
        is_gk = False
        if len(dists) >= 2 and min(delta_e_home, delta_e_away) > float(outlier_lab_threshold):
            if tid_int == deepest_left_tid:
                team_label = left_team
                best_cid = home_cid if team_label == "Home" else away_cid
                is_gk = True
                confidence = 0.7
            elif tid_int == deepest_right_tid:
                team_label = right_team
                best_cid = home_cid if team_label == "Home" else away_cid
                is_gk = True
                confidence = 0.7
            else:
                team_label = "Official"
                best_cid = -1
                confidence = 0.0
        else:
            team_label = "Home" if best_cid == home_cid else "Away"

        assignments[tid_int] = {
            "cluster_id": best_cid,
            "team": team_label,
            "confidence": round(confidence, 3),
            "is_goalkeeper": is_gk,
            "delta_e_home": round(float(delta_e_home), 2),
            "delta_e_away": round(float(delta_e_away), 2),
        }

    return assignments
