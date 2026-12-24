"""
Phase 12 Regression Tests — Real-Footage CV & Tracking Fixes:
1. Referee Lab outlier tagged 'Official' & excluded from roles + GoalConcededMistakeAnalyzer;
   penalty-box GK outlier preserved as defending team GK.
2. scan_team_defending_moments rejects close-up slow-motion replays (bbox_h > 0.28 * frame_h)
   and includes replay_filter_fallback=True safeguard when all segments are zoomed.
3. stitch_fragmented_tracks merges same-team tracks across short non-overlapping gaps (< 2.5m),
   while refusing overlapping, cross-team, >15-frame, or >2.5m splits.
4. Manual 4-point homography corners persist across /analyze reconfigure unless cleared.
"""

from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.modules.tactical_role_labels import assign_sequence_role_labels
from app.modules.video_ingestion.team_classifier import assign_track_teams
from app.modules.video_ingestion.tracker_pipeline import (
    scan_team_defending_moments,
    stitch_fragmented_tracks,
)
from app.modules.video_ingestion.video_store import VideoUploadStore


client = TestClient(app)


def test_referee_outlier_filtered_and_box_gk_preserved():
    home_lab = np.array([140.0, 120.0, 95.0], dtype=np.float32)   # sky blue
    away_lab = np.array([235.0, 128.0, 128.0], dtype=np.float32)  # white
    neon_ref_lab = np.array([200.0, 50.0, 210.0], dtype=np.float32)  # far outlier (> 38 deltaE)
    green_gk_lab = np.array([120.0, 60.0, 180.0], dtype=np.float32)  # far outlier (> 38 deltaE)

    assignments = assign_track_teams(
        track_torso_features={
            1: home_lab,
            2: away_lab,
            3: neon_ref_lab,  # outfield referee -> must become Official
            4: green_gk_lab,  # deepest in left penalty box -> must stay Home GK
        },
        clusters=[],
        home_cluster_id=0,
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        outlier_lab_threshold=38.0,
        track_median_positions={
            1: (22.0, 34.0),
            2: (30.0, 34.0),
            3: (42.0, 40.0),  # midfield / outfield
            4: (5.5, 34.0),   # left penalty box (deepest)
        },
        home_defending_side="left",
    )

    assert assignments[1]["team"] == "Home"
    assert assignments[2]["team"] == "Away"
    assert assignments[3]["team"] == "Official"
    assert assignments[4]["team"] == "Home"
    assert assignments[4]["is_goalkeeper"] is True

    # Ensure Official is strictly excluded from role labels and GoalConcededMistakeAnalyzer
    frames = []
    for i in range(10):
        frames.append(
            {
                "frame": i * 5,
                "time_s": round(i * 0.2, 2),
                "ball": {"x": 14.0, "y": 34.0, "vx": -1.0, "vy": 0.0},
                "home_players": [
                    {"player_id": "Home_1", "jersey_number": "1", "team": "Home", "x": 5.5, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_2", "jersey_number": "2", "team": "Home", "x": 16.0, "y": 24.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_3", "jersey_number": "3", "team": "Home", "x": 12.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_4", "jersey_number": "4", "team": "Home", "x": 16.5, "y": 44.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Official_99", "jersey_number": "REF", "team": "Official", "x": 20.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                ],
                "away_players": [
                    {"player_id": "Away_1", "jersey_number": "1", "team": "Away", "x": 14.0, "y": 33.0, "vx": -1.0, "vy": 0.0, "speed": 1.0},
                    {"player_id": "Official_98", "jersey_number": "REF", "team": "Official", "x": 25.0, "y": 40.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                ],
            }
        )

    roles = assign_sequence_role_labels(frames, defending_team="Home", defending_goal_x=0.0, goalkeeper_ids={"Home": "Home_1"})
    assert "Official_99" not in roles
    assert "Official_98" not in roles

    analyzer = GoalConcededMistakeAnalyzer()
    res = analyzer.analyze_conceded_goal(frames=frames, defending_team="Home", defending_goal_x=0.0)
    assert res["scorer_id"] is None or not res["scorer_id"].startswith("Official")
    for m in res["mistakes"]:
        assert all(not d.startswith("Official") for d in m["involved_defenders"])
        assert all(not a.startswith("Official") for a in m["involved_attackers"])


def _write_synthetic_two_shot_video(path: Path, fps: float = 5.0) -> None:
    """
    Shot 0 (0..6s): solid green background (wide-angle tactical shot).
    Shot 1 (6..12s): distinct dark-brown background (close-up replay angle).
    """
    w, h = 640, 360
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    # Shot 0: green pitch with blue Home (left) and red Away (right) small boxes
    for _ in range(int(fps * 6)):
        frame = np.full((h, w, 3), (45, 130, 50), dtype=np.uint8)
        cv2.rectangle(frame, (80, 140), (105, 195), (220, 120, 40), -1)   # Home 1 (bh=55, 15%)
        cv2.rectangle(frame, (120, 200), (145, 255), (220, 120, 40), -1)  # Home 2
        cv2.rectangle(frame, (190, 170), (215, 225), (40, 40, 220), -1)   # Away 1
        writer.write(frame)
    # Shot 1: close-up replay angle (distinct HSV hist via stadium top band + darker turf -> passes live pitch gate & triggers scene cut)
    for _ in range(int(fps * 6)):
        frame = np.full((h, w, 3), (30, 40, 110), dtype=np.uint8)
        frame[int(h * 0.42):, :] = (35, 115, 38)  # lower 58% green pitch (turf ratio > 0.25)
        cv2.rectangle(frame, (80, 60), (160, 240), (220, 120, 40), -1)    # Close-up Home 1 (bh=180, 50% > 28%)
        cv2.rectangle(frame, (180, 80), (260, 260), (220, 120, 40), -1)   # Close-up Home 2
        cv2.rectangle(frame, (280, 70), (360, 250), (40, 40, 220), -1)    # Close-up Away 1
        writer.write(frame)
    writer.release()


def test_scan_moments_rejects_closeup_replays(tmp_path):
    vid_path = tmp_path / "two_shots.mp4"
    _write_synthetic_two_shot_video(vid_path, fps=5.0)

    home_lab = cv2.cvtColor(np.uint8([[[220, 120, 40]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    away_lab = cv2.cvtColor(np.uint8([[[40, 40, 220]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)

    def _mock_det(frame):
        # Detect shot 0 (greenish) vs shot 1 (dark red/brown)
        mean_g = float(frame[:, :, 1].mean())
        if mean_g > 90:
            # Wide-angle players (height ratio = 55/360 = 0.153 <= 0.28)
            return [[80, 140, 105, 195], [120, 200, 145, 255], [190, 170, 215, 225]], None
        # Close-up replay players (height ratio = 180/360 = 0.50 > 0.28)
        return [[80, 60, 160, 240], [180, 80, 260, 260], [280, 70, 360, 250]], None

    moments, meta = scan_team_defending_moments(
        source_path=str(vid_path),
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_cluster_id=0,
        sample_fps=1.0,
        min_segment_s=3.0,
        use_yolo=False,
        detector_fn=_mock_det,
        return_meta=True,
    )

    assert meta["replay_filter_fallback"] is False
    assert len(moments) == 1
    assert moments[0]["start_time_s"] < 5.0
    assert moments[0]["median_bbox_height_ratio"] <= 0.28

    # Edge-case safeguard: if ALL segments are close-up (>0.28), fall back cleanly with flag
    def _all_closeup_det(_frame):
        return [[80, 60, 160, 240], [180, 80, 260, 260], [280, 70, 360, 250]], None

    fb_moments, fb_meta = scan_team_defending_moments(
        source_path=str(vid_path),
        home_lab_center=home_lab,
        away_lab_center=away_lab,
        home_cluster_id=0,
        sample_fps=1.0,
        min_segment_s=3.0,
        use_yolo=False,
        detector_fn=_all_closeup_det,
        return_meta=True,
    )
    assert fb_meta["replay_filter_fallback"] is True
    assert len(fb_moments) >= 1


def test_stitch_fragmented_tracks_rules():
    frames = [
        # Frame 0: Home_1 and Away_1
        {
            "frame": 0,
            "time_s": 0.0,
            "shot_id": 0,
            "home_players": [{"player_id": "Home_1", "jersey_number": "1", "team": "Home", "x": 20.0, "y": 30.0, "vx": 0.0, "vy": 0.0}],
            "away_players": [{"player_id": "Away_1", "jersey_number": "1", "team": "Away", "x": 40.0, "y": 30.0, "vx": 0.0, "vy": 0.0}],
            "officials": [{"player_id": "Official_9", "jersey_number": "REF", "team": "Official", "x": 50.0, "y": 34.0, "vx": 0.0, "vy": 0.0}],
            "pixel_boxes": {"Home_1": [1, 2, 3, 4]},
        },
        # Frame 10 (gap = 10 <= 15):
        # - Home_2 within 1.5m -> MUST merge into Home_1
        # - Home_3 far away (6m) -> MUST NOT merge
        # - Away_2 close to Home_1's pos (cross-team) -> MUST NOT merge into Home_1
        {
            "frame": 10,
            "time_s": 1.0,
            "shot_id": 0,
            "home_players": [
                {"player_id": "Home_2", "jersey_number": "2", "team": "Home", "x": 21.2, "y": 30.5, "vx": 0.0, "vy": 0.0},
                {"player_id": "Home_3", "jersey_number": "3", "team": "Home", "x": 26.0, "y": 30.0, "vx": 0.0, "vy": 0.0},
            ],
            "away_players": [
                {"player_id": "Away_2", "jersey_number": "2", "team": "Away", "x": 20.2, "y": 30.1, "vx": 0.0, "vy": 0.0},
            ],
            "pixel_boxes": {"Home_2": [5, 6, 7, 8]},
        },
        # Frame 30 (gap = 20 > 15 from Home_1/Home_2): MUST NOT merge
        {
            "frame": 30,
            "time_s": 3.0,
            "shot_id": 0,
            "home_players": [
                {"player_id": "Home_4", "jersey_number": "4", "team": "Home", "x": 21.3, "y": 30.6, "vx": 0.0, "vy": 0.0},
            ],
            "away_players": [],
        },
    ]

    stitched, count = stitch_fragmented_tracks(frames, max_gap_frames=15, max_dist_m=2.5)
    assert count == 1
    assert stitched[1]["home_players"][0]["player_id"] == "Home_1"
    assert stitched[1]["home_players"][0]["jersey_number"] == "1"
    assert "Home_1" in stitched[1]["pixel_boxes"]
    # Far player kept separate
    assert stitched[1]["home_players"][1]["player_id"] == "Home_3"
    # Cross-team kept separate
    assert stitched[1]["away_players"][0]["player_id"] == "Away_2"
    # Gap > 15 frames kept separate
    assert stitched[2]["home_players"][0]["player_id"] == "Home_4"


def test_manual_homography_corners_persist_across_reconfigure(tmp_path):
    from app.api import routes_video_ingestion as rvi

    temp_store = VideoUploadStore(base_dir=tmp_path / "uploads")
    job = temp_store.create_job("clip.mp4", title="Persist Corners Test")
    job_id = job["job_id"]
    temp_store.source_path(job_id).write_bytes(b"fake")
    temp_store.update_status(
        job_id,
        video_meta={"width": 1280, "height": 720, "fps": 25.0, "total_frames": 250, "duration_s": 10.0},
        clusters=[
            {"cluster_id": 0, "hex_color": "#3b82f6", "rgb": [59, 130, 246], "lab_center": [140.0, 125.0, 90.0], "sample_count": 4, "sample_boxes": []},
            {"cluster_id": 1, "hex_color": "#ef4444", "rgb": [239, 68, 68], "lab_center": [140.0, 190.0, 165.0], "sample_count": 4, "sample_boxes": []},
        ],
    )

    manual_cal = {
        "image_points": [[100.0, 100.0], [1180.0, 100.0], [1220.0, 680.0], [60.0, 680.0]],
        "pitch_points": [[0.0, 68.0], [105.0, 68.0], [105.0, 0.0], [0.0, 0.0]],
    }

    with patch.object(rvi, "default_video_store", temp_store), patch.object(rvi.pipeline, "run_job", return_value={}):
        # 1. Submit initial run with manual 4-point homography corners
        r1 = client.post(
            f"/api/video-uploads/jobs/{job_id}/analyze",
            json={
                "home_cluster_id": 0,
                "defending_team": "Home",
                "home_defending_side": "left",
                "calibration_points": manual_cal,
                "use_yolo": False,
            },
        )
        assert r1.status_code == 200
        assert r1.json()["manual_corners"] == manual_cal

        # 2. Reconfigure Home cluster WITHOUT sending calibration_points -> manual_corners must persist!
        r2 = client.post(
            f"/api/video-uploads/jobs/{job_id}/analyze",
            json={
                "home_cluster_id": 1,
                "defending_team": "Home",
                "home_defending_side": "right",
                "use_yolo": False,
            },
        )
        assert r2.status_code == 200
        assert r2.json()["manual_corners"] == manual_cal

        # 3. Explicitly reset to auto-calibration -> manual_corners becomes None
        r3 = client.post(
            f"/api/video-uploads/jobs/{job_id}/analyze",
            json={
                "home_cluster_id": 1,
                "defending_team": "Home",
                "home_defending_side": "right",
                "clear_manual_calibration": True,
                "use_yolo": False,
            },
        )
        assert r3.status_code == 200
        assert r3.json()["manual_corners"] is None
