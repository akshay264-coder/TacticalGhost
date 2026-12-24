"""
Phase 15 Tests — Everyday Plain-English '1 Main Mistake' Breakdown & Multi-Goal Analysis:
1. plain_language_breakdown exists inside simple_summary, uses plain football names
   (zero raw Home_12 / xG / Brier / m/s jargon), and spotlights the single primary mistake.
2. POST /api/video-uploads/jobs/{job_id}/analyze-multi-goals analyzes 3 distinct goal
   windows from a single synthetic clip, populates multi_goal_jobs with 3 child jobs +
   SQLite rows, and DELETE /api/video-uploads/jobs/{job_id} cascades cleanly with zero orphans.
"""

import re
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.api.routes_sequences import get_sequence_and_manager
from app.main import app
from app.modules.analytics_db import AnalyticsDB
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.modules.video_ingestion.tracker_pipeline import VideoTrackerPipeline
from app.modules.video_ingestion.video_store import VideoUploadStore


client = TestClient(app)


def test_plain_language_breakdown_has_no_jargon():
    seq_meta, mgr = get_sequence_and_manager("seq_g2_goal_away")
    tracking = mgr.get_sequence_tracking(
        start_frame=seq_meta["start_frame"],
        end_frame=seq_meta["end_frame"],
    )
    analyzer = GoalConcededMistakeAnalyzer()
    res = analyzer.analyze_conceded_goal(
        frames=tracking["frames"],
        defending_team="Home",
        events=tracking.get("events", []),
        use_tactical_roles=True,
    )

    ss = res["simple_summary"]
    assert ss is not None
    plb = ss["plain_language_breakdown"]
    assert plb is not None
    pm = plb["primary_mistake"]

    for field_val in (
        plb["one_line_story"],
        pm["who_plain"],
        pm["mistake_title_plain"],
        pm["what_went_wrong"],
        pm["why_opponent_scored"],
        pm["simple_fix"],
    ):
        assert isinstance(field_val, str) and len(field_val) > 3
        assert not re.search(r"\b(Home|Away)_\d+\b", field_val)
        assert "xg" not in field_val.lower()
        assert "brier" not in field_val.lower()
        assert "m/s" not in field_val.lower()

    assert plb["other_factors_count"] == max(0, len(res["mistakes"]) - 1)


def _write_synthetic_clip(path: Path, fps: float = 5.0, duration_s: float = 18.0) -> None:
    w, h = 640, 360
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(int(fps * duration_s)):
        frame = np.full((h, w, 3), (45, 130, 50), dtype=np.uint8)
        # 4 Home (blue) + 2 Away (white)
        for hx, hy in ((80, 140), (110, 190), (115, 240), (140, 165)):
            cv2.rectangle(frame, (hx, hy), (hx + 22, hy + 48), (220, 130, 30), -1)
        for ax, ay in ((170, 175), (200, 210)):
            cv2.rectangle(frame, (ax, ay), (ax + 22, ay + 48), (240, 240, 245), -1)
        writer.write(frame)
    writer.release()


def test_multi_goal_analyze_and_cascade_delete(tmp_path):
    from app.api import routes_video_ingestion as rvi

    temp_store = VideoUploadStore(base_dir=tmp_path / "uploads")
    temp_db = AnalyticsDB(db_path=tmp_path / "multi_goal.db")
    temp_pipeline = VideoTrackerPipeline(store=temp_store, analytics_db=temp_db)

    parent = temp_store.create_job("highlights.mp4", title="Match Highlights")
    parent_id = parent["job_id"]
    _write_synthetic_clip(temp_store.source_path(parent_id), fps=5.0, duration_s=18.0)

    home_lab = cv2.cvtColor(np.uint8([[[220, 130, 30]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float).tolist()
    away_lab = cv2.cvtColor(np.uint8([[[240, 240, 245]]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float).tolist()

    temp_store.update_status(
        parent_id,
        video_meta={"width": 640, "height": 360, "fps": 5.0, "total_frames": 90, "duration_s": 18.0},
        clusters=[
            {"cluster_id": 0, "hex_color": "#1e82dc", "rgb": [30, 130, 220], "lab_center": home_lab, "sample_count": 4, "sample_boxes": []},
            {"cluster_id": 1, "hex_color": "#f0f0f5", "rgb": [240, 240, 245], "lab_center": away_lab, "sample_count": 2, "sample_boxes": []},
        ],
    )

    with patch.object(rvi, "default_video_store", temp_store), patch.object(
        rvi, "pipeline", temp_pipeline
    ), patch("app.modules.analytics_db.default_analytics_db", temp_db):
        res = client.post(
            f"/api/video-uploads/jobs/{parent_id}/analyze-multi-goals",
            json={
                "home_cluster_id": 0,
                "use_yolo": False,
                "goals": [
                    {"label": "Goal 1", "clip_start_s": 0.0, "clip_end_s": 5.0, "goal_timestamp_s": 4.0},
                    {"label": "Goal 2", "clip_start_s": 6.0, "clip_end_s": 11.0, "goal_timestamp_s": 10.0},
                    {"label": "Goal 3", "clip_start_s": 12.0, "clip_end_s": 17.0, "goal_timestamp_s": 16.0},
                ],
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert len(body["multi_goal_jobs"]) == 3

        # Confirm TestClient executed background task and populated all 3 child jobs + SQLite rows
        parent_after = temp_store.get_status(parent_id)
        assert parent_after["status"] == "ready"
        assert len(parent_after["multi_goal_jobs"]) == 3
        for idx, entry in enumerate(parent_after["multi_goal_jobs"], start=1):
            assert entry["child_job_id"] == f"{parent_id}_g{idx}"
            assert entry["status"] == "ready"
            assert entry["one_line_story"]
            assert temp_store.get_status(entry["child_job_id"]) is not None

        assert temp_db.count_analyses() == 3

        # Saved clips list hides child shells cleanly
        assert len(temp_store.list_jobs()) == 1

        # Cascade DELETE wipes parent + all 3 child jobs + all 3 SQLite rows
        del_res = client.delete(f"/api/video-uploads/jobs/{parent_id}")
        assert del_res.status_code == 200
        assert len(del_res.json()["deleted_children"]) == 3
        assert temp_store.list_jobs(include_children=True) == []
        assert temp_db.count_analyses() == 0
