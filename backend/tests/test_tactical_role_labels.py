"""
Phase 9 Tests: Deterministic Spatial Tactical Role Labels.

Verifies:
- Left/Right orientation flips accurately between own_goal_x=0.0 and own_goal_x=105.0.
- Duplicate central defenders split cleanly into Left Center-Back (LCB) / Right Center-Back (RCB).
- GoalConcededMistakeAnalyzer(use_tactical_roles=True) eliminates raw tracker IDs
  (#52, #28, Home_52, Away_28) from simple_summary, tactical_story, and approach_to_goal_story.
- VideoTrackerPipeline stamps display_label & short_role on vid_* frames, and
  GoalMistakeReportGenerator renders role labels on vid_* PDF/HTML dossiers.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import cv2
import numpy as np

from app.api import routes_sequences
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.modules.tactical_role_labels import assign_sequence_role_labels
from app.modules.video_ingestion.tracker_pipeline import (
    VideoTrackerPipeline,
    extract_video_metadata_and_preview,
)
from app.modules.video_ingestion.video_store import VideoUploadStore
from app.reporting.generators.goal_mistake_report import GoalMistakeReportGenerator


def _make_player(pid: str, team: str, x: float, y: float, vx: float = 0.0, vy: float = 0.0):
    return {
        "player_id": pid,
        "jersey_number": pid.split("_")[-1],
        "team": team,
        "x": float(x),
        "y": float(y),
        "vx": float(vx),
        "vy": float(vy),
        "speed": float(np.hypot(vx, vy)),
        "acceleration": 0.0,
    }


def _build_full_synthetic_goal_frames(defending_goal_x: float = 0.0):
    """Creates a realistic multi-frame sequence with arbitrary ByteTrack IDs (Home_52, Away_28, etc.)."""
    frames = []
    for i in range(12):
        t = round(i * 0.2, 2)
        home = [
            _make_player("Home_99", "Home", 4.0, 34.0),       # GK
            _make_player("Home_52", "Home", 16.0, 56.0),      # Left-Back when own_goal=0, Right-Back when 105
            _make_player("Home_44", "Home", 15.0, 39.0),      # LCB (when 0) / RCB (when 105)
            _make_player("Home_41", "Home", 15.0, 29.0 + i * 0.35),  # RCB drifting away slightly
            _make_player("Home_37", "Home", 16.0, 12.0),      # Right-Back (when 0) / Left-Back (when 105)
            _make_player("Home_61", "Home", 30.0, 34.0),      # Holding Midfielder
            _make_player("Home_72", "Home", 36.0, 48.0),      # LM
            _make_player("Home_78", "Home", 38.0, 20.0),      # RM
        ]
        away = [
            _make_player("Away_28", "Away", 18.0 - i * 0.25, 29.0, vx=-1.5, vy=0.0),  # Scorer
            _make_player("Away_19", "Away", 24.0, 44.0, vx=-1.0, vy=-0.5),
            _make_player("Away_33", "Away", 35.0, 34.0),
            _make_player("Away_81", "Away", 95.0, 34.0),  # Away GK
        ]
        frames.append({
            "frame": 100 + i * 5,
            "time_s": t,
            "ball": {"x": 20.0 - i * 0.35, "y": 30.0, "vx": -1.5, "vy": 0.0},
            "home_players": home,
            "away_players": away,
        })
    return frames


def test_left_right_orientation_flips_by_own_goal_x():
    frames = _build_full_synthetic_goal_frames()
    gk_map = {"Home": "Home_99", "Away": "Away_81"}

    # Home defending x=0.0 (attacking +x): high y (56.0) is LEFT, low y (12.0) is RIGHT
    labels_left = assign_sequence_role_labels(frames, defending_team="Home", defending_goal_x=0.0, goalkeeper_ids=gk_map)
    assert labels_left["Home_99"]["short_code"] == "GK"
    assert labels_left["Home_52"]["role"] == "Left-Back"
    assert labels_left["Home_52"]["short_code"] == "LB"
    assert labels_left["Home_37"]["role"] == "Right-Back"
    assert labels_left["Home_37"]["short_code"] == "RB"
    assert labels_left["Home_44"]["role"] == "Left Center-Back"
    assert labels_left["Home_44"]["short_code"] == "LCB"
    assert labels_left["Home_41"]["role"] == "Right Center-Back"
    assert labels_left["Home_41"]["short_code"] == "RCB"

    # Home defending x=105.0 (mirror X so backline sits near x=105.0, attacking -x):
    # high y (56.0) flips to RIGHT, low y (12.0) flips to LEFT
    mirrored_frames = []
    for f in frames:
        mirrored_frames.append({
            **f,
            "home_players": [{**p, "x": 105.0 - p["x"]} for p in f["home_players"]],
            "away_players": [{**p, "x": 105.0 - p["x"]} for p in f["away_players"]],
        })
    labels_right = assign_sequence_role_labels(mirrored_frames, defending_team="Home", defending_goal_x=105.0, goalkeeper_ids=gk_map)
    assert labels_right["Home_52"]["role"] == "Right-Back"
    assert labels_right["Home_52"]["short_code"] == "RB"
    assert labels_right["Home_37"]["role"] == "Left-Back"
    assert labels_right["Home_37"]["short_code"] == "LB"


def test_duplicate_central_roles_disambiguated_without_raw_ids():
    frames = [{
        "frame": 1,
        "time_s": 0.0,
        "ball": {"x": 50.0, "y": 34.0, "vx": 0.0, "vy": 0.0},
        "home_players": [
            _make_player("Home_52", "Home", 12.0, 38.0),
            _make_player("Home_53", "Home", 12.0, 30.0),
            _make_player("Home_61", "Home", 32.0, 40.0),
            _make_player("Home_62", "Home", 32.0, 28.0),
            _make_player("Home_71", "Home", 55.0, 38.0),
            _make_player("Home_72", "Home", 55.0, 30.0),
        ],
        "away_players": [_make_player("Away_28", "Away", 60.0, 34.0)],
    }]
    labels = assign_sequence_role_labels(frames, defending_team="Home", defending_goal_x=0.0)
    home_full = [v["full_label"] for pid, v in labels.items() if pid.startswith("Home_")]
    assert len(home_full) == len(set(home_full)), f"Duplicate role labels found: {home_full}"
    assert labels["Home_52"]["short_code"] == "LCB"
    assert labels["Home_53"]["short_code"] == "RCB"
    for info in labels.values():
        for raw_num in ("52", "53", "61", "62", "71", "72", "28"):
            assert raw_num not in info["full_label"]
            assert raw_num not in info["short_code"]


def test_analyzer_use_tactical_roles_removes_raw_tracker_ids():
    frames = _build_full_synthetic_goal_frames()
    analyzer = GoalConcededMistakeAnalyzer(sample_stride=1)
    result = analyzer.analyze_conceded_goal(
        frames=frames,
        defending_team="Home",
        defending_goal_x=0.0,
        use_tactical_roles=True,
    )
    assert "player_role_labels" in result
    assert "Home_52" in result["player_role_labels"]

    prose_blobs = [
        result["simple_summary"]["headline"],
        *[ch["body"] for ch in result["simple_summary"]["story_chapters"]],
        *[tk["text"] for tk in result["simple_summary"]["key_takeaways"]],
        result["escape_breakdown"]["tactical_story"],
        result["goal_finish"]["approach_to_goal_story"],
    ]
    combined = " \n ".join(prose_blobs)
    assert not re.search(r"\b(?:Home|Away)_\d+\b", combined), f"Raw player_id leaked: {combined}"
    assert not re.search(r"#(?:52|44|41|37|61|72|78|99|28|19|33|81)\b", combined), (
        f"Raw tracker number leaked: {combined}"
    )


def test_video_pipeline_and_dossier_populate_tactical_roles(tmp_path: Path, monkeypatch):
    from tests.test_video_ingestion_phase2a import _create_synthetic_match_video, _synthetic_detector

    store = VideoUploadStore(base_dir=str(tmp_path))
    job = store.create_job(original_filename="roles.mp4", title="Role Labels Clip")
    jid = job["job_id"]
    _create_synthetic_match_video(store.source_path(jid), num_frames=16, fps=25.0)
    meta, clusters, backend = extract_video_metadata_and_preview(
        source_path=str(store.source_path(jid)),
        preview_path=str(store.preview_path(jid)),
        detector_fn=_synthetic_detector,
    )
    store.update_status(jid, video_meta=meta, clusters=clusters, detector_backend=backend)

    pipeline = VideoTrackerPipeline(store=store)
    final_status = pipeline.run_job(
        job_id=jid,
        home_cluster_id=0,
        defending_team="Home",
        home_defending_side="left",
        sample_fps=12.5,
        use_yolo=False,
        detector_fn=_synthetic_detector,
    )
    assert final_status["status"] == "ready"

    tracking = store.get_tracking(jid)
    assert tracking is not None
    assert "player_role_labels" in tracking
    f0 = tracking["frames"][0]
    assert f0["home_players"]
    for p in f0["home_players"] + f0["away_players"]:
        assert p.get("display_label")
        assert p.get("short_role")

    # Verify GoalMistakeReportGenerator uses tactical roles for vid_* dossier
    monkeypatch.setattr(routes_sequences, "default_video_store", store)
    gen = GoalMistakeReportGenerator()
    report = gen.generate(sequence_id=f"vid_{jid}", defending_team="Home")
    all_text = " ".join(s.content_markdown for s in report.sections)
    assert not re.search(r"\b(?:Home|Away)_\d+\b", all_text, flags=re.IGNORECASE), f"Raw player_id leaked into PDF text: {all_text}"
