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
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.modules.video_ingestion.homography import PitchHomographyCalibrator
from app.modules.video_ingestion.team_classifier import (
    assign_track_teams,
    cluster_jersey_colors,
    extract_torso_lab_color,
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


def _build_yolo_detector(model_name: str = "yolov8n.pt") -> Tuple[Optional[DetectorFn], str]:
    """Lazy-loads Ultralytics YOLO detector; returns (None, reason) if unavailable."""
    try:
        from ultralytics import YOLO  # type: ignore

        model = YOLO(model_name)

        def _detect(frame_bgr: np.ndarray) -> Tuple[List[List[float]], Optional[List[float]]]:
            results = model.predict(frame_bgr, classes=[0, 32], conf=0.25, verbose=False)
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
                if cls_id == 0:  # person
                    players.append(xyxy)
                elif cls_id == 32:  # sports ball
                    if best_ball is None or conf > best_ball[0]:
                        best_ball = (conf, xyxy)
            players = filter_non_turf_boxes(frame_bgr, players)
            return players, (best_ball[1] if best_ball else None)

        return _detect, f"ultralytics:{model_name}"
    except Exception as exc:
        logger.warning("YOLO detector unavailable (%s); falling back to OpenCV chromatic detector.", exc)
        return None, f"opencv_chromatic_fallback"


def detect_players_in_frame(
    frame_bgr: np.ndarray,
    use_yolo: bool = True,
    detector_fn: Optional[DetectorFn] = None,
) -> Tuple[List[List[float]], Optional[List[float]], str]:
    """Runs player & ball detection on a single BGR frame."""
    if detector_fn is not None:
        players, ball = detector_fn(frame_bgr)
        return players, ball, "custom"
    if use_yolo:
        yolo_fn, backend_name = _build_yolo_detector()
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

        # Sample up to 3 candidate frames (15%, 45%, 70%) and pick the one with most players
        candidates = (
            sorted({max(0, int(total_frames * r)) for r in (0.15, 0.45, 0.70)})
            if total_frames > 3
            else [0]
        )

        best_frame = None
        best_boxes: List[List[float]] = []
        best_idx = 0
        backend_used = "custom" if detector_fn is not None else "opencv_chromatic"

        active_detector = detector_fn
        if active_detector is None and use_yolo:
            yolo_fn, backend_name = _build_yolo_detector()
            if yolo_fn is not None:
                active_detector = yolo_fn
                backend_used = backend_name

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

        boxes, _, backend_used = detect_players_in_frame(frame, use_yolo=use_yolo, detector_fn=detector_fn)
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
    ) -> Dict[str, Any]:
        """Executes the full Phase 2A pipeline for an uploaded job."""
        status = self.store.get_status(job_id)
        if not status:
            raise FileNotFoundError(f"Video job {job_id} not found")

        if defending_team not in ("Home", "Away"):
            defending_team = "Home"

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
                yolo_fn, yname = _build_yolo_detector()
                if yolo_fn is not None:
                    active_detector = yolo_fn
                    backend_name = yname
                else:
                    backend_name = yname

            tracker = _SimpleTrackAssociation(
                max_distance_px=max(60.0, width * 0.08),
                max_missed=max(4, int(effective_fps * 0.8)),
            )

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
                            # Reset tracker on camera cut so IDs don't jump across angles
                            tracker = _SimpleTrackAssociation(
                                max_distance_px=max(60.0, width * 0.08),
                                max_missed=max(4, int(effective_fps * 0.8)),
                            )
                        prev_hist = curr_hist

                        player_boxes, ball_box, _ = detect_players_in_frame(
                            frame, use_yolo=False, detector_fn=active_detector
                        )
                        tracked = tracker.update(player_boxes)

                        frame_tracks = []
                        for tid, box in tracked:
                            feat = extract_torso_lab_color(frame, box)
                            if feat is not None:
                                track_torso_features.setdefault(tid, []).append(feat)
                            track_frame_counts[tid] = track_frame_counts.get(tid, 0) + 1
                            frame_tracks.append((tid, box))

                        raw_frames.append(
                            {
                                "frame": frame_idx,
                                "time_s": round(frame_idx / native_fps, 3),
                                "shot_id": current_shot_id,
                                "tracks": frame_tracks,
                                "ball_box": ball_box,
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

            # Reuse stored clusters or compute from existing torso features if empty
            clusters = status.get("clusters") or []
            if not clusters and track_torso_features:
                # Recompute clusters from preview frame if possible
                preview_img = cv2.imread(str(self.store.preview_path(job_id)))
                if preview_img is not None:
                    first_boxes = [box for _, box in raw_frames[0]["tracks"]]
                    clusters = cluster_jersey_colors(preview_img, first_boxes, n_clusters=2)

            # Drop ghost tracks lasting < 0.5s (preserve all tracks if entire clip is very short)
            min_track_frames = max(2, int(round(effective_fps * MIN_TRACK_DURATION_S)))
            long_enough_features = {
                tid: feats for tid, feats in track_torso_features.items()
                if track_frame_counts.get(tid, 0) >= min_track_frames
            }
            if len(long_enough_features) >= 2:
                track_torso_features = long_enough_features

            team_assignments = assign_track_teams(
                track_torso_features=track_torso_features,
                clusters=clusters,
                home_cluster_id=int(home_cluster_id),
            )

            # Assign stable team-scoped jersey IDs (Home_1, Home_2, Away_1, ...)
            home_counter = 1
            away_counter = 1
            track_to_player_meta: Dict[int, Dict[str, Any]] = {}
            for tid in sorted(team_assignments.keys()):
                info = team_assignments[tid]
                team = info["team"]
                if team == "Home":
                    jersey = str(home_counter)
                    home_counter += 1
                else:
                    jersey = str(away_counter)
                    away_counter += 1
                track_to_player_meta[tid] = {
                    "player_id": f"{team}_{jersey}",
                    "jersey_number": jersey,
                    "team": team,
                    "cluster_id": info["cluster_id"],
                    "team_confidence": info["confidence"],
                }

            # Fit homography (manual calibration points or defending-half fallback for broadcast clips)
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

            # Project player positions into metric pitch space & build time series for kinematics
            player_series: Dict[str, List[Tuple[int, float, float]]] = {}
            ball_series: List[Tuple[int, Optional[float], Optional[float]]] = []
            projected_frames_raw: List[Dict[str, Any]] = []

            for rf in raw_frames:
                f_idx = rf["frame"]
                pixel_boxes: Dict[str, List[float]] = {}
                pixel_boxes_norm: Dict[str, List[float]] = {}
                pos_by_player: Dict[str, Tuple[float, float]] = {}

                for tid, box in rf["tracks"]:
                    meta = track_to_player_meta.get(tid)
                    if not meta:
                        # Unclustered track fallback: keep trackable only if clusters exist
                        continue
                    pid = meta["player_id"]
                    px, py = calibrator.project_foot_point(box, clamp=True)
                    pos_by_player[pid] = (px, py)
                    player_series.setdefault(pid, []).append((f_idx, px, py))
                    pixel_boxes[pid] = [round(float(v), 1) for v in box]
                    pixel_boxes_norm[pid] = [
                        round(max(0.0, min(1.0, float(box[0]) / max(width, 1))), 4),
                        round(max(0.0, min(1.0, float(box[1]) / max(height, 1))), 4),
                        round(max(0.0, min(1.0, float(box[2]) / max(width, 1))), 4),
                        round(max(0.0, min(1.0, float(box[3]) / max(height, 1))), 4),
                    ]

                bx, by = None, None
                if rf["ball_box"] is not None:
                    bb = rf["ball_box"]
                    bx, by = calibrator.project_point((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0, clamp=True)
                ball_series.append((f_idx, bx, by))

                projected_frames_raw.append(
                    {
                        "frame": int(f_idx),
                        "time_s": float(rf["time_s"]),
                        "shot_id": int(rf.get("shot_id", 0)),
                        "pos_by_player": pos_by_player,
                        "ball_xy": (bx, by),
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

            # Compute ball velocity where observed
            ball_vel_map: Dict[int, Tuple[float, float]] = {}
            for i, (fnum, bx, by) in enumerate(ball_series):
                if i > 0 and bx is not None and by is not None:
                    _, pbx, pby = ball_series[i - 1]
                    if pbx is not None and pby is not None:
                        bvx = (bx - pbx) * effective_fps
                        bvy = (by - pby) * effective_fps
                        ball_vel_map[fnum] = (round(float(bvx), 2), round(float(bvy), 2))
                        continue
                ball_vel_map[fnum] = (0.0, 0.0)

            # Assemble MatchDataManager-compatible frames + optional pixel_boxes
            frames_out: List[Dict[str, Any]] = []
            for pf in projected_frames_raw:
                fnum = pf["frame"]
                home_players = []
                away_players = []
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
                    if meta["team"] == "Home":
                        home_players.append(entry)
                    else:
                        away_players.append(entry)

                bx, by = pf["ball_xy"]
                bvx, bvy = ball_vel_map[fnum]
                frames_out.append(
                    {
                        "frame": fnum,
                        "time_s": pf["time_s"],
                        "shot_id": pf.get("shot_id", 0),
                        "ball": {"x": bx, "y": by, "vx": bvx, "vy": bvy},
                        "home_players": home_players,
                        "away_players": away_players,
                        "pixel_boxes": pf["pixel_boxes"],
                        "pixel_boxes_norm": pf["pixel_boxes_norm"],
                    }
                )

            tracking_payload = {
                "start_frame": int(frames_out[0]["frame"]),
                "end_frame": int(frames_out[-1]["frame"]),
                "total_frames": len(frames_out),
                "fps": effective_fps,
                "pitch_dimensions": {"length": PITCH_DIMS.length, "width": PITCH_DIMS.width},
                "events": [],
                "frames": frames_out,
            }
            self.store.save_tracking(job_id, tracking_payload)

            # Stage: Goal-conceded mistake analysis
            self.store.update_status(
                job_id,
                status="analyzing_mistakes",
                progress_pct=80.0,
                calibration=cal_info,
                clusters=clusters,
            )

            resolved_def_goal_x: Optional[float] = None
            if home_defending_side == "left":
                resolved_def_goal_x = 0.0 if defending_team == "Home" else PITCH_DIMS.length
            elif home_defending_side == "right":
                resolved_def_goal_x = PITCH_DIMS.length if defending_team == "Home" else 0.0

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
            )
            self.store.save_mistakes(job_id, mistakes_payload)

            final_status = self.store.update_status(
                job_id,
                status="ready",
                progress_pct=100.0,
                error=None,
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
                    seq_meta = {
                        "sequence_id": f"vid_{job_id}",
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
