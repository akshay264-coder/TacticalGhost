"""
Video-to-Tracking-to-Mistake Pipeline (Phase 2A).

Orchestrates:
  uploaded -> queued -> tracking -> projecting -> analyzing_mistakes -> ready (or failed)

Detection backends:
1. Primary: Ultralytics YOLOv8 (`yolov8n.pt`, lazy-loaded so unit tests & startup stay fast).
2. Fallback: Lightweight OpenCV chromatic pitch-segmentation detector when YOLO weights
   are unavailable offline (recorded transparently in `status.json["detector_backend"]`).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from app.core.pitch import PITCH_DIMS, compute_kinematics
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer, infer_defending_goal_x
from app.modules.tactical_role_labels import assign_sequence_role_labels
from app.modules.video_ingestion.homography import CameraMotionCompensator, PitchHomographyCalibrator
from app.modules.video_ingestion.team_classifier import (
    assign_track_teams,
    cluster_jersey_colors,
    extract_torso_lab_color,
    resolve_team_lab_centers,
)
from app.modules.video_ingestion.video_store import VideoUploadStore, default_video_store

logger = logging.getLogger(__name__)

# Type alias: returns (player_boxes_xyxy, ball_box_xyxy_or_none)
DetectorFn = Callable[[np.ndarray], Tuple[List[List[float]], Optional[List[float]]]]

MAX_CLIP_WINDOW_S = 45.0
DEFAULT_LONG_CLIP_WINDOW_S = 25.0
MAX_SPRINT_MPS = 9.8
MIN_TRACK_DURATION_S = 0.5
SCENE_CUT_CORREL_THRESHOLD = 0.65
REPLAY_MAX_BBOX_HEIGHT_RATIO = 0.28
MIN_PITCH_TURF_RATIO = 0.20


def compute_pitch_turf_ratio(frame_bgr: np.ndarray) -> float:
    """
    Phase 15B: Fast HSV fraction of pixels matching broadcast-tolerant green turf
    (H in [26, 95], S >= 30, V >= 30). Tolerates older 2005 TV grading while
    rejecting dark intros, studio title cards, white text graphics, and crowd shots.
    """
    if frame_bgr is None or frame_bgr.size == 0:
        return 0.0
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(
        hsv,
        np.array([26, 30, 30], dtype=np.uint8),
        np.array([95, 255, 255], dtype=np.uint8),
    )
    return float(np.count_nonzero(green_mask)) / float(green_mask.size)


def is_live_pitch_frame(
    frame_bgr: np.ndarray,
    min_turf_ratio: float = MIN_PITCH_TURF_RATIO,
) -> bool:
    """Returns True when `frame_bgr` shows enough green pitch turf to be live match footage."""
    return compute_pitch_turf_ratio(frame_bgr) >= float(min_turf_ratio)


def stitch_fragmented_tracks(
    frames_out: List[Dict[str, Any]],
    max_gap_frames: int = 15,
    max_dist_m: float = 2.5,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Phase 12: Deterministic short-gap ID stitching within each continuous `shot_id`.

    Merges strictly non-overlapping same-team ('Home' or 'Away', never 'Official')
    track fragments separated by `1 <= gap <= max_gap_frames` whose projected pitch
    positions (using velocity-extrapolated last position clamped to pitch bounds)
    are within `< max_dist_m`. Handles chained merges (A -> B -> C) cleanly.

    Returns (updated_frames_out, tracks_stitched_count).
    """
    if not frames_out:
        return frames_out, 0

    ordered = sorted(frames_out, key=lambda f: int(f["frame"]))
    # Group frame observations by shot_id -> player_id
    by_shot: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for f in ordered:
        sid = int(f.get("shot_id", 0))
        fnum = int(f["frame"])
        ts = float(f.get("time_s", 0.0))
        shot_map = by_shot.setdefault(sid, {})
        for team_key, team_name in (("home_players", "Home"), ("away_players", "Away")):
            for p in f.get(team_key, []):
                pid = str(p.get("player_id", ""))
                if not pid or pid.startswith("Official") or str(p.get("team", team_name)) == "Official":
                    continue
                px, py = float(p["x"]), float(p["y"])
                vx, vy = float(p.get("vx", 0.0) or 0.0), float(p.get("vy", 0.0) or 0.0)
                rec = shot_map.get(pid)
                if rec is None:
                    shot_map[pid] = {
                        "player_id": pid,
                        "team": team_name,
                        "jersey_number": str(p.get("jersey_number", pid.split("_")[-1])),
                        "first_frame": fnum,
                        "last_frame": fnum,
                        "first_time_s": ts,
                        "last_time_s": ts,
                        "first_xy": (px, py),
                        "last_xy": (px, py),
                        "last_vxy": (vx, vy),
                    }
                else:
                    if fnum < rec["first_frame"]:
                        rec["first_frame"] = fnum
                        rec["first_time_s"] = ts
                        rec["first_xy"] = (px, py)
                    if fnum > rec["last_frame"]:
                        rec["last_frame"] = fnum
                        rec["last_time_s"] = ts
                        rec["last_xy"] = (px, py)
                        rec["last_vxy"] = (vx, vy)

    # Compute greedy closest valid merge pairs per shot_id
    remap_by_shot: Dict[int, Dict[str, str]] = {}
    meta_by_shot: Dict[int, Dict[str, Dict[str, str]]] = {}
    total_merged = 0

    for sid, shot_map in by_shot.items():
        if len(shot_map) < 2:
            continue
        meta_by_shot[sid] = {
            pid: {"team": r["team"], "jersey_number": r["jersey_number"]}
            for pid, r in shot_map.items()
        }
        candidates: List[Tuple[float, int, str, str]] = []
        pids = sorted(shot_map.keys())
        for i, old_id in enumerate(pids):
            old_r = shot_map[old_id]
            for j, new_id in enumerate(pids):
                if i == j:
                    continue
                new_r = shot_map[new_id]
                if old_r["team"] != new_r["team"]:
                    continue
                gap = new_r["first_frame"] - old_r["last_frame"]
                if gap < 1 or gap > int(max_gap_frames):
                    continue
                dt = max(0.0, new_r["first_time_s"] - old_r["last_time_s"])
                # Compare raw last->first distance and velocity-extrapolated distance (pick closer, both clamped)
                raw_dist = float(np.hypot(new_r["first_xy"][0] - old_r["last_xy"][0], new_r["first_xy"][1] - old_r["last_xy"][1]))
                ext_x = float(np.clip(old_r["last_xy"][0] + old_r["last_vxy"][0] * dt, 0.0, PITCH_DIMS.length))
                ext_y = float(np.clip(old_r["last_xy"][1] + old_r["last_vxy"][1] * dt, 0.0, PITCH_DIMS.width))
                ext_dist = float(np.hypot(new_r["first_xy"][0] - ext_x, new_r["first_xy"][1] - ext_y))
                eff_dist = min(raw_dist, ext_dist)
                if eff_dist < float(max_dist_m):
                    candidates.append((eff_dist, gap, old_id, new_id))

        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        has_successor = set()
        has_predecessor = set()
        direct_map: Dict[str, str] = {}

        for _, _, old_id, new_id in candidates:
            if old_id in has_successor or new_id in has_predecessor:
                continue
            direct_map[new_id] = old_id
            has_successor.add(old_id)
            has_predecessor.add(new_id)
            total_merged += 1

        if direct_map:
            # Resolve chained merges (A -> B -> C => both B and C map to A)
            resolved_map: Dict[str, str] = {}
            for src_id in direct_map:
                root = src_id
                seen = {root}
                while root in direct_map and direct_map[root] not in seen:
                    root = direct_map[root]
                    seen.add(root)
                resolved_map[src_id] = root
            remap_by_shot[sid] = resolved_map

    if total_merged == 0:
        return frames_out, 0

    for f in ordered:
        sid = int(f.get("shot_id", 0))
        rmap = remap_by_shot.get(sid)
        if not rmap:
            continue
        meta_map = meta_by_shot.get(sid, {})
        for team_key in ("home_players", "away_players"):
            for p in f.get(team_key, []):
                old_pid = str(p.get("player_id", ""))
                new_pid = rmap.get(old_pid)
                if new_pid:
                    p["player_id"] = new_pid
                    if new_pid in meta_map:
                        p["jersey_number"] = meta_map[new_pid]["jersey_number"]
        for box_key in ("pixel_boxes", "pixel_boxes_norm"):
            bdict = f.get(box_key)
            if isinstance(bdict, dict):
                updated_boxes: Dict[str, Any] = {}
                for old_pid, box_val in bdict.items():
                    mapped_pid = rmap.get(str(old_pid), str(old_pid))
                    if mapped_pid not in updated_boxes:
                        updated_boxes[mapped_pid] = box_val
                f[box_key] = updated_boxes

    return ordered, total_merged


