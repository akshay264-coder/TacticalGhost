"""
Phase 15B Regression Tests — Live Pitch Gate & Exact Video-Timestamp Sync:
Uses a synthetic broadcast highlight clip with:
- 00:00–00:03: Dark title-card intro ("ISTANBUL 05", zero green turf)
- 00:03–00:12: Live green-pitch defending sequence (4 Home defenders + 2 Away attackers + ball)
"""

from pathlib import Path

import cv2
import numpy as np

from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.modules.video_ingestion.tracker_pipeline import (
    VideoTrackerPipeline,
    compute_pitch_turf_ratio,
    is_live_pitch_frame,
    scan_team_defending_moments,
)
from app.modules.video_ingestion.video_store import VideoUploadStore


def _write_istanbul_intro_plus_match(path: Path, fps: float = 10.0) -> None:
    w, h = 640, 360
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    # 00:00–00:03: dark studio intro card with white title text ("ISTANBUL 05")
    for _ in range(int(fps * 3)):
        intro = np.full((h, w, 3), (18, 18, 22), dtype=np.uint8)
        cv2.putText(intro, "ISTANBUL 05", (150, 195), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (245, 245, 245), 4)
        writer.write(intro)

    # 00:03–00:12: live green-pitch defending sequence
    n_match = int(fps * 9)
    for i in range(n_match):
        u = i / max(1, n_match - 1)
        frame = np.full((h, w, 3), (45, 130, 50), dtype=np.uint8)
        # 4 Home blue defenders drifting left/center
        cv2.rectangle(frame, (85, 110), (108, 162), (220, 130, 30), -1)
        cv2.rectangle(frame, (95, 165), (118, 217), (220, 130, 30), -1)
        cv2.rectangle(frame, (92, 222), (115, 274), (220, 130, 30), -1)
        cv2.rectangle(frame, (125, int(180 - 25 * u)), (148, int(232 - 25 * u)), (220, 130, 30), -1)
        # 2 Away white attackers advancing
        ax = int(240 - 90 * u)
        cv2.rectangle(frame, (ax, 155), (ax + 22, 207), (242, 242, 246), -1)
        cv2.rectangle(frame, (ax + 25, 210), (ax + 47, 262), (242, 242, 246), -1)
        # Bright orange ball
        cv2.circle(frame, (ax - 10, 190), 6, (30, 155, 255), -1)
        writer.write(frame)

    writer.release()


def test_live_pitch_gate_rejects_intro_card_and_accepts_turf():
    intro = np.full((360, 640, 3), (18, 18, 22), dtype=np.uint8)
    cv2.putText(intro, "ISTANBUL 05", (150, 195), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (245, 245, 245), 4)
    turf = np.full((360, 640, 3), (45, 130, 50), dtype=np.uint8)

    assert compute_pitch_turf_ratio(intro) < 0.05
    assert is_live_pitch_frame(intro) is False
    assert compute_pitch_turf_ratio(turf) > 0.90
    assert is_live_pitch_frame(turf) is True


def test_scan_moments_ignores_intro_card(tmp_path):
    vid = tmp_path / "istanbul_clip.mp4"
    _write_istanbul_intro_plus_match(vid, fps=10.0)

    home_lab = cv2.cvtColor(np.uint8([[[220, 130, 30]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    away_lab = cv2.cvtColor(np.uint8([[[242, 242, 246]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)

    moments = scan_team_defending_moments(
        source_path=str(vid),
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_cluster_id=0,
        sample_fps=1.0,
        min_segment_s=3.0,
        use_yolo=False,
    )
    assert len(moments) >= 1
    assert all(m["start_time_s"] >= 3.0 for m in moments)


def test_intro_only_and_full_and_trimmed_window_timestamps(tmp_path):
    store = VideoUploadStore(base_dir=tmp_path / "uploads")
    job = store.create_job("istanbul_clip.mp4", title="Istanbul Test")
    job_id = job["job_id"]
    vid = store.source_path(job_id)
    _write_istanbul_intro_plus_match(vid, fps=10.0)

    home_lab = cv2.cvtColor(np.uint8([[[220, 130, 30]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float).tolist()
    away_lab = cv2.cvtColor(np.uint8([[[242, 242, 246]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float).tolist()
    store.update_status(
        job_id,
        video_meta={"width": 640, "height": 360, "fps": 10.0, "total_frames": 120, "duration_s": 12.0},
        clusters=[
            {"cluster_id": 0, "hex_color": "#1e82dc", "rgb": [30, 130, 220], "lab_center": home_lab, "sample_count": 4, "sample_boxes": []},
            {"cluster_id": 1, "hex_color": "#f2f2f6", "rgb": [242, 242, 246], "lab_center": away_lab, "sample_count": 2, "sample_boxes": []},
        ],
    )

    pipe = VideoTrackerPipeline(store=store)

    # 1. Pure intro window (00:00–00:02.5) -> MUST suppress with NO_PITCH_FOOTAGE & 0 mistakes
    pipe.run_job(
        job_id=job_id,
        home_cluster_id=0,
        home_defending_side="left",
        start_time_s=0.0,
        end_time_s=2.5,
        sample_fps=10.0,
        use_yolo=False,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    intro_res = store.get_mistakes(job_id)
    assert intro_res["analysis_suppressed"] is True
    assert intro_res["suppression_reason"] == "NO_PITCH_FOOTAGE"
    assert intro_res["mistakes"] == []

    # 2. Full clip (00:00–00:12) -> intro frames filtered out, all timestamps >= 3.0s
    pipe.run_job(
        job_id=job_id,
        home_cluster_id=0,
        home_defending_side="left",
        start_time_s=0.0,
        end_time_s=12.0,
        sample_fps=10.0,
        use_yolo=False,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    full_res = store.get_mistakes(job_id)
    assert full_res.get("analysis_suppressed") is not True
    for m in full_res["mistakes"]:
        assert float(m["time_s"]) >= 3.0
    if full_res.get("simple_summary"):
        for ch in full_res["simple_summary"]["story_chapters"]:
            assert float(ch["time_s"]) >= 3.0
        assert float(full_res["simple_summary"]["plain_language_breakdown"]["primary_mistake"]["key_timestamp_s"]) >= 3.0

    # 3. Trimmed window starting after intro (00:04–00:12) -> all timestamps >= 4.0s
    pipe.run_job(
        job_id=job_id,
        home_cluster_id=0,
        home_defending_side="left",
        start_time_s=4.0,
        end_time_s=12.0,
        sample_fps=10.0,
        use_yolo=False,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
    )
    trim_res = store.get_mistakes(job_id)
    assert trim_res.get("analysis_suppressed") is not True
    for m in trim_res["mistakes"]:
        assert float(m["time_s"]) >= 4.0
    if trim_res.get("simple_summary"):
        for ch in trim_res["simple_summary"]["story_chapters"]:
            assert float(ch["time_s"]) >= 4.0
        assert float(trim_res["simple_summary"]["plain_language_breakdown"]["primary_mistake"]["key_timestamp_s"]) >= 4.0
