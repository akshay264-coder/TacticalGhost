"""
Phase 2A Tests: Video Upload Store, Lab K-Means Team Classifier, Homography,
Tracker Pipeline, Multi-Match Sequence Integration, and Upload API Endpoints.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import HTTPException, UploadFile

from app.api import routes_sequences, routes_video_ingestion
from app.api.routes_analytics import (
    get_sequence_defensive_vulnerability,
    get_sequence_goal_mistakes,
    get_sequence_interactions,
    get_sequence_pressing,
)
from app.modules.video_ingestion.homography import PitchHomographyCalibrator
from app.modules.video_ingestion.team_classifier import (
    assign_track_teams,
    cluster_jersey_colors,
    extract_torso_lab_color,
)
from app.modules.video_ingestion.tracker_pipeline import (
    VideoTrackerPipeline,
    extract_video_metadata_and_preview,
)
from app.modules.video_ingestion.video_store import (
    UploadedVideoSequenceManager,
    VideoUploadStore,
)


def _create_synthetic_match_video(path: Path, num_frames: int = 20, fps: float = 25.0) -> Path:
    """Writes a clean synthetic pitch MP4 with 4 blue players (left) and 4 red players (right) plus a ball."""
    w, h = 640, 360
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
    assert writer.isOpened(), "Failed to create synthetic video file"

    blue_starts = [(110, 120), (140, 210), (200, 160), (230, 250)]
    red_starts = [(420, 130), (450, 220), (500, 150), (520, 240)]

    for i in range(num_frames):
        frame = np.full((h, w, 3), (45, 135, 55), dtype=np.uint8)  # green grass BGR
        # White pitch boundary markings
        cv2.rectangle(frame, (30, 30), (w - 30, h - 30), (235, 235, 235), 2)
        cv2.line(frame, (w // 2, 30), (w // 2, h - 30), (235, 235, 235), 2)

        # Draw 4 blue players (BGR: 220, 40, 20)
        for j, (bx, by) in enumerate(blue_starts):
            px = bx + i * 2
            py = by + (i % 3)
            cv2.rectangle(frame, (px, py), (px + 22, py + 48), (220, 40, 20), -1)

        # Draw 4 red players (BGR: 25, 30, 220)
        for j, (rx, ry) in enumerate(red_starts):
            px = rx - i * 2
            py = ry + (i % 3)
            cv2.rectangle(frame, (px, py), (px + 22, py + 48), (25, 30, 220), -1)

        # Draw white ball
        cv2.circle(frame, (320 + i * 3, 185), 5, (255, 255, 255), -1)
        writer.write(frame)

    writer.release()
    return path


def _synthetic_detector(frame_bgr: np.ndarray):
    """Deterministic BGR detector for synthetic match clip unit tests."""
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    # Blue mask
    m_blue = cv2.inRange(hsv, np.array([100, 120, 80]), np.array([135, 255, 255]))
    # Red mask (wraps around 0/180)
    m_red = cv2.inRange(hsv, np.array([0, 120, 80]), np.array([12, 255, 255])) | cv2.inRange(
        hsv, np.array([165, 120, 80]), np.array([180, 255, 255])
    )
    players = []
    for mask in (m_blue, m_red):
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            if cv2.contourArea(c) >= 150:
                x, y, bw, bh = cv2.boundingRect(c)
                players.append([float(x), float(y), float(x + bw), float(y + bh)])
    # White ball mask
    m_white = cv2.inRange(hsv, np.array([0, 0, 240]), np.array([180, 25, 255]))
    cnts_w, _ = cv2.findContours(m_white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ball_box = None
    for c in cnts_w:
        area = cv2.contourArea(c)
        if 20 <= area <= 200:
            x, y, bw, bh = cv2.boundingRect(c)
            ball_box = [float(x), float(y), float(x + bw), float(y + bh)]
            break
    return players, ball_box


# ---------------------------------------------------------------------------
# 1. VideoUploadStore Tests
# ---------------------------------------------------------------------------

def test_video_store_lifecycle_and_validation(tmp_path: Path):
    store = VideoUploadStore(base_dir=str(tmp_path))
    job = store.create_job(original_filename="clip.mp4", title="Test Clip", job_id="job001")
    assert job["job_id"] == "job001"
    assert job["status"] == "uploaded"
    assert job["sequence_id"] == "vid_job001"

    with pytest.raises(ValueError):
        store.update_status("job001", status="invalid_state")

    updated = store.update_status("job001", status="queued", progress_pct=5.0)
    assert updated["status"] == "queued"
    assert updated["progress_pct"] == 5.0

    # Not yet ready -> must not appear in ready sequences
    assert store.list_ready_sequences() == []
    assert store.get_sequence_and_manager("vid_job001") is None

    # Save tracking & mistakes and mark ready
    tracking_payload = {
        "start_frame": 0,
        "end_frame": 4,
        "total_frames": 2,
        "fps": 10.0,
        "pitch_dimensions": {"length": 105.0, "width": 68.0},
        "events": [],
        "frames": [
            {"frame": 0, "time_s": 0.0, "ball": {"x": 50.0, "y": 34.0, "vx": 0.0, "vy": 0.0}, "home_players": [], "away_players": []},
            {"frame": 4, "time_s": 0.4, "ball": {"x": 52.0, "y": 34.0, "vx": 5.0, "vy": 0.0}, "home_players": [], "away_players": []},
        ],
    }
    store.save_tracking("job001", tracking_payload)
    store.save_mistakes("job001", {"goal_frame": 4, "mistakes": []})
    store.update_status("job001", status="ready", progress_pct=100.0)

    ready = store.list_ready_sequences()
    assert len(ready) == 1
    assert ready[0]["sequence_id"] == "vid_job001"

    seq_meta, mgr = store.get_sequence_and_manager("vid_job001")
    assert isinstance(mgr, UploadedVideoSequenceManager)
    assert seq_meta["title"] == "Test Clip"
    assert mgr.get_sequence_tracking(0, 4)["total_frames"] == 2
    assert mgr.get_sequence_tracking(0, 2)["total_frames"] == 1
    assert mgr.get_mistakes()["goal_frame"] == 4

    assert store.delete_job("job001") is True
    assert store.get_status("job001") is None
    assert store.delete_job("job001") is False


# ---------------------------------------------------------------------------
# 2. Team Classifier Tests (HSV green masking + Lab K-Means)
# ---------------------------------------------------------------------------

def test_team_classifier_masks_grass_and_clusters_two_teams():
    h, w = 360, 640
    frame = np.full((h, w, 3), (45, 140, 55), dtype=np.uint8)  # green grass BGR

    blue_boxes = [
        [80, 120, 110, 180],
        [140, 130, 170, 190],
        [200, 125, 230, 185],
    ]
    red_boxes = [
        [380, 120, 410, 180],
        [440, 130, 470, 190],
        [500, 125, 530, 185],
    ]
    # Add grass border around torso inside boxes to confirm HSV grass mask ignores turf
    for bx in blue_boxes:
        cv2.rectangle(frame, (bx[0] + 6, bx[1] + 10), (bx[2] - 6, bx[3] - 20), (220, 45, 20), -1)
    for rx in red_boxes:
        cv2.rectangle(frame, (rx[0] + 6, rx[1] + 10), (rx[2] - 6, rx[3] - 20), (20, 35, 220), -1)

    clusters = cluster_jersey_colors(frame, blue_boxes + red_boxes, n_clusters=2)
    assert len(clusters) == 2
    assert sum(c["sample_count"] for c in clusters) == 6
    for c in clusters:
        assert c["hex_color"].startswith("#") and len(c["hex_color"]) == 7
        assert len(c["rgb"]) == 3
        assert len(c["sample_boxes"]) == 3
        for sb in c["sample_boxes"]:
            assert all(0.0 <= v <= 1.0 for v in sb["box_norm"])
            assert len(sb["box_px"]) == 4

    # One cluster should be predominantly blue (B > R) and the other predominantly red (R > B)
    r_minus_b = sorted(c["rgb"][0] - c["rgb"][2] for c in clusters)
    assert r_minus_b[0] < -80
    assert r_minus_b[1] > 80

    blue_feat = extract_torso_lab_color(frame, blue_boxes[0])
    red_feat = extract_torso_lab_color(frame, red_boxes[0])
    assert blue_feat is not None and red_feat is not None

    blue_cluster_id = min(clusters, key=lambda c: c["rgb"][0] - c["rgb"][2])["cluster_id"]
    red_cluster_id = 1 - blue_cluster_id

    assignments = assign_track_teams(
        {10: [blue_feat, blue_feat], 20: [red_feat]},
        clusters,
        home_cluster_id=blue_cluster_id,
    )
    assert assignments[10]["team"] == "Home"
    assert assignments[10]["cluster_id"] == blue_cluster_id
    assert assignments[20]["team"] == "Away"
    assert assignments[20]["cluster_id"] == red_cluster_id
    assert 0.5 <= assignments[10]["confidence"] <= 1.0

    # Flipping home_cluster_id swaps Home/Away labels cleanly
    flipped = assign_track_teams({10: blue_feat, 20: red_feat}, clusters, home_cluster_id=red_cluster_id)
    assert flipped[10]["team"] == "Away"
    assert flipped[20]["team"] == "Home"


# ---------------------------------------------------------------------------
# 3. Homography Tests
# ---------------------------------------------------------------------------

def test_homography_calibration_and_projection():
    cal = PitchHomographyCalibrator()
    with pytest.raises(ValueError):
        cal.fit([[0, 0], [10, 0], [10, 10]])

    info = cal.fit([[0, 0], [640, 0], [640, 360], [0, 360]])
    assert info["is_valid"] is True
    assert info["is_fallback"] is False
    assert info["reprojection_error_m"] < 0.01

    assert cal.project_point(0, 0) == (0.0, 68.0)
    assert cal.project_point(640, 360) == (105.0, 0.0)
    assert cal.project_point(320, 180) == (52.5, 34.0)
    # Foot-point uses bottom-center ((x1+x2)/2, y2)
    assert cal.project_foot_point([300, 100, 340, 180]) == (52.5, 34.0)

    cal_fb = PitchHomographyCalibrator()
    fb_info = cal_fb.fit_default_trapezoid(640, 360)
    assert fb_info["is_fallback"] is True
    fx, fy = cal_fb.project_point(320, 200)
    assert 0.0 <= fx <= 105.0 and 0.0 <= fy <= 68.0


# ---------------------------------------------------------------------------
# 4. End-to-End Pipeline + First-Class Sequence / Analytics Integration
# ---------------------------------------------------------------------------

def test_pipeline_end_to_end_and_analytics_integration(tmp_path: Path, monkeypatch):
    store = VideoUploadStore(base_dir=str(tmp_path))
    job = store.create_job(original_filename="synthetic.mp4", title="Synthetic Test Clip")
    job_id = job["job_id"]
    source_path = store.source_path(job_id)
    preview_path = store.preview_path(job_id)

    _create_synthetic_match_video(source_path, num_frames=16, fps=25.0)
    meta, clusters, backend = extract_video_metadata_and_preview(
        source_path=str(source_path),
        preview_path=str(preview_path),
        detector_fn=_synthetic_detector,
    )
    assert preview_path.exists()
    assert meta["width"] == 640 and meta["height"] == 360
    assert len(clusters) == 2
    assert backend == "custom"

    store.update_status(job_id, video_meta=meta, clusters=clusters, detector_backend=backend)

    # Pick blue cluster as Home
    blue_cid = min(clusters, key=lambda c: c["rgb"][0] - c["rgb"][2])["cluster_id"]
    pipeline = VideoTrackerPipeline(store=store)
    final_status = pipeline.run_job(
        job_id=job_id,
        home_cluster_id=blue_cid,
        defending_team="Home",
        home_defending_side="right",
        goal_timestamp_s=0.32,
        sample_fps=12.5,
        detector_fn=_synthetic_detector,
    )
    assert final_status["status"] == "ready"
    assert final_status["progress_pct"] == 100.0
    assert final_status["calibration"]["is_fallback"] is True

    tracking = store.get_tracking(job_id)
    assert tracking is not None
    assert tracking["total_frames"] >= 6
    f0 = tracking["frames"][0]
    assert len(f0["home_players"]) == 4
    assert len(f0["away_players"]) == 4
    assert "pixel_boxes" in f0 and len(f0["pixel_boxes"]) == 8
    assert "pixel_boxes_norm" in f0

    mistakes = store.get_mistakes(job_id)
    assert mistakes is not None
    assert mistakes["defending_goal_x"] == 105.0
    assert mistakes["goal_x_inferred"] is False
    assert "mistakes" in mistakes and "max_counterfactual_reduction_pct" in mistakes

    # Wire temporary store into routes_sequences and verify ALL analytics routes work on vid_{job_id}
    monkeypatch.setattr(routes_sequences, "default_video_store", store)
    seq_id = f"vid_{job_id}"

    all_seqs = routes_sequences.list_sequences()
    assert any(s["sequence_id"] == seq_id for s in all_seqs)

    details = routes_sequences.get_sequence_details(seq_id)
    assert details["source"] == "video_upload"

    tr_res = routes_sequences.get_sequence_tracking_data(seq_id)
    assert tr_res["tracking"]["total_frames"] == tracking["total_frames"]

    dv = get_sequence_defensive_vulnerability(seq_id, frame=f0["frame"])
    assert dv["frame"] == f0["frame"]

    pr = get_sequence_pressing(seq_id, frame=f0["frame"])
    assert "pressure" in pr

    pi = get_sequence_interactions(seq_id, frame=f0["frame"])
    assert "passing_options" in pi

    gm = get_sequence_goal_mistakes(seq_id)
    assert gm["sequence_id"] == seq_id
    assert gm["analysis"]["defending_team"] == "Home"
    assert gm["analysis"]["defending_goal_x"] == 105.0

    # Phase 3B: Switching defending_team to Away must dynamically recompute (never return cached Home mistakes)
    # and automatically flip defending_goal_x from 105.0 to 0.0
    gm_away = get_sequence_goal_mistakes(seq_id, defending_team="Away")
    assert gm_away["analysis"]["defending_team"] == "Away"
    assert gm_away["analysis"]["defending_goal_x"] == 0.0
    assert gm_away["analysis"]["summary"] != gm["analysis"]["summary"]
    for m in gm["analysis"]["mistakes"]:
        assert all(pid.startswith("Home_") for pid in m["involved_defenders"])
        assert ":" in m["timestamp_label"]
    for m in gm_away["analysis"]["mistakes"]:
        assert all(pid.startswith("Away_") for pid in m["involved_defenders"])
        assert ":" in m["timestamp_label"]
    assert gm["analysis"]["escape_breakdown"] is not None
    assert len(gm["analysis"]["escape_breakdown"]["timeline_steps"]) == 3


# ---------------------------------------------------------------------------
# 5. FastAPI Upload Route Handler Tests
# ---------------------------------------------------------------------------

def test_upload_routes_handlers(tmp_path: Path, monkeypatch):
    store = VideoUploadStore(base_dir=str(tmp_path))
    monkeypatch.setattr(routes_video_ingestion, "default_video_store", store)

    # Reject unsupported extension
    bad_upload = UploadFile(filename="clip.avi", file=io.BytesIO(b"not a video"))
    with pytest.raises(HTTPException) as exc:
        routes_video_ingestion.upload_video_clip(file=bad_upload, title=None, use_yolo=False)
    assert exc.value.status_code == 400

    # Valid synthetic MP4 upload
    vid_path = _create_synthetic_match_video(tmp_path / "sample.mp4", num_frames=10, fps=25.0)
    with open(vid_path, "rb") as fh:
        good_upload = UploadFile(filename="sample.mp4", file=io.BytesIO(fh.read()))
    res = routes_video_ingestion.upload_video_clip(file=good_upload, title="API Test Clip", use_yolo=False)
    assert res["status"] == "uploaded"
    assert res["sequence_id"].startswith("vid_")
    jid = res["job_id"]

    assert len(routes_video_ingestion.list_video_upload_jobs()) == 1
    assert routes_video_ingestion.get_video_upload_job(jid)["job_id"] == jid
    assert routes_video_ingestion.get_video_preview_image(jid).path.endswith("preview.jpg")
    assert routes_video_ingestion.get_video_source_file(jid).path.endswith("source.mp4")

    del_res = routes_video_ingestion.delete_video_upload_job(jid)
    assert del_res == {"deleted": True, "job_id": jid}

    with pytest.raises(HTTPException) as exc404:
        routes_video_ingestion.get_video_upload_job(jid)
    assert exc404.value.status_code == 404


# ---------------------------------------------------------------------------
# 6. Phase 3A Tests: Turf Masking, Outlier Filtering, Clip Window & /preview-window
# ---------------------------------------------------------------------------

def test_non_turf_box_filtering_and_outlier_exclusion():
    from app.modules.video_ingestion.tracker_pipeline import (
        filter_non_turf_boxes,
        is_foot_on_turf,
        resolve_clip_window,
    )

    h, w = 360, 640
    frame = np.full((h, w, 3), (45, 140, 55), dtype=np.uint8)  # green turf
    # Top 80px = dark blue/black crowd/LED ad board (non-turf)
    frame[0:80, :] = (25, 25, 30)

    crowd_box = [100, 10, 125, 65]   # feet on non-turf
    player_box = [200, 150, 225, 210]  # feet on green turf

    assert is_foot_on_turf(frame, crowd_box) is False
    assert is_foot_on_turf(frame, player_box) is True
    kept = filter_non_turf_boxes(frame, [crowd_box, player_box])
    assert len(kept) == 1
    assert kept[0] == [200.0, 150.0, 225.0, 210.0]

    # Referee / bright-yellow outlier must not pull Blue/Red outfield centroids
    blue_boxes = [[60 + i * 40, 120, 88 + i * 40, 180] for i in range(4)]
    red_boxes = [[300 + i * 40, 120, 328 + i * 40, 180] for i in range(4)]
    ref_box = [520, 120, 548, 180]
    for bx in blue_boxes:
        cv2.rectangle(frame, (bx[0], bx[1]), (bx[2], bx[3]), (220, 40, 20), -1)
    for rx in red_boxes:
        cv2.rectangle(frame, (rx[0], rx[1]), (rx[2], rx[3]), (20, 30, 220), -1)
    cv2.rectangle(frame, (ref_box[0], ref_box[1]), (ref_box[2], ref_box[3]), (20, 240, 240), -1)  # yellow ref

    clusters = cluster_jersey_colors(frame, blue_boxes + red_boxes + [ref_box], n_clusters=2)
    assert len(clusters) == 2
    assert sum(c["sample_count"] for c in clusters) == 8  # yellow ref excluded

    # Clip window validation
    assert resolve_clip_window(60.0) == (0.0, 25.0)
    assert resolve_clip_window(20.0) == (0.0, 20.0)
    assert resolve_clip_window(60.0, 10.0, 40.0) == (10.0, 40.0)
    with pytest.raises(ValueError):
        resolve_clip_window(60.0, 0.0, 50.0)  # exceeds max 45s
    with pytest.raises(ValueError):
        resolve_clip_window(20.0, 10.0, 5.0)   # end <= start


def test_preview_window_endpoint_and_clip_window_slicing(tmp_path: Path, monkeypatch):
    store = VideoUploadStore(base_dir=str(tmp_path))
    monkeypatch.setattr(routes_video_ingestion, "default_video_store", store)

    job = store.create_job(original_filename="window.mp4", title="Window Test")
    jid = job["job_id"]
    vid_path = _create_synthetic_match_video(store.source_path(jid), num_frames=50, fps=25.0)  # 2.0s

    # Call /preview-window with use_yolo=False for fast deterministic test
    req = routes_video_ingestion.PreviewWindowRequest(
        start_time_s=0.4,
        end_time_s=1.4,
        preview_time_s=0.8,
        use_yolo=False,
    )
    updated = routes_video_ingestion.refresh_video_preview_window(jid, req)
    assert updated["clip_window"] == {"start_time_s": 0.4, "end_time_s": 1.4}
    assert store.preview_path(jid).exists()
    assert len(updated["clusters"]) == 2

    # Pipeline slicing must track ONLY frames inside [0.4, 1.4] while preserving original time_s
    pipeline = VideoTrackerPipeline(store=store)
    final_status = pipeline.run_job(
        job_id=jid,
        home_cluster_id=0,
        defending_team="Home",
        start_time_s=0.4,
        end_time_s=1.4,
        sample_fps=12.5,
        use_yolo=False,
        detector_fn=_synthetic_detector,
    )
    assert final_status["status"] == "ready"
    tracking = store.get_tracking(jid)
    assert tracking is not None
    assert tracking["frames"][0]["time_s"] >= 0.39
    assert tracking["frames"][-1]["time_s"] <= 1.41
    assert tracking["frames"][0]["frame"] >= 10


# ---------------------------------------------------------------------------
# 7. Phase 4 Tests: Defending-Half Auto-Calibration & Scene-Cut Isolation
# ---------------------------------------------------------------------------

def test_defending_half_auto_calibration_and_scene_cut_isolation():
    from app.modules.video_ingestion.tracker_pipeline import (
        compute_hsv_hist,
        is_scene_cut,
        isolate_goal_shot_frames,
    )

    # Right defending-half auto-trapezoid maps center frame into [47, 105] (< 35m from x=105 goal)
    cal_r = PitchHomographyCalibrator()
    info_r = cal_r.fit_defending_half_trapezoid(1280, 720, "right")
    assert info_r["is_fallback"] is True
    assert info_r["calibrated_region"] == "right_half"
    rx, _ = cal_r.project_point(900, 420)
    assert 47.0 <= rx <= 105.0
    assert (105.0 - rx) < 35.0

    # Left defending-half auto-trapezoid maps into [0, 58]
    cal_l = PitchHomographyCalibrator()
    info_l = cal_l.fit_defending_half_trapezoid(1280, 720, "left")
    assert info_l["calibrated_region"] == "left_half"
    lx, _ = cal_l.project_point(320, 420)
    assert 0.0 <= lx <= 58.0

    # Scene-cut histogram correlation check
    green_frame = np.full((180, 320, 3), (45, 140, 55), dtype=np.uint8)
    red_replay = np.full((180, 320, 3), (20, 25, 220), dtype=np.uint8)
    h1 = compute_hsv_hist(green_frame)
    h2 = compute_hsv_hist(green_frame.copy())
    h3 = compute_hsv_hist(red_replay)
    assert is_scene_cut(h1, h2) is False
    assert is_scene_cut(h1, h3) is True

    # Continuous shot isolation drops earlier replay shot_id=0 and keeps only shot_id=1 within 12s
    mixed = [
        {"frame": 10, "time_s": 1.0, "shot_id": 0},
        {"frame": 50, "time_s": 5.0, "shot_id": 0},
        {"frame": 100, "time_s": 10.0, "shot_id": 1},
        {"frame": 250, "time_s": 25.0, "shot_id": 1},
        {"frame": 280, "time_s": 28.0, "shot_id": 1},
    ]
    isolated = isolate_goal_shot_frames(mixed, goal_frame=280, max_lookback_s=12.0)
    assert all(f["shot_id"] == 1 for f in isolated)
    assert [f["frame"] for f in isolated] == [250, 280]


# ---------------------------------------------------------------------------
# 8. Phase 8 Tests: Lab-Locked Reconfigure Run IDs & Moment Scanner
# ---------------------------------------------------------------------------

def _create_two_segment_defending_video(path: Path, fps: float = 2.0) -> Path:
    """
    Creates a 12s (24-frame @ 2fps) 2-segment video:
      - Segment 1 (0s-6s): Blue pinned deep LEFT, Red pressing high on left-center.
      - Segment 2 (6s-12s): Scene cut (different pitch tint), Red pinned deep RIGHT, Blue pressing high on right-center.
    """
    w, h = 640, 360
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
    assert writer.isOpened()

    # Segment 1: green pitch, Blue left (x=45..165), Red attacking (x=195..295)
    blue_s1 = [(45, 110), (75, 190), (115, 130), (145, 220)]
    red_s1 = [(195, 120), (225, 200), (255, 140), (285, 210)]
    for i in range(12):
        frame = np.full((h, w, 3), (45, 145, 55), dtype=np.uint8)
        for bx, by in blue_s1:
            cv2.rectangle(frame, (bx, by), (bx + 24, by + 50), (220, 40, 20), -1)
        for rx, ry in red_s1:
            cv2.rectangle(frame, (rx, ry), (rx + 24, ry + 50), (20, 30, 220), -1)
        writer.write(frame)

    # Segment 2: teal-shifted turf (triggers HSV scene cut vs Segment 1),
    # Red pinned deep right (x=465..585), Blue attacking (x=340..440)
    blue_s2 = [(340, 120), (370, 200), (400, 140), (430, 210)]
    red_s2 = [(465, 110), (495, 190), (535, 130), (565, 220)]
    for i in range(12):
        frame = np.full((h, w, 3), (120, 135, 35), dtype=np.uint8)
        for bx, by in blue_s2:
            cv2.rectangle(frame, (bx, by), (bx + 24, by + 50), (220, 40, 20), -1)
        for rx, ry in red_s2:
            cv2.rectangle(frame, (rx, ry), (rx + 24, ry + 50), (20, 30, 220), -1)
        writer.write(frame)

    writer.release()
    return path


def test_reconfigure_home_cluster_swaps_teams_and_new_run_id(tmp_path: Path, monkeypatch):
    from fastapi import BackgroundTasks
    from app.modules.video_ingestion.team_classifier import resolve_team_lab_centers

    store = VideoUploadStore(base_dir=str(tmp_path))
    pipeline = VideoTrackerPipeline(store=store)
    monkeypatch.setattr(routes_video_ingestion, "default_video_store", store)
    monkeypatch.setattr(routes_video_ingestion, "pipeline", pipeline)

    job = store.create_job(original_filename="reconfig.mp4", title="Reconfigure Test")
    jid = job["job_id"]
    _create_synthetic_match_video(store.source_path(jid), num_frames=16, fps=25.0)
    meta, clusters, backend = extract_video_metadata_and_preview(
        source_path=str(store.source_path(jid)),
        preview_path=str(store.preview_path(jid)),
        detector_fn=_synthetic_detector,
    )
    store.update_status(jid, video_meta=meta, clusters=clusters, detector_backend=backend)

    blue_cid = min(clusters, key=lambda c: c["rgb"][0] - c["rgb"][2])["cluster_id"]
    red_cid = 1 - blue_cid

    # Run 1: Blue as Home defending left
    bg1 = BackgroundTasks()
    req1 = routes_video_ingestion.AnalyzeVideoRequest(
        home_cluster_id=blue_cid,
        defending_team="Home",
        home_defending_side="left",
        sample_fps=12.5,
        use_yolo=False,
    )
    resp1 = routes_video_ingestion.analyze_video_upload_job(jid, req1, bg1)
    assert resp1["status"] == "queued"
    assert resp1["progress_pct"] == 0.0
    run_id_1 = resp1["analysis_run_id"]
    assert run_id_1 is not None
    assert not store.tracking_path(jid).exists()
    assert not store.mistakes_path(jid).exists()

    h_lab_1, a_lab_1 = resolve_team_lab_centers(clusters, blue_cid)
    pipeline.run_job(
        job_id=jid,
        home_cluster_id=blue_cid,
        defending_team="Home",
        home_defending_side="left",
        sample_fps=12.5,
        use_yolo=False,
        detector_fn=_synthetic_detector,
        analysis_run_id=run_id_1,
        home_lab_center=h_lab_1,
        away_lab_center=a_lab_1,
    )
    tr1 = store.get_tracking(jid)
    mk1 = store.get_mistakes(jid)
    assert tr1 is not None and mk1 is not None
    assert tr1["analysis_run_id"] == run_id_1
    home_x1 = sorted(round(b[0], 1) for pid, b in tr1["frames"][0]["pixel_boxes"].items() if pid.startswith("Home_"))
    away_x1 = sorted(round(b[0], 1) for pid, b in tr1["frames"][0]["pixel_boxes"].items() if pid.startswith("Away_"))

    # Run 2: Flip to Red as Home defending right on the SAME job_id
    bg2 = BackgroundTasks()
    req2 = routes_video_ingestion.AnalyzeVideoRequest(
        home_cluster_id=red_cid,
        defending_team="Home",
        home_defending_side="right",
        sample_fps=12.5,
        use_yolo=False,
    )
    resp2 = routes_video_ingestion.analyze_video_upload_job(jid, req2, bg2)
    run_id_2 = resp2["analysis_run_id"]
    assert run_id_2 is not None and run_id_2 != run_id_1
    # Stale tracking & mistakes must be deleted synchronously BEFORE run 2 executes
    assert not store.tracking_path(jid).exists()
    assert not store.mistakes_path(jid).exists()

    h_lab_2, a_lab_2 = resolve_team_lab_centers(clusters, red_cid)
    pipeline.run_job(
        job_id=jid,
        home_cluster_id=red_cid,
        defending_team="Home",
        home_defending_side="right",
        sample_fps=12.5,
        use_yolo=False,
        detector_fn=_synthetic_detector,
        analysis_run_id=run_id_2,
        home_lab_center=h_lab_2,
        away_lab_center=a_lab_2,
    )
    tr2 = store.get_tracking(jid)
    mk2 = store.get_mistakes(jid)
    assert tr2 is not None and mk2 is not None
    assert tr2["analysis_run_id"] == run_id_2

    home_x2 = sorted(round(b[0], 1) for pid, b in tr2["frames"][0]["pixel_boxes"].items() if pid.startswith("Home_"))
    away_x2 = sorted(round(b[0], 1) for pid, b in tr2["frames"][0]["pixel_boxes"].items() if pid.startswith("Away_"))

    # Exact swap verified: Home pixel boxes in run 2 == Away pixel boxes in run 1
    assert home_x2 == away_x1
    assert away_x2 == home_x1
    # Distinct mistakes analysis verified
    assert mk1["defending_goal_x"] == 0.0
    assert mk2["defending_goal_x"] == 105.0
    assert mk1["analysis_run_id"] != mk2["analysis_run_id"]
    assert mk1["summary"] != mk2["summary"]


def test_scan_moments_ranks_distinct_windows_for_each_team(tmp_path: Path):
    from app.modules.video_ingestion.tracker_pipeline import scan_team_defending_moments

    vid_path = _create_two_segment_defending_video(tmp_path / "two_seg.mp4", fps=2.0)

    # Known BGR -> Lab for Blue (220, 40, 20) and Red (20, 30, 220)
    blue_lab = cv2.cvtColor(np.uint8([[[220, 40, 20]]]), cv2.COLOR_BGR2LAB).reshape(3).astype(float).tolist()
    red_lab = cv2.cvtColor(np.uint8([[[20, 30, 220]]]), cv2.COLOR_BGR2LAB).reshape(3).astype(float).tolist()

    # Blue as Home -> should surface Segment 1 (0s-6s, pinned on LEFT)
    blue_moments = scan_team_defending_moments(
        source_path=str(vid_path),
        home_lab_center=blue_lab,
        away_lab_center=red_lab,
        home_cluster_id=0,
        sample_fps=0.5,
        min_segment_s=4.0,
        use_yolo=False,
        detector_fn=_synthetic_detector,
    )
    assert len(blue_moments) >= 1
    assert blue_moments[0]["inferred_home_defending_side"] == "left"
    assert blue_moments[0]["start_time_s"] < 6.0

    # Red as Home -> should surface Segment 2 (6s-12s, pinned on RIGHT)
    red_moments = scan_team_defending_moments(
        source_path=str(vid_path),
        home_lab_center=red_lab,
        away_lab_center=blue_lab,
        home_cluster_id=1,
        sample_fps=0.5,
        min_segment_s=4.0,
        use_yolo=False,
        detector_fn=_synthetic_detector,
    )
    assert len(red_moments) >= 1
    assert red_moments[0]["inferred_home_defending_side"] == "right"
    assert red_moments[0]["start_time_s"] >= 5.5
    assert blue_moments[0]["timestamp_range_label"] != red_moments[0]["timestamp_range_label"]


# ---------------------------------------------------------------------------
# 9. Phase 10 Tests: Camera Pan Compensation, Ball Kalman & 1-Click Demo Clip
# ---------------------------------------------------------------------------

def test_camera_motion_compensator_tracks_shift_and_resets():
    from app.modules.video_ingestion.homography import CameraMotionCompensator

    h, w = 240, 320
    base = np.full((h, w, 3), (45, 130, 55), dtype=np.uint8)
    # Add high-contrast stationary pitch line corners & markings
    rng = np.random.default_rng(42)
    for _ in range(45):
        cx, cy = int(rng.integers(25, w - 25)), int(rng.integers(25, h - 25))
        cv2.circle(base, (cx, cy), 4, (230, 230, 230), -1)

    # Shift image right by +8 pixels
    M = np.float32([[1, 0, 8], [0, 1, 0]])
    shifted = cv2.warpAffine(base, M, (w, h), borderValue=(45, 130, 55))

    comp = CameraMotionCompensator(max_shift_ratio=0.35)
    dx0, dy0 = comp.update(base)
    assert (dx0, dy0) == (0.0, 0.0)

    dx1, dy1 = comp.update(shifted)
    assert 4.0 <= dx1 <= 12.0
    assert abs(dy1) <= 3.0
    # Safety clamp never exceeds max_shift_ratio * frame width
    assert abs(dx1) <= w * 0.35

    comp.reset()
    assert (comp.cum_dx, comp.cum_dy) == (0.0, 0.0)


def test_ball_kalman_tracker_bridges_short_dropouts_and_expires():
    from app.modules.video_ingestion.tracker_pipeline import BallKalmanTracker

    kf = BallKalmanTracker(fps=10.0, max_dropout_frames=12)
    # Seed moving ball along +x at 1m per step (10 m/s)
    for i in range(6):
        bx, by, _, _, interp = kf.step(20.0 + i * 1.0, 34.0)
        assert bx is not None and by is not None
        assert interp is False

    # Drop 4 frames -> Kalman bridges smoothly with interpolated=True
    bridged_xs = []
    for _ in range(4):
        bx, by, _, _, interp = kf.step(None, None)
        assert bx is not None and by is not None
        assert interp is True
        bridged_xs.append(bx)
    assert bridged_xs[-1] > 25.0

    # Continue dropping beyond 12 total missed frames -> expires cleanly to None
    last_x = None
    for _ in range(10):
        last_x, _, _, _, _ = kf.step(None, None)
    assert last_x is None


def test_demo_clip_endpoint_returns_ready_analyzed_job(tmp_path: Path, monkeypatch):
    store = VideoUploadStore(base_dir=str(tmp_path))
    pipeline = VideoTrackerPipeline(store=store)
    monkeypatch.setattr(routes_video_ingestion, "default_video_store", store)
    monkeypatch.setattr(routes_video_ingestion, "pipeline", pipeline)

    job = routes_video_ingestion.create_or_load_demo_clip()
    assert job["job_id"] == "demo_broadcast_goal"
    assert job["status"] == "ready"
    assert job["home_defending_side"] == "left"
    assert store.source_path("demo_broadcast_goal").exists()

    tracking = store.get_tracking("demo_broadcast_goal")
    assert tracking is not None and tracking["total_frames"] >= 10
    assert "player_role_labels" in tracking
    assert "ball_interpolated" in tracking["frames"][0]["ball"]

    mistakes = store.get_mistakes("demo_broadcast_goal")
    assert mistakes is not None
    assert mistakes.get("model_meta", {}).get("model_type") == "calibrated_logistic_xg"
    # Second call reuses cached ready job instantaneously
    cached = routes_video_ingestion.create_or_load_demo_clip()
    assert cached["analysis_run_id"] == job["analysis_run_id"]


# ---------------------------------------------------------------------------
# 10. Phase 10B Tests: 4-DoF Pan/Zoom Warp, Kalman Ball ROI & YOLOv8s Allowlist
# ---------------------------------------------------------------------------

def test_camera_motion_compensator_4dof_pan_and_zoom_warp():
    from app.modules.video_ingestion.homography import CameraMotionCompensator, PitchHomographyCalibrator

    h, w = 360, 640
    base = np.full((h, w, 3), (45, 130, 55), dtype=np.uint8)
    rng = np.random.default_rng(7)
    for _ in range(90):
        cx, cy = int(rng.integers(30, w - 30)), int(rng.integers(30, h - 30))
        cv2.circle(base, (cx, cy), 4, (235, 235, 235), -1)

    # Apply synthetic zoom (1.05x) around center + translation (+10, -4)
    center = (w / 2.0, h / 2.0)
    M_zoom = cv2.getRotationMatrix2D(center, 0.0, 1.05)
    M_zoom[0, 2] += 10.0
    M_zoom[1, 2] -= 4.0
    warped = cv2.warpAffine(base, M_zoom, (w, h), borderValue=(45, 130, 55))

    cal = PitchHomographyCalibrator()
    cal.fit([[0, 0], [w, 0], [w, h], [0, h]])

    comp = CameraMotionCompensator(max_shift_ratio=0.35)
    comp.update(base)
    dx, dy = comp.update(warped)
    assert 6.0 <= dx <= 14.0
    assert -8.0 <= dy <= 0.0
    assert 0.90 <= comp.cum_scale <= 1.02  # inverse zoom ~= 1/1.05 (~0.952)

    # Confirm warped homography maps a landmark moved by M_zoom back close to its anchor pitch coord
    anchor_pt = np.array([200.0, 140.0])
    moved_pt = (M_zoom @ np.array([anchor_pt[0], anchor_pt[1], 1.0]))
    base_xy = cal.project_point(anchor_pt[0], anchor_pt[1])
    warped_xy = comp.project_point(cal.H, float(moved_pt[0]), float(moved_pt[1]))
    assert abs(warped_xy[0] - base_xy[0]) < 2.0
    assert abs(warped_xy[1] - base_xy[1]) < 2.0

    # Reset clears M_cum to identity cleanly
    comp.reset()
    assert np.allclose(comp.M_cum, np.eye(3))
    assert comp.cum_scale == 1.0


def test_detect_ball_in_kalman_roi_recovers_small_white_ball():
    from app.modules.video_ingestion.tracker_pipeline import detect_ball_in_kalman_roi

    h, w = 360, 640
    frame = np.full((h, w, 3), (45, 135, 55), dtype=np.uint8)
    # Draw small bright circular white ball at (310, 190)
    cv2.circle(frame, (310, 190), 5, (250, 250, 250), -1)
    # Draw unrelated bright circle far outside ROI at (80, 80)
    cv2.circle(frame, (80, 80), 5, (250, 250, 250), -1)
    # Draw a white player box near predicted ROI to confirm player exclusion
    player_box = [270, 160, 295, 220]
    cv2.rectangle(frame, (270, 160), (295, 220), (245, 245, 245), -1)

    recovered = detect_ball_in_kalman_roi(
        frame, predicted_px=(305.0, 188.0), radius_px=48, exclude_boxes=[player_box]
    )
    assert recovered is not None
    rx = (recovered[0] + recovered[2]) / 2.0
    ry = (recovered[1] + recovered[3]) / 2.0
    assert abs(rx - 310.0) <= 4.0
    assert abs(ry - 190.0) <= 4.0

    # Empty ROI far from ball returns None
    assert detect_ball_in_kalman_roi(frame, predicted_px=(520.0, 280.0), radius_px=40) is None


def test_yolo_model_allowlist_validation(tmp_path: Path, monkeypatch):
    from app.modules.video_ingestion.tracker_pipeline import validate_yolo_model

    assert validate_yolo_model("yolov8n.pt") == "yolov8n.pt"
    assert validate_yolo_model("yolov8s.pt") == "yolov8s.pt"
    with pytest.raises(ValueError):
        validate_yolo_model("../evil.pt")

    store = VideoUploadStore(base_dir=str(tmp_path))
    monkeypatch.setattr(routes_video_ingestion, "default_video_store", store)
    bad_upload = UploadFile(filename="clip.mp4", file=io.BytesIO(b"fake"))
    with pytest.raises(HTTPException) as exc:
        routes_video_ingestion.upload_video_clip(
            file=bad_upload, title=None, use_yolo=True, yolo_model="../evil.pt"
        )
    assert exc.value.status_code == 400

    # Request models accept yolov8s.pt cleanly
    req = routes_video_ingestion.AnalyzeVideoRequest(yolo_model="yolov8s.pt")
    assert req.yolo_model == "yolov8s.pt"