def compute_hsv_hist(frame_bgr: np.ndarray) -> np.ndarray:
    """Computes a normalized HSV histogram (H, S) for fast scene-cut correlation."""
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [30, 32], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist


def is_scene_cut(
    prev_hist: Optional[np.ndarray],
    curr_hist: np.ndarray,
    threshold: float = SCENE_CUT_CORREL_THRESHOLD,
) -> bool:
    """Detects a camera cut when frame-to-frame HSV histogram correlation drops below `threshold`."""
    if prev_hist is None:
        return False
    corr = float(cv2.compareHist(prev_hist, curr_hist, cv2.HISTCMP_CORREL))
    return corr < threshold


def isolate_goal_shot_frames(
    frames: List[Dict[str, Any]],
    goal_frame: Optional[int] = None,
    max_lookback_s: float = 12.0,
) -> List[Dict[str, Any]]:
    """
    Returns only frames belonging to the continuous camera shot (`shot_id`)
    containing `goal_frame` (or the final frame if omitted), capped at `max_lookback_s`
    prior to the goal moment so earlier replays/angles are never mixed.
    """
    if not frames:
        return []
    ordered = sorted(frames, key=lambda f: int(f["frame"]))
    target_f = (
        min(ordered, key=lambda f: abs(int(f["frame"]) - int(goal_frame)))
        if goal_frame is not None
        else ordered[-1]
    )
    target_shot_id = target_f.get("shot_id", 0)
    target_time_s = float(target_f.get("time_s", 0.0))

    same_shot = [
        f for f in ordered
        if f.get("shot_id", 0) == target_shot_id
        and float(f.get("time_s", 0.0)) >= (target_time_s - max_lookback_s)
    ]
    return same_shot if same_shot else ordered


def resolve_clip_window(
    duration_s: float,
    start_time_s: Optional[float] = None,
    end_time_s: Optional[float] = None,
    max_window_s: float = MAX_CLIP_WINDOW_S,
) -> Tuple[float, float]:
    """
    Normalizes and validates a clip processing window [start_time_s, end_time_s].
    Defaults clips > 45s to [0, 25s] when no end_time_s is given, and enforces max 45s window.
    """
    dur = max(0.0, float(duration_s))
    start = 0.0 if start_time_s is None else max(0.0, min(dur, float(start_time_s)))
    if end_time_s is None:
        if dur > max_window_s:
            end = min(dur, start + DEFAULT_LONG_CLIP_WINDOW_S)
        else:
            end = dur
    else:
        end = max(0.0, min(dur, float(end_time_s)))

    if dur > 0 and end <= start:
        raise ValueError(f"end_time_s ({end:.2f}s) must be greater than start_time_s ({start:.2f}s).")
    if (end - start) > (max_window_s + 1e-6):
        raise ValueError(f"Clip window ({end - start:.1f}s) exceeds maximum allowed length of {max_window_s:.0f}s.")
    return round(start, 3), round(end, 3)


def is_foot_on_turf(
    frame_bgr: np.ndarray,
    box_xyxy: Sequence[float],
    min_green_ratio: float = 0.25,
) -> bool:
    """
    Checks whether a detected person's foot-point neighborhood (bottom 15% of box
    plus a small strip below) lies on green pitch turf in HSV space.
    Eliminates LED ad boards, crowd, and touchline staff.
    """
    if frame_bgr is None or frame_bgr.size == 0:
        return False
    h_img, w_img = frame_bgr.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in box_xyxy]
    bh = max(1.0, y2 - y1)
    bw = max(1.0, x2 - x1)

    pad_x = bw * 0.15
    rx1 = max(0, min(w_img - 1, int(round(x1 - pad_x))))
    rx2 = max(rx1 + 1, min(w_img, int(round(x2 + pad_x))))
    ry1 = max(0, min(h_img - 1, int(round(y2 - 0.15 * bh))))
    ry2 = max(ry1 + 1, min(h_img, int(round(y2 + max(6.0, 0.12 * bh)))))

    roi = frame_bgr[ry1:ry2, rx1:rx2]
    if roi.size == 0:
        return False

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(
        hsv,
        np.array([30, 38, 32], dtype=np.uint8),
        np.array([88, 255, 255], dtype=np.uint8),
    )
    ratio = float(np.count_nonzero(green_mask)) / float(green_mask.size)
    return ratio >= min_green_ratio


def filter_non_turf_boxes(
    frame_bgr: np.ndarray,
    boxes_xyxy: Sequence[Sequence[float]],
    min_green_ratio: float = 0.25,
) -> List[List[float]]:
    """Retains only bounding boxes whose foot-point neighborhood touches green turf."""
    return [
        [float(v) for v in box]
        for box in boxes_xyxy
        if is_foot_on_turf(frame_bgr, box, min_green_ratio=min_green_ratio)
    ]


def _detect_with_opencv_chromatic(frame_bgr: np.ndarray) -> Tuple[List[List[float]], Optional[List[float]]]:
    """
    Lightweight native OpenCV foreground-on-turf detector for offline/test fallback.
    Finds non-green connected silhouettes inside the pitch area.
    """
    h, w = frame_bgr.shape[:2]
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(
        hsv,
        np.array([32, 40, 35], dtype=np.uint8),
        np.array([86, 255, 255], dtype=np.uint8),
    )
    fg = cv2.bitwise_not(green_mask)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel, iterations=1)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel, iterations=1)

    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    player_boxes: List[List[float]] = []
    ball_candidates: List[Tuple[float, List[float]]] = []

    frame_area = float(w * h)
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 12 or area > frame_area * 0.08:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        aspect = bh / max(float(bw), 1.0)
        # Skip border clutter touching image edges across huge width
        if bw > w * 0.25 or bh > h * 0.45:
            continue
        if bh >= 14 and 0.6 <= aspect <= 4.5 and area >= 60:
            player_boxes.append([float(x), float(y), float(x + bw), float(y + bh)])
        elif 10 <= area <= 260 and 0.6 <= aspect <= 1.6:
            perim = cv2.arcLength(cnt, True)
            circ = (4.0 * np.pi * area / (perim * perim)) if perim > 0 else 0.0
            if circ >= 0.55:
                ball_candidates.append((circ, [float(x), float(y), float(x + bw), float(y + bh)]))

    ball_box = max(ball_candidates, key=lambda c: c[0])[1] if ball_candidates else None
    player_boxes = filter_non_turf_boxes(frame_bgr, player_boxes)
    return player_boxes, ball_box


ALLOWED_YOLO_MODELS = frozenset({"yolov8n.pt", "yolov8s.pt"})


def validate_yolo_model(model_name: Optional[str]) -> str:
    """Strictly allowlists YOLO weight filenames to prevent arbitrary path loading."""
    name = (model_name or "yolov8n.pt").strip()
    if name not in ALLOWED_YOLO_MODELS:
        raise ValueError(
            f"Unsupported yolo_model {name!r}. Allowed: {sorted(ALLOWED_YOLO_MODELS)}"
        )
    return name


def detect_ball_in_kalman_roi(
    frame_bgr: np.ndarray,
    predicted_px: Tuple[float, float],
    radius_px: int = 48,
    exclude_boxes: Optional[Sequence[Sequence[float]]] = None,
) -> Optional[List[float]]:
    """
    Lightweight wide-angle ball recovery fallback (Phase 10B).
    Searches a small ROI around a Kalman-predicted pixel coordinate for a bright,
    compact circular contour on green turf (masking out detected player boxes).
    """
    if frame_bgr is None or frame_bgr.size == 0:
        return None
    h_img, w_img = frame_bgr.shape[:2]
    px, py = float(predicted_px[0]), float(predicted_px[1])
    if np.isnan(px) or np.isnan(py):
        return None
    r = int(max(12, radius_px))
    x1 = max(0, int(round(px - r)))
    y1 = max(0, int(round(py - r)))
    x2 = min(w_img, int(round(px + r)))
    y2 = min(h_img, int(round(py + r)))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None

    roi = frame_bgr[y1:y2, x1:x2]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    # High-brightness low-saturation white/light-yellow ball mask
    bright_mask = cv2.inRange(
        hsv,
        np.array([0, 0, 195], dtype=np.uint8),
        np.array([180, 95, 255], dtype=np.uint8),
    )
    # Mask out player boxes so socks/shirts aren't mistaken for the ball
    if exclude_boxes:
        for box in exclude_boxes:
            if len(box) < 4:
                continue
            bx1 = max(0, int(round(float(box[0]) - x1)))
            by1 = max(0, int(round(float(box[1]) - y1)))
            bx2 = min(x2 - x1, int(round(float(box[2]) - x1)))
            by2 = min(y2 - y1, int(round(float(box[3]) - y1)))
            if bx2 > bx1 and by2 > by1:
                bright_mask[by1:by2, bx1:bx2] = 0

    cnts, _ = cv2.findContours(bright_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best: Optional[Tuple[float, List[float]]] = None
    for c in cnts:
        area = cv2.contourArea(c)
        if area < 8 or area > 380:
            continue
        perim = cv2.arcLength(c, True)
        if perim <= 0:
            continue
        circ = 4.0 * np.pi * area / (perim * perim)
        if circ < 0.55:
            continue
        rx, ry, bw, bh = cv2.boundingRect(c)
        aspect = bh / max(float(bw), 1.0)
        if not (0.55 <= aspect <= 1.75):
            continue
        # Score combines circularity & proximity to Kalman prediction
        cx = x1 + rx + bw / 2.0
        cy = y1 + ry + bh / 2.0
        dist = float(np.hypot(cx - px, cy - py))
        if dist > r * 1.1:
            continue
        score = circ - 0.008 * dist
        if best is None or score > best[0]:
            best = (score, [float(x1 + rx), float(y1 + ry), float(x1 + rx + bw), float(y1 + ry + bh)])

    return best[1] if best else None


def _build_yolo_detector(model_name: str = "yolov8n.pt") -> Tuple[Optional[DetectorFn], str]:
    """
    Lazy-loads allowlisted Ultralytics YOLO detector (`yolov8n.pt` or `yolov8s.pt`).
    Uses lower base conf=0.12 so small wide-angle balls (class 32) survive,
    while gating person detections (class 0) at conf >= 0.25.
    """
    safe_name = validate_yolo_model(model_name)
    try:
        from ultralytics import YOLO  # type: ignore

        model = YOLO(safe_name)

        def _detect(frame_bgr: np.ndarray) -> Tuple[List[List[float]], Optional[List[float]]]:
            results = model.predict(frame_bgr, classes=[0, 32], conf=0.12, verbose=False)
            players: List[List[float]] = []
            best_ball: Optional[Tuple[float, List[float]]] = None
            if not results:
                return players, None
            boxes = results[0].boxes
            if boxes is None:
                return players, None
            for box in boxes:
                cls_id = int(box.cls[0].item())
                conf = float(box.conf[0].item())
                xyxy = [float(v) for v in box.xyxy[0].tolist()]
                if cls_id == 0 and conf >= 0.25:  # person gated at 0.25
                    players.append(xyxy)
                elif cls_id == 32 and conf >= 0.12:  # small/blurred sports ball down to 0.12
                    if best_ball is None or conf > best_ball[0]:
                        best_ball = (conf, xyxy)
            players = filter_non_turf_boxes(frame_bgr, players)
            return players, (best_ball[1] if best_ball else None)

        return _detect, f"ultralytics:{safe_name}"
    except Exception as exc:
        logger.warning("YOLO detector unavailable (%s); falling back to OpenCV chromatic detector.", exc)
        return None, "opencv_chromatic_fallback"


def detect_players_in_frame(
    frame_bgr: np.ndarray,
    use_yolo: bool = True,
    detector_fn: Optional[DetectorFn] = None,
    yolo_model: str = "yolov8n.pt",
) -> Tuple[List[List[float]], Optional[List[float]], str]:
    """Runs player & ball detection on a single BGR frame."""
    if detector_fn is not None:
        players, ball = detector_fn(frame_bgr)
        return players, ball, "custom"
    if use_yolo:
        yolo_fn, backend_name = _build_yolo_detector(model_name=yolo_model)
        if yolo_fn is not None:
            players, ball = yolo_fn(frame_bgr)
            return players, ball, backend_name
    players, ball = _detect_with_opencv_chromatic(frame_bgr)
    return players, ball, "opencv_chromatic"


def extract_video_metadata_and_preview(
    source_path: str,
    preview_path: str,
    use_yolo: bool = True,
    detector_fn: Optional[DetectorFn] = None,
    yolo_model: str = "yolov8n.pt",
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    """
    Reads container metadata, picks a representative frame, saves `preview.jpg`,
    and computes 2 auto-detected jersey colour clusters via K-Means in Lab space.
    """
    cap = cv2.VideoCapture(source_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {source_path}")

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 0 or np.isnan(fps):
            fps = 25.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration_s = round(total_frames / fps, 2) if total_frames > 0 else 0.0

        # Sample every ~1s across the first 45s (or full clip if shorter) to find first live pitch frame
        scan_limit_s = min(duration_s, 45.0) if duration_s > 0 else 45.0
        step_frames = max(1, int(round(fps * 1.0)))
        end_scan_idx = int(round(scan_limit_s * fps)) if total_frames > 0 else step_frames * 45
        if total_frames > 0:
            end_scan_idx = min(total_frames - 1, end_scan_idx)

        best_frame = None
        best_boxes: List[List[float]] = []
        best_idx = 0
        first_pitch_timestamp_s: Optional[float] = None
        first_pitch_idx: Optional[int] = None
        backend_used = "custom" if detector_fn is not None else "opencv_chromatic"

        active_detector = detector_fn
        if active_detector is None and use_yolo:
            yolo_fn, backend_name = _build_yolo_detector(model_name=yolo_model)
            if yolo_fn is not None:
                active_detector = yolo_fn
                backend_used = backend_name

        # Locate first live pitch frame (skipping intro cards / dark fades / logos)
        live_candidate_idxs: List[int] = []
        for idx in range(0, max(1, end_scan_idx + 1), step_frames):
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            if is_live_pitch_frame(frame):
                if first_pitch_idx is None:
                    first_pitch_idx = idx
                    first_pitch_timestamp_s = round(idx / fps, 2)
                live_candidate_idxs.append(idx)
                if len(live_candidate_idxs) >= 4:
                    break

        # Sample up to 3 candidate live-pitch frames (or fallback ratios if no green turf found)
        if live_candidate_idxs:
            candidates = sorted({live_candidate_idxs[0], live_candidate_idxs[len(live_candidate_idxs) // 2], live_candidate_idxs[-1]})
        else:
            candidates = (
                sorted({max(0, int(total_frames * r)) for r in (0.15, 0.45, 0.70)})
                if total_frames > 3
                else [0]
            )

        for idx in candidates:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            boxes, _, used = detect_players_in_frame(frame, use_yolo=False, detector_fn=active_detector)
            if active_detector is None:
                backend_used = used
            if best_frame is None or len(boxes) > len(best_boxes):
                best_frame = frame
                best_boxes = boxes
                best_idx = idx
                if width == 0 or height == 0:
                    height, width = frame.shape[:2]

        if best_frame is None:
            raise ValueError("No readable video frames found in uploaded file.")

        cv2.imwrite(preview_path, best_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        clusters = cluster_jersey_colors(best_frame, best_boxes, n_clusters=2)
    finally:
        cap.release()

    video_meta = {
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "total_frames": total_frames,
        "duration_s": duration_s,
        "preview_frame_index": best_idx,
        "preview_detections_count": len(best_boxes),
        "first_pitch_timestamp_s": first_pitch_timestamp_s,
    }
    return video_meta, clusters, backend_used


def refresh_preview_window(
    source_path: str,
    preview_path: str,
    start_time_s: float = 0.0,
    end_time_s: Optional[float] = None,
    preview_time_s: Optional[float] = None,
    use_yolo: bool = True,
    detector_fn: Optional[DetectorFn] = None,
    yolo_model: str = "yolov8n.pt",
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str, Dict[str, float]]:
    """
    Seeks to `preview_time_s` (or midpoint of [start_time_s, end_time_s]), overwrites
    `preview.jpg`, runs player detection + 2-team jersey colour clustering, and returns
    (video_meta, clusters, detector_backend, clip_window).
    """
    cap = cv2.VideoCapture(source_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {source_path}")

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 0 or np.isnan(fps):
            fps = 25.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration_s = round(total_frames / fps, 2) if total_frames > 0 else 0.0

        win_start, win_end = resolve_clip_window(duration_s, start_time_s, end_time_s)
        target_t = float(preview_time_s) if preview_time_s is not None else (win_start + win_end) / 2.0
        target_t = max(win_start, min(win_end, target_t))
        target_idx = max(0, min(max(0, total_frames - 1), int(round(target_t * fps)))) if total_frames > 0 else 0

        cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
            target_idx = 0
        if not ok or frame is None:
            raise ValueError("Could not decode preview frame from selected window.")

        if width == 0 or height == 0:
            height, width = frame.shape[:2]

        boxes, _, backend_used = detect_players_in_frame(frame, use_yolo=use_yolo, detector_fn=detector_fn, yolo_model=yolo_model)
        cv2.imwrite(preview_path, frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        clusters = cluster_jersey_colors(frame, boxes, n_clusters=2)
    finally:
        cap.release()

    video_meta = {
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "total_frames": total_frames,
        "duration_s": duration_s,
        "preview_frame_index": target_idx,
        "preview_detections_count": len(boxes),
    }
    clip_window = {"start_time_s": win_start, "end_time_s": win_end}
    return video_meta, clusters, backend_used, clip_window


class BallKalmanTracker:
    """
    Constant-velocity 4-state [x, y, vx, vy] Kalman filter for ball tracking
    in metric pitch coordinates (Phase 10).

    Smooths observed ball coordinates and bridges short occlusion/blur dropouts
    up to `max_dropout_frames` frames, marking bridged outputs with `interpolated=True`.
    """

    def __init__(
        self,
        fps: float = 10.0,
        max_dropout_frames: int = 15,
        process_noise: float = 1.2,
        measurement_noise: float = 0.4,
    ):
        self.dt = 1.0 / max(float(fps), 1.0)
        self.max_dropout_frames = int(max(1, max_dropout_frames))
        self._initialized = False
        self._missed = 0
        self._process_noise = float(process_noise)
        self._measurement_noise = float(measurement_noise)
        self._kf = self._create_filter()

    def _create_filter(self) -> cv2.KalmanFilter:
        kf = cv2.KalmanFilter(4, 2)
        dt = self.dt
        kf.transitionMatrix = np.array(
            [
                [1, 0, dt, 0],
                [0, 1, 0, dt],
                [0, 0, 1, 0],
                [0, 0, 0, 1],
            ],
            dtype=np.float32,
        )
        kf.measurementMatrix = np.array(
            [
                [1, 0, 0, 0],
                [0, 1, 0, 0],
            ],
            dtype=np.float32,
        )
        kf.processNoiseCov = np.eye(4, dtype=np.float32) * self._process_noise
        kf.measurementNoiseCov = np.eye(2, dtype=np.float32) * self._measurement_noise
        kf.errorCovPost = np.eye(4, dtype=np.float32)
        return kf

    def reset(self) -> None:
        self._initialized = False
        self._missed = 0
        self._kf = self._create_filter()

    def step(
        self,
        measured_x: Optional[float],
        measured_y: Optional[float],
    ) -> Tuple[Optional[float], Optional[float], float, float, bool]:
        """
        Returns (x, y, vx, vy, ball_interpolated).
        """
        has_meas = measured_x is not None and measured_y is not None
        if has_meas:
            mx = float(measured_x)
            my = float(measured_y)
            if not self._initialized:
                self._kf.statePost = np.array([[mx], [my], [0.0], [0.0]], dtype=np.float32)
                self._initialized = True
                self._missed = 0
                return round(mx, 2), round(my, 2), 0.0, 0.0, False
            pred = self._kf.predict()
            meas = np.array([[mx], [my]], dtype=np.float32)
            est = self._kf.correct(meas)
            self._missed = 0
            ex = float(np.clip(est[0, 0], 0.0, PITCH_DIMS.length))
            ey = float(np.clip(est[1, 0], 0.0, PITCH_DIMS.width))
            vx = float(est[2, 0]) if abs(float(est[2, 0])) < 35.0 else float(pred[2, 0])
            vy = float(est[3, 0]) if abs(float(est[3, 0])) < 35.0 else float(pred[3, 0])
            return round(ex, 2), round(ey, 2), round(vx, 2), round(vy, 2), False

        # Missing measurement: bridge short dropouts via constant-velocity prediction
        if not self._initialized:
            return None, None, 0.0, 0.0, False
        self._missed += 1
        if self._missed > self.max_dropout_frames:
            return None, None, 0.0, 0.0, False
        pred = self._kf.predict()
        px = float(np.clip(pred[0, 0], 0.0, PITCH_DIMS.length))
        py = float(np.clip(pred[1, 0], 0.0, PITCH_DIMS.width))
        vx = float(pred[2, 0])
        vy = float(pred[3, 0])
        return round(px, 2), round(py, 2), round(vx, 2), round(vy, 2), True

    def update(
        self,
        measured_x: Optional[float],
        measured_y: Optional[float],
    ) -> Tuple[Optional[float], Optional[float], float, float, bool]:
        """Alias for `step(...)` for clarity when feeding ROI-recovered detections."""
        return self.step(measured_x, measured_y)


class _SimpleTrackAssociation:
    """Lightweight Hungarian IoU + foot-point distance tracker with consistent integer IDs."""

    def __init__(self, max_distance_px: float = 95.0, max_missed: int = 8):
        self.max_distance_px = max_distance_px
        self.max_missed = max_missed
        self._next_id = 1
        self._tracks: Dict[int, Dict[str, Any]] = {}

    @staticmethod
    def _foot(box: Sequence[float]) -> Tuple[float, float]:
        return ((box[0] + box[2]) / 2.0, box[3])

    @staticmethod
    def _iou(a: Sequence[float], b: Sequence[float]) -> float:
        x1 = max(a[0], b[0])
        y1 = max(a[1], b[1])
        x2 = min(a[2], b[2])
        y2 = min(a[3], b[3])
        inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
        area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
        union = area_a + area_b - inter
        return inter / union if union > 0 else 0.0

    def update(self, detections: List[List[float]]) -> List[Tuple[int, List[float]]]:
        active_ids = list(self._tracks.keys())
        matched_tracks = set()
        matched_dets = set()
        output: List[Tuple[int, List[float]]] = []

        if active_ids and detections:
            cost = np.full((len(active_ids), len(detections)), 1e6, dtype=np.float32)
            for ti, tid in enumerate(active_ids):
                tbox = self._tracks[tid]["box"]
                tfx, tfy = self._foot(tbox)
                for di, dbox in enumerate(detections):
                    dfx, dfy = self._foot(dbox)
                    dist = float(np.hypot(dfx - tfx, dfy - tfy))
                    if dist > self.max_distance_px:
                        continue
                    iou = self._iou(tbox, dbox)
                    cost[ti, di] = 0.6 * (dist / self.max_distance_px) + 0.4 * (1.0 - iou)

            row_ind, col_ind = linear_sum_assignment(cost)
            for r, c in zip(row_ind, col_ind):
                if cost[r, c] >= 1e5:
                    continue
                tid = active_ids[r]
                dbox = detections[c]
                self._tracks[tid] = {"box": dbox, "missed": 0}
                matched_tracks.add(tid)
                matched_dets.add(c)
                output.append((tid, dbox))

        # Age unmatched tracks
        for tid in list(self._tracks.keys()):
            if tid not in matched_tracks:
                self._tracks[tid]["missed"] += 1
                if self._tracks[tid]["missed"] > self.max_missed:
                    del self._tracks[tid]

        # Spawn new tracks for unmatched detections
        for di, dbox in enumerate(detections):
            if di not in matched_dets:
                tid = self._next_id
                self._next_id += 1
                self._tracks[tid] = {"box": dbox, "missed": 0}
                output.append((tid, dbox))

        return output


def _fmt_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    return f"{total // 60:02d}:{total % 60:02d}"


def scan_team_defending_moments(
    source_path: str,
    home_lab_center: Sequence[float],
    away_lab_center: Sequence[float],
    home_cluster_id: int = 0,
    sample_fps: float = 0.5,
    max_moments: int = 6,
    min_segment_s: float = 4.0,
    use_yolo: bool = True,
    detector_fn: Optional[DetectorFn] = None,
    yolo_model: str = "yolov8n.pt",
    return_meta: bool = False,
) -> Any:
    """
    Scans a multi-minute clip at low fps (default 0.5 fps = every 2s), splits
    continuous camera shots via HSV histogram correlation, rejects close-up
    slow-motion replays (`median_bbox_height_ratio > 0.28`), and scores each
    segment by how deeply the *selected Home Team* (locked via exact Lab centres)
    is pinned defending inside its own third.

    Returns up to `max_moments` ranked candidate conceded/defending moments.
    When `return_meta=True`, returns `(moments, {"replay_filter_fallback": bool})`.
    """
    cap = cv2.VideoCapture(source_path)
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {source_path}")

    home_lab = np.asarray(home_lab_center, dtype=np.float32).reshape(3)
    away_lab = np.asarray(away_lab_center, dtype=np.float32).reshape(3)

    active_detector = detector_fn
    if active_detector is None and use_yolo:
        yolo_fn, _ = _build_yolo_detector(model_name=yolo_model)
        if yolo_fn is not None:
            active_detector = yolo_fn

    samples: List[Dict[str, Any]] = []
    try:
        native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if native_fps <= 0 or np.isnan(native_fps):
            native_fps = 25.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        step = max(1, int(round(native_fps / max(0.2, float(sample_fps)))))

        prev_hist: Optional[np.ndarray] = None
        shot_id = 0
        frame_idx = 0

        while True:
            if total_frames > 0 and frame_idx >= total_frames:
                break
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break

            # Phase 15B: Skip intros, logos, title cards, dark fades & crowd-only frames
            if not is_live_pitch_frame(frame):
                frame_idx += step
                continue

            curr_hist = compute_hsv_hist(frame)
            if is_scene_cut(prev_hist, curr_hist, threshold=SCENE_CUT_CORREL_THRESHOLD):
                shot_id += 1
            prev_hist = curr_hist

            boxes, _, _ = detect_players_in_frame(
                frame, use_yolo=False, detector_fn=active_detector
            )
            home_xs: List[float] = []
            away_xs: List[float] = []
            bbox_h_ratios: List[float] = []
            if boxes:
                feats: Dict[int, np.ndarray] = {}
                box_map: Dict[int, List[float]] = {}
                for bi, b in enumerate(boxes):
                    bh = max(0.0, float(b[3]) - float(b[1]))
                    bbox_h_ratios.append(bh / max(float(height), 1.0))
                    feat = extract_torso_lab_color(frame, b)
                    if feat is not None:
                        feats[bi] = feat
                        box_map[bi] = b
                assigned = assign_track_teams(
                    track_torso_features=feats,
                    clusters=[],
                    home_cluster_id=int(home_cluster_id),
                    home_lab_center=home_lab,
                    away_lab_center=away_lab,
                )
                for bi, info in assigned.items():
                    if info["team"] == "Official":
                        continue
                    b = box_map[bi]
                    cx_norm = max(0.0, min(1.0, ((b[0] + b[2]) / 2.0) / max(float(width), 1.0)))
                    if info["team"] == "Home":
                        home_xs.append(cx_norm)
                    else:
                        away_xs.append(cx_norm)

            samples.append(
                {
                    "frame": frame_idx,
                    "time_s": round(frame_idx / native_fps, 2),
                    "shot_id": shot_id,
                    "home_xs": home_xs,
                    "away_xs": away_xs,
                    "bbox_h_ratios": bbox_h_ratios,
                }
            )
            frame_idx += step
    finally:
        cap.release()

    if not samples:
        return ([], {"replay_filter_fallback": False}) if return_meta else []

    # Group contiguous samples by shot_id
    segments: List[List[Dict[str, Any]]] = []
    current_seg: List[Dict[str, Any]] = []
    for s in samples:
        if not current_seg or s["shot_id"] == current_seg[-1]["shot_id"]:
            current_seg.append(s)
        else:
            segments.append(current_seg)
            current_seg = [s]
    if current_seg:
        segments.append(current_seg)

    sample_period_s = 1.0 / max(0.2, float(sample_fps))
    candidate_entries: List[Tuple[float, Dict[str, Any]]] = []

    for seg_idx, seg in enumerate(segments):
        seg_start = float(seg[0]["time_s"])
        seg_end = float(seg[-1]["time_s"]) + sample_period_s
        duration_s = seg_end - seg_start
        if duration_s < float(min_segment_s):
            continue

        all_home_xs = [x for s in seg for x in s["home_xs"]]
        all_away_xs = [x for s in seg for x in s["away_xs"]]
        if len(all_home_xs) < 2 or len(all_away_xs) < 1:
            continue

        all_ratios = [r for s in seg for r in s.get("bbox_h_ratios", [])]
        seg_med_h_ratio = float(np.median(all_ratios)) if all_ratios else 0.0

        home_mean_x = float(np.mean(all_home_xs))
        away_mean_x = float(np.mean(all_away_xs))

        # Infer which side Home is defending based on horizontal team ordering
        if home_mean_x <= away_mean_x:
            inferred_side = "left"
            home_def_third = sum(1 for x in all_home_xs if x <= 0.38) / max(len(all_home_xs), 1)
            away_in_box_half = sum(1 for x in all_away_xs if x <= 0.45) / max(len(all_away_xs), 1)
            home_pin_depth = max(0.0, min(1.0, (0.50 - home_mean_x) / 0.35))
            attacking_penalty = max(0.0, (home_mean_x - 0.50) * 1.4)
        else:
            inferred_side = "right"
            home_def_third = sum(1 for x in all_home_xs if x >= 0.62) / max(len(all_home_xs), 1)
            away_in_box_half = sum(1 for x in all_away_xs if x >= 0.55) / max(len(all_away_xs), 1)
            home_pin_depth = max(0.0, min(1.0, (home_mean_x - 0.50) / 0.35))
            attacking_penalty = max(0.0, (0.50 - home_mean_x) * 1.4)

        # Require Home to actually be pinned on the defending side (not midfield possession)
        if inferred_side == "left" and home_mean_x > 0.52:
            continue
        if inferred_side == "right" and home_mean_x < 0.48:
            continue

        avg_home_count = len(all_home_xs) / max(len(seg), 1)
        density_factor = min(1.0, avg_home_count / 4.0)

        raw_score = (
            0.40 * home_pin_depth
            + 0.30 * home_def_third
            + 0.20 * away_in_box_half
            + 0.10 * density_factor
            - attacking_penalty
        )
        pressure_score = round(max(0.0, min(100.0, raw_score * 100.0)), 1)

        # Peak-pressure sample suggests the goal moment inside a <=25s window
        best_sample = seg[-1]
        best_sample_pressure = -1.0
        for s in seg:
            if not s["home_xs"]:
                continue
            hm = float(np.mean(s["home_xs"]))
            sp = (1.0 - hm) if inferred_side == "left" else hm
            if sp > best_sample_pressure:
                best_sample_pressure = sp
                best_sample = s

        win_end = round(min(seg_end, float(best_sample["time_s"]) + 2.0), 1)
        win_start = round(max(seg_start, win_end - 22.0), 1)
        if win_end <= win_start:
            win_start = round(seg_start, 1)
            win_end = round(min(seg_end, seg_start + 15.0), 1)
        suggested_goal = round(max(win_start, min(win_end, float(best_sample["time_s"]))), 1)

        threat_word = "high box threat" if pressure_score >= 65 else "defending deep" if pressure_score >= 40 else "low block check"
        candidate_entries.append(
            (
                seg_med_h_ratio,
                {
                    "moment_id": f"mom_{seg_idx + 1}_{int(win_start)}",
                    "start_time_s": win_start,
                    "end_time_s": win_end,
                    "suggested_goal_time_s": suggested_goal,
                    "timestamp_range_label": f"{_fmt_mmss(win_start)} – {_fmt_mmss(win_end)}",
                    "inferred_home_defending_side": inferred_side,
                    "pressure_score": pressure_score,
                    "median_bbox_height_ratio": round(seg_med_h_ratio, 3),
                    "label": f"Home pinned on {inferred_side} — {threat_word}",
                },
            )
        )

    wide_entries = [m for ratio, m in candidate_entries if ratio <= REPLAY_MAX_BBOX_HEIGHT_RATIO]
    replay_filter_fallback = False
    if wide_entries:
        moments = sorted(wide_entries, key=lambda m: m["pressure_score"], reverse=True)[:max_moments]
    elif candidate_entries:
        # Edge-case safeguard: all segments zoomed past 0.28 -> fall back to lowest height ratio
        replay_filter_fallback = True
        candidate_entries.sort(key=lambda item: (item[0], -item[1]["pressure_score"]))
        moments = [m for _, m in candidate_entries[:max_moments]]
    else:
        moments = []

    if return_meta:
        return moments, {"replay_filter_fallback": replay_filter_fallback}
    return moments


class VideoTrackerPipeline:
    """Runs tracking, team classification, homography projection, and GoalConcededMistakeAnalyzer."""

    def __init__(
        self,
        store: Optional[VideoUploadStore] = None,
        mistake_analyzer: Optional[GoalConcededMistakeAnalyzer] = None,
        analytics_db: Optional[Any] = None,
    ):
        self.store = store or default_video_store
        self.mistake_analyzer = mistake_analyzer or GoalConcededMistakeAnalyzer()
        self.analytics_db = analytics_db

    def run_job(
        self,
        job_id: str,
        home_cluster_id: int = 0,
        defending_team: str = "Home",
        home_defending_side: Optional[str] = None,
        goal_timestamp_s: Optional[float] = None,
        start_time_s: Optional[float] = None,
        end_time_s: Optional[float] = None,
        calibration_points: Optional[Dict[str, Any]] = None,
        sample_fps: Optional[float] = 10.0,
        use_yolo: bool = True,
        detector_fn: Optional[DetectorFn] = None,
        analysis_run_id: Optional[str] = None,
        home_lab_center: Optional[Sequence[float]] = None,
        away_lab_center: Optional[Sequence[float]] = None,
        yolo_model: str = "yolov8n.pt",
    ) -> Dict[str, Any]:
        """Executes the full Phase 2A pipeline for an uploaded job."""
        status = self.store.get_status(job_id)
        if not status:
            raise FileNotFoundError(f"Video job {job_id} not found")

        if defending_team not in ("Home", "Away"):
            defending_team = "Home"

        active_run_id = analysis_run_id or status.get("analysis_run_id")

        source_path = str(self.store.source_path(job_id))
        if not self.store.source_path(job_id).exists():
            return self.store.update_status(
                job_id, status="failed", progress_pct=0.0, error="Source video file missing."
            )

        try:
            self.store.update_status(
                job_id,
                status="tracking",
                progress_pct=10.0,
                error=None,
                analysis_run_id=active_run_id,
                home_cluster_id=int(home_cluster_id),
                defending_team=defending_team,
                home_defending_side=home_defending_side,
                goal_timestamp_s=goal_timestamp_s,
            )

            cap = cv2.VideoCapture(source_path)
            if not cap.isOpened():
                raise ValueError(f"Failed to open video file: {source_path}")

            native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
            if native_fps <= 0 or np.isnan(native_fps):
                native_fps = 25.0
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            duration_s = (total_frames / native_fps) if total_frames > 0 else 0.0

            win_start, win_end = resolve_clip_window(duration_s, start_time_s, end_time_s)
            start_frame_idx = int(round(win_start * native_fps))
            end_frame_idx = int(round(win_end * native_fps)) if total_frames > 0 else 10**9
            if total_frames > 0:
                end_frame_idx = min(total_frames - 1, end_frame_idx)
                start_frame_idx = max(0, min(end_frame_idx, start_frame_idx))

            self.store.update_status(
                job_id,
                clip_window={"start_time_s": win_start, "end_time_s": win_end},
            )

            target_fps = float(sample_fps) if sample_fps and sample_fps > 0 else native_fps
            effective_step = max(1, int(round(native_fps / min(target_fps, native_fps))))
            effective_fps = round(native_fps / effective_step, 3)

            # Resolve detector once
            active_detector = detector_fn
            backend_name = "custom" if detector_fn is not None else "opencv_chromatic"
            if active_detector is None and use_yolo:
                yolo_fn, yname = _build_yolo_detector(model_name=yolo_model)
                if yolo_fn is not None:
                    active_detector = yolo_fn
                    backend_name = yname
                else:
                    backend_name = yname

            tracker = _SimpleTrackAssociation(
                max_distance_px=max(60.0, width * 0.08),
                max_missed=max(4, int(effective_fps * 0.8)),
            )
            pan_comp = CameraMotionCompensator(max_shift_ratio=0.35)
            # Lightweight pixel-space ball Kalman tracker for ROI recovery during frame loop
            px_ball_kf = BallKalmanTracker(fps=effective_fps, max_dropout_frames=15)
            ball_detected_frames = 0
            ball_roi_recovered_frames = 0

            raw_frames: List[Dict[str, Any]] = []
            track_torso_features: Dict[int, List[np.ndarray]] = {}
            track_frame_counts: Dict[int, int] = {}
            frame_idx = start_frame_idx
            window_span = max(1, end_frame_idx - start_frame_idx + 1)
            prev_hist: Optional[np.ndarray] = None
            current_shot_id = 0

            if start_frame_idx > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame_idx)

            try:
                while frame_idx <= end_frame_idx:
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        break
                    if (frame_idx - start_frame_idx) % effective_step == 0:
                        curr_hist = compute_hsv_hist(frame)
                        if is_scene_cut(prev_hist, curr_hist, threshold=SCENE_CUT_CORREL_THRESHOLD):
                            current_shot_id += 1
                            pan_comp.reset()
                            px_ball_kf.reset()
                            # Reset tracker on camera cut so IDs don't jump across angles
                            tracker = _SimpleTrackAssociation(
                                max_distance_px=max(60.0, width * 0.08),
                                max_missed=max(4, int(effective_fps * 0.8)),
                            )
                        prev_hist = curr_hist

                        player_boxes, ball_box, _ = detect_players_in_frame(
                            frame, use_yolo=False, detector_fn=active_detector
                        )
                        ball_source = "none"
                        if ball_box is not None:
                            ball_detected_frames += 1
                            ball_source = "detector"
                            bu_m = (float(ball_box[0]) + float(ball_box[2])) / 2.0
                            bv_m = (float(ball_box[1]) + float(ball_box[3])) / 2.0
                            px_ball_kf.update(bu_m, bv_m)
                        else:
                            # Attempt Kalman-gated ROI ball recovery when detector misses a small blurred ball
                            p_x, p_y, _, _, p_interp = px_ball_kf.step(None, None)
                            if p_interp and p_x is not None and p_y is not None:
                                recovered = detect_ball_in_kalman_roi(
                                    frame,
                                    predicted_px=(p_x, p_y),
                                    radius_px=48,
                                    exclude_boxes=player_boxes,
                                )
                                if recovered is not None:
                                    ball_box = recovered
                                    ball_roi_recovered_frames += 1
                                    ball_source = "roi_recovered"
                                    rbu = (float(recovered[0]) + float(recovered[2])) / 2.0
                                    rbv = (float(recovered[1]) + float(recovered[3])) / 2.0
                                    px_ball_kf.update(rbu, rbv)

                        cum_dx, cum_dy = pan_comp.update(frame, exclude_boxes=player_boxes)
                        tracked = tracker.update(player_boxes)

                        frame_tracks = []
                        for tid, box in tracked:
                            feat = extract_torso_lab_color(frame, box)
                            if feat is not None:
                                track_torso_features.setdefault(tid, []).append(feat)
                            track_frame_counts[tid] = track_frame_counts.get(tid, 0) + 1
                            frame_tracks.append((tid, box))

                        turf_ratio = compute_pitch_turf_ratio(frame)
                        is_pitch = turf_ratio >= MIN_PITCH_TURF_RATIO

                        raw_frames.append(
                            {
                                "frame": frame_idx,
                                "time_s": round(frame_idx / native_fps, 3),
                                "shot_id": current_shot_id,
                                "pan_offset": (cum_dx, cum_dy),
                                "M_cum": pan_comp.M_cum.copy(),
                                "tracks": frame_tracks,
                                "ball_box": ball_box,
                                "ball_source": ball_source,
                                "is_pitch_frame": bool(is_pitch),
                                "pitch_turf_ratio": round(turf_ratio, 3),
                            }
                        )

                        if len(raw_frames) % 10 == 0:
                            pct = 10.0 + 40.0 * min(1.0, (frame_idx - start_frame_idx) / window_span)
                            self.store.update_status(job_id, progress_pct=round(pct, 1))
                    frame_idx += 1
            finally:
                cap.release()

            if not raw_frames:
                raise ValueError("No frames could be decoded from the uploaded video.")

            # Stage: Projecting coordinates & assigning teams
            self.store.update_status(
                job_id,
                status="projecting",
                progress_pct=55.0,
                detector_backend=backend_name,
            )

            # Reuse stored preview Lab centres so user's exact clicked jersey colour is locked
            clusters = status.get("clusters") or []
            resolved_home_lab: Optional[List[float]] = [float(v) for v in home_lab_center] if home_lab_center is not None else None
            resolved_away_lab: Optional[List[float]] = [float(v) for v in away_lab_center] if away_lab_center is not None else None

            if (resolved_home_lab is None or resolved_away_lab is None) and clusters:
                h_lab, a_lab = resolve_team_lab_centers(clusters, int(home_cluster_id))
                if resolved_home_lab is None:
                    resolved_home_lab = h_lab
                if resolved_away_lab is None:
                    resolved_away_lab = a_lab

            if not clusters and resolved_home_lab is None and track_torso_features:
                preview_img = cv2.imread(str(self.store.preview_path(job_id)))
                if preview_img is not None:
                    first_boxes = [box for _, box in raw_frames[0]["tracks"]]
                    clusters = cluster_jersey_colors(preview_img, first_boxes, n_clusters=2)
                    resolved_home_lab, resolved_away_lab = resolve_team_lab_centers(clusters, int(home_cluster_id))

            # Drop ghost tracks lasting < 0.5s (preserve all tracks if entire clip is very short)
            min_track_frames = max(2, int(round(effective_fps * MIN_TRACK_DURATION_S)))
            long_enough_features = {
                tid: feats for tid, feats in track_torso_features.items()
                if track_frame_counts.get(tid, 0) >= min_track_frames
            }
            if len(long_enough_features) >= 2:
                track_torso_features = long_enough_features

            # Fit homography BEFORE team assignment so median pitch coords enable GK vs Official filtering
            calibrator = PitchHomographyCalibrator()
            if calibration_points and calibration_points.get("image_points"):
                cal_info = calibrator.fit(
                    image_points=calibration_points["image_points"],
                    pitch_points=calibration_points.get("pitch_points"),
                )
            elif home_defending_side in ("left", "right"):
                cal_info = calibrator.fit_defending_half_trapezoid(
                    width=width,
                    height=height,
                    defending_side=home_defending_side,
                )
            else:
                cal_info = calibrator.fit_default_trapezoid(width=width, height=height)

            base_H = calibrator.H if calibrator.H is not None else np.eye(3, dtype=np.float64)

            # Compute median projected pitch position per track_id for penalty-box GK preservation
            raw_track_coords: Dict[int, List[Tuple[float, float]]] = {}
            for rf in raw_frames:
                M_cum = rf.get("M_cum")
                wH = (np.asarray(base_H, dtype=np.float64) @ np.asarray(M_cum, dtype=np.float64)) if M_cum is not None else base_H
                for tid, box in rf["tracks"]:
                    pt = np.array([[[(float(box[0]) + float(box[2])) / 2.0, float(box[3])]]], dtype=np.float32)
                    out = cv2.perspectiveTransform(pt, wH).reshape(2)
                    raw_track_coords.setdefault(tid, []).append((
                        float(np.clip(out[0], 0.0, PITCH_DIMS.length)),
                        float(np.clip(out[1], 0.0, PITCH_DIMS.width)),
                    ))
            track_median_positions: Dict[int, Tuple[float, float]] = {
                tid: (float(np.median([p[0] for p in pts])), float(np.median([p[1] for p in pts])))
                for tid, pts in raw_track_coords.items()
                if pts
            }

            team_assignments = assign_track_teams(
                track_torso_features=track_torso_features,
                clusters=clusters,
                home_cluster_id=int(home_cluster_id),
                home_lab_center=resolved_home_lab,
                away_lab_center=resolved_away_lab,
                track_median_positions=track_median_positions,
                home_defending_side=home_defending_side,
            )

            # Assign stable team-scoped jersey IDs (Home_1, Away_1, Official_{tid})
            home_counter = 1
            away_counter = 1
            officials_filtered_count = 0
            track_to_player_meta: Dict[int, Dict[str, Any]] = {}
            for tid in sorted(team_assignments.keys()):
                info = team_assignments[tid]
                team = info["team"]
                if team == "Home":
                    jersey = str(home_counter)
                    home_counter += 1
                    pid = f"Home_{jersey}"
                elif team == "Away":
                    jersey = str(away_counter)
                    away_counter += 1
                    pid = f"Away_{jersey}"
                else:
                    officials_filtered_count += 1
                    jersey = "REF"
                    pid = f"Official_{tid}"
                track_to_player_meta[tid] = {
                    "player_id": pid,
                    "jersey_number": jersey,
                    "team": team,
                    "cluster_id": info["cluster_id"],
                    "team_confidence": info["confidence"],
                    "is_goalkeeper": bool(info.get("is_goalkeeper", False)),
                }

            # Project player positions into metric pitch space with 4-DoF warped homography & ball Kalman filter
            player_series: Dict[str, List[Tuple[int, float, float]]] = {}
            ball_kalman = BallKalmanTracker(fps=effective_fps, max_dropout_frames=15)
            prev_shot_for_ball: Optional[int] = None
            ball_kalman_bridged_frames = 0
            ball_observed_total = 0
            projected_frames_raw: List[Dict[str, Any]] = []

            for rf in raw_frames:
                f_idx = rf["frame"]
                shot_id = int(rf.get("shot_id", 0))
                if prev_shot_for_ball is not None and shot_id != prev_shot_for_ball:
                    ball_kalman.reset()
                prev_shot_for_ball = shot_id
                M_cum = rf.get("M_cum")
                warped_H = (np.asarray(base_H, dtype=np.float64) @ np.asarray(M_cum, dtype=np.float64)) if M_cum is not None else base_H

                def _proj_warped(u: float, v: float) -> Tuple[float, float]:
                    pt = np.array([[[float(u), float(v)]]], dtype=np.float32)
                    out = cv2.perspectiveTransform(pt, warped_H).reshape(2)
                    return (
                        round(float(np.clip(out[0], 0.0, PITCH_DIMS.length)), 2),
                        round(float(np.clip(out[1], 0.0, PITCH_DIMS.width)), 2),
                    )

                pixel_boxes: Dict[str, List[float]] = {}
                pixel_boxes_norm: Dict[str, List[float]] = {}
                pos_by_player: Dict[str, Tuple[float, float]] = {}

                for tid, box in rf["tracks"]:
                    meta = track_to_player_meta.get(tid)
                    if not meta:
                        continue
                    pid = meta["player_id"]
                    px, py = _proj_warped((float(box[0]) + float(box[2])) / 2.0, float(box[3]))
                    pos_by_player[pid] = (px, py)
                    player_series.setdefault(pid, []).append((f_idx, px, py))
                    pixel_boxes[pid] = [round(float(v), 1) for v in box]
                    pixel_boxes_norm[pid] = [
                        round(max(0.0, min(1.0, float(box[0]) / max(width, 1))), 4),
                        round(max(0.0, min(1.0, float(box[1]) / max(height, 1))), 4),
                        round(max(0.0, min(1.0, float(box[2]) / max(width, 1))), 4),
                        round(max(0.0, min(1.0, float(box[3]) / max(height, 1))), 4),
                    ]

                raw_bx, raw_by = None, None
                if rf["ball_box"] is not None:
                    bb = rf["ball_box"]
                    raw_bx, raw_by = _proj_warped((float(bb[0]) + float(bb[2])) / 2.0, (float(bb[1]) + float(bb[3])) / 2.0)
                kbx, kby, kbvx, kbvy, b_interp = ball_kalman.step(raw_bx, raw_by)
                if kbx is not None and kby is not None:
                    ball_observed_total += 1
                    if b_interp:
                        ball_kalman_bridged_frames += 1

                projected_frames_raw.append(
                    {
                        "frame": int(f_idx),
                        "time_s": float(rf["time_s"]),
                        "shot_id": shot_id,
                        "is_pitch_frame": bool(rf.get("is_pitch_frame", True)),
                        "pitch_turf_ratio": float(rf.get("pitch_turf_ratio", 1.0)),
                        "pos_by_player": pos_by_player,
                        "ball_xy": (kbx, kby),
                        "ball_vxy": (kbvx, kbvy),
                        "ball_interpolated": b_interp,
                        "pixel_boxes": pixel_boxes,
                        "pixel_boxes_norm": pixel_boxes_norm,
                    }
                )

            # Compute smoothed kinematics per player using existing app.core.pitch.compute_kinematics
            player_kin: Dict[str, Dict[int, Tuple[float, float, float, float, float]]] = {}
            meta_by_pid = {m["player_id"]: m for m in track_to_player_meta.values()}
            for pid, series in player_series.items():
                if len(series) < 2:
                    f0, x0, y0 = series[0]
                    player_kin[pid] = {f0: (0.0, 0.0, 0.0, 0.0, 0.0)}
                    continue
                xs = np.array([s[1] for s in series], dtype=float)
                ys = np.array([s[2] for s in series], dtype=float)
                vx, vy, spd, _, _, acc = compute_kinematics(xs, ys, fps=effective_fps)
                cum_d = 0.0
                kin_map: Dict[int, Tuple[float, float, float, float, float]] = {}
                for i, (fnum, x, y) in enumerate(series):
                    pvx, pvy, pspd, pacc = float(vx[i]), float(vy[i]), float(spd[i]), float(acc[i])
                    # Cap single-frame player teleport speed spikes at realistic max sprint (9.8 m/s)
                    if pspd > MAX_SPRINT_MPS:
                        scale = MAX_SPRINT_MPS / pspd
                        pvx *= scale
                        pvy *= scale
                        pspd = MAX_SPRINT_MPS
                    if i > 0:
                        step_d = float(np.hypot(x - series[i - 1][1], y - series[i - 1][2]))
                        max_step = MAX_SPRINT_MPS / max(effective_fps, 1.0) * 1.25
                        if step_d <= max_step:
                            cum_d += step_d
                    kin_map[fnum] = (
                        round(pvx, 2),
                        round(pvy, 2),
                        round(pspd, 2),
                        round(pacc, 2),
                        round(cum_d, 1),
                    )
                player_kin[pid] = kin_map

            # Assemble MatchDataManager-compatible frames + optional pixel_boxes & Kalman ball metadata
            frames_out: List[Dict[str, Any]] = []
            for pf in projected_frames_raw:
                fnum = pf["frame"]
                home_players = []
                away_players = []
                officials = []
                for pid, (px, py) in pf["pos_by_player"].items():
                    meta = meta_by_pid[pid]
                    vx, vy, spd, acc, cum_d = player_kin[pid][fnum]
                    entry = {
                        "player_id": pid,
                        "jersey_number": meta["jersey_number"],
                        "team": meta["team"],
                        "x": px,
                        "y": py,
                        "vx": vx,
                        "vy": vy,
                        "speed": spd,
                        "acceleration": acc,
                        "cumulative_distance_m": cum_d,
                    }
                    if meta.get("is_goalkeeper"):
                        entry["is_goalkeeper"] = True
                    if meta["team"] == "Home":
                        home_players.append(entry)
                    elif meta["team"] == "Away":
                        away_players.append(entry)
                    else:
                        officials.append(entry)

                bx, by = pf["ball_xy"]
                bvx, bvy = pf["ball_vxy"]
                frames_out.append(
                    {
                        "frame": fnum,
                        "time_s": pf["time_s"],
                        "shot_id": pf.get("shot_id", 0),
                        "is_pitch_frame": bool(pf.get("is_pitch_frame", True)),
                        "pitch_turf_ratio": round(float(pf.get("pitch_turf_ratio", 1.0)), 3),
                        "ball": {
                            "x": bx,
                            "y": by,
                            "vx": bvx,
                            "vy": bvy,
                            "ball_interpolated": bool(pf.get("ball_interpolated", False)),
                        },
                        "home_players": home_players,
                        "away_players": away_players,
                        "officials": officials,
                        "pixel_boxes": pf["pixel_boxes"],
                        "pixel_boxes_norm": pf["pixel_boxes_norm"],
                    }
                )

            # Phase 12: Short-gap ID stitching BEFORE role assignment & GoalConcededMistakeAnalyzer
            frames_out, tracks_stitched_count = stitch_fragmented_tracks(
                frames_out, max_gap_frames=15, max_dist_m=2.5
            )

            # Compute deterministic spatial role labels & stamp display_label/short_role onto tracking.json
            resolved_def_goal_x: Optional[float] = None
            if home_defending_side == "left":
                resolved_def_goal_x = 0.0 if defending_team == "Home" else PITCH_DIMS.length
            elif home_defending_side == "right":
                resolved_def_goal_x = PITCH_DIMS.length if defending_team == "Home" else 0.0

            roles_goal_x = (
                resolved_def_goal_x
                if resolved_def_goal_x is not None
                else infer_defending_goal_x(frames_out, defending_team=defending_team)
            )
            att_team = "Away" if defending_team == "Home" else "Home"
            gk_def_id = self.mistake_analyzer.identify_goalkeeper(frames_out, defending_team, roles_goal_x)
            gk_att_id = self.mistake_analyzer.identify_goalkeeper(frames_out, att_team, PITCH_DIMS.length - roles_goal_x)
            role_labels = assign_sequence_role_labels(
                frames_out,
                defending_team=defending_team,
                defending_goal_x=roles_goal_x,
                goalkeeper_ids={defending_team: gk_def_id, att_team: gk_att_id},
            )
            for f_out in frames_out:
                for p_entry in f_out["home_players"] + f_out["away_players"]:
                    info = role_labels.get(p_entry["player_id"])
                    if info:
                        p_entry["display_label"] = info["full_label"]
                        p_entry["short_role"] = info["short_code"]

            tracking_payload = {
                "analysis_run_id": active_run_id,
                "home_cluster_id": int(home_cluster_id),
                "start_frame": int(frames_out[0]["frame"]),
                "end_frame": int(frames_out[-1]["frame"]),
                "total_frames": len(frames_out),
                "fps": effective_fps,
                "pitch_dimensions": {"length": PITCH_DIMS.length, "width": PITCH_DIMS.width},
                "events": [],
                "player_role_labels": role_labels,
                "frames": frames_out,
            }
            # Guard against an older background run clobbering a newer reconfigure run
            latest_status = self.store.get_status(job_id) or {}
            if active_run_id and latest_status.get("analysis_run_id") not in (None, active_run_id):
                logger.info("Skipping stale run %s for job %s (newer run active).", active_run_id, job_id)
                return latest_status
            self.store.save_tracking(job_id, tracking_payload)

            # Stage: Goal-conceded mistake analysis
            self.store.update_status(
                job_id,
                status="analyzing_mistakes",
                progress_pct=80.0,
                calibration=cal_info,
                clusters=clusters,
            )

            resolved_goal_frame: Optional[int] = None
            if goal_timestamp_s is not None and frames_out:
                closest_f = min(frames_out, key=lambda f: abs(float(f["time_s"]) - float(goal_timestamp_s)))
                resolved_goal_frame = int(closest_f["frame"])

            # Isolate only the continuous camera shot containing goal_frame (up to 12s before goal)
            analysis_frames = isolate_goal_shot_frames(
                frames_out,
                goal_frame=resolved_goal_frame,
                max_lookback_s=12.0,
            )

            mistakes_payload = self.mistake_analyzer.analyze_conceded_goal(
                frames=analysis_frames,
                defending_team=defending_team,
                goal_frame=resolved_goal_frame,
                defending_goal_x=resolved_def_goal_x,
                events=[],
                use_tactical_roles=True,
            )
            mistakes_payload["analysis_run_id"] = active_run_id
            latest_status = self.store.get_status(job_id) or {}
            if active_run_id and latest_status.get("analysis_run_id") not in (None, active_run_id):
                return latest_status
            self.store.save_mistakes(job_id, mistakes_payload)

            tracking_quality = {
                **pan_comp.get_quality_metrics(),
                "ball_detected_frames": int(ball_detected_frames),
                "ball_roi_recovered_frames": int(ball_roi_recovered_frames),
                "ball_kalman_bridged_frames": int(ball_kalman_bridged_frames),
                "ball_coverage_pct": round(100.0 * ball_observed_total / max(len(frames_out), 1), 1),
                "tracks_stitched_count": int(tracks_stitched_count),
                "officials_filtered_count": int(officials_filtered_count),
            }
            if cal_info.get("calibration_warning"):
                tracking_quality["calibration_warning"] = cal_info["calibration_warning"]

            final_status = self.store.update_status(
                job_id,
                status="ready",
                progress_pct=100.0,
                error=None,
                analysis_run_id=active_run_id,
                home_lab_center=resolved_home_lab,
                away_lab_center=resolved_away_lab,
                yolo_model=yolo_model,
                tracking_quality=tracking_quality,
                video_meta={
                    **(status.get("video_meta") or {}),
                    "width": width,
                    "height": height,
                    "fps": round(native_fps, 3),
                    "sampled_fps": effective_fps,
                    "total_frames": total_frames,
                    "processed_frames": len(frames_out),
                },
                calibration=cal_info,
                clusters=clusters,
                detector_backend=backend_name,
            )

            # Phase 5: Auto-persist ready uploaded video analysis into SQLite store
            try:
                target_db = self.analytics_db
                if target_db is None and self.store is default_video_store:
                    from app.modules.analytics_db import default_analytics_db
                    target_db = default_analytics_db
                if target_db is not None:
                    seq_id = f"vid_{job_id}"
                    target_db.delete_by_sequence(seq_id)
                    seq_meta = {
                        "sequence_id": seq_id,
                        "title": final_status.get("title") or job_id,
                        "source": "video_upload",
                        "defending_team": defending_team,
                    }
                    target_db.upsert_goal_analysis(seq_meta, mistakes_payload)
            except Exception as db_exc:
                logger.warning("Failed to persist video job %s to analytics DB: %s", job_id, db_exc)

            return final_status
        except Exception as exc:
            logger.exception("Video ingestion pipeline failed for job %s", job_id)
            return self.store.update_status(
                job_id,
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
            )
