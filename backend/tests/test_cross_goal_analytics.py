"""
Phase 5 Tests: SQLite AnalyticsDB, Window-Function Rankings, Filters,
CSV Formula-Safe Export, Sync, and Cross-Goal API Routes.
Uses isolated `tmp_path` SQLite DBs so the repository stays clean.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from app.api import routes_cross_goal
from app.modules.analytics_db import AnalyticsDB, _sanitize_csv_cell


def _sample_analysis(
    defending_team: str,
    mistakes: list,
    mechanisms: list,
    approach_pattern: str = "CENTRAL_SEAM_SPLIT",
    start_pct: float = 15.0,
    peak_pct: float = 52.0,
    shot_pct: float = 48.0,
    max_ghost_pct: float = 18.0,
    headline: str = "Sample headline",
):
    return {
        "defending_team": defending_team,
        "attacking_team": "Away" if defending_team == "Home" else "Home",
        "goal_time_s": 12.4,
        "goal_timestamp_label": "00:12.4",
        "mistakes": mistakes,
        "max_counterfactual_reduction_pct": max_ghost_pct,
        "moment_chances": {
            "chance_before_mistake_pct": start_pct,
            "chance_after_mistake_pct": peak_pct,
            "chance_at_goal_pct": shot_pct,
        },
        "scorer_approach": {"approach_pattern": approach_pattern},
        "simple_summary": {"headline": headline},
        "escape_breakdown": {
            "local_matchup": {"ratio_label": "4v2"},
            "escape_mechanisms": mechanisms,
        },
    }


def test_sqlite_schema_idempotent_upsert_and_window_ranking(tmp_path: Path):
    db = AnalyticsDB(db_path=tmp_path / "test_analytics.db")
    assert db.count_analyses() == 0

    meta_1 = {"sequence_id": "seq_g2_goal_away", "title": "Game 2 Away Goal", "defending_team": "Home"}
    payload_1 = _sample_analysis(
        defending_team="Home",
        mistakes=[
            {
                "mistake_type": "LOST_MARKING_ASSIGNMENT",
                "severity": "HIGH",
                "severity_score": 0.85,
                "involved_defenders": ["Home_2"],
                "time_s": 10.2,
                "timestamp_label": "00:10.2",
                "chance_delta_pct": 18.0,
                "ghost_fix": {"culprit_player_id": "Home_2", "danger_reduction_pct": 14.0},
            },
            {
                "mistake_type": "UNPRESSURED_BALL_CARRIER",
                "severity": "MEDIUM",
                "severity_score": 0.65,
                "involved_defenders": ["Home_3"],
                "time_s": 8.0,
                "timestamp_label": "00:08.0",
                "chance_delta_pct": 6.0,
            },
        ],
        mechanisms=[
            {"mechanism_type": "BALL_MAGNET_DOUBLE_COMMIT", "timestamp_label": "00:09.8"}
        ],
        headline="=FORMULA_TEST Two defenders chased the ball.",
    )
    key_1 = db.upsert_goal_analysis(meta_1, payload_1)
    assert key_1 == "seq_g2_goal_away::Home"
    assert db.count_analyses() == 1

    # Re-upsert same key: MUST stay idempotent (no duplicate child rows)
    db.upsert_goal_analysis(meta_1, payload_1)
    assert db.count_analyses() == 1
    s_single = db.get_cross_goal_summary()
    assert s_single["kpis"]["total_mistakes_logged"] == 2
    assert len(s_single["escape_breakdown"]) == 1

    # Add a second uploaded video analysis where Away defends and LOST_MARKING_ASSIGNMENT repeats
    meta_2 = {"sequence_id": "vid_clip123", "title": "Uploaded Video 1", "source": "video_upload", "defending_team": "Away"}
    payload_2 = _sample_analysis(
        defending_team="Away",
        mistakes=[
            {
                "mistake_type": "LOST_MARKING_ASSIGNMENT",
                "severity": "HIGH",
                "severity_score": 0.90,
                "involved_defenders": ["Away_4"],
                "time_s": 5.5,
                "timestamp_label": "00:05.5",
                "chance_delta_pct": 22.0,
                "ghost_fix": {"culprit_player_id": "Away_4", "danger_reduction_pct": 20.0},
            }
        ],
        mechanisms=[
            {"mechanism_type": "SPLIT_SEAM_OPENED", "timestamp_label": "00:05.1"}
        ],
        approach_pattern="DIAGONAL_BLINDSIDE_RUN",
        shot_pct=60.0,
        max_ghost_pct=20.0,
    )
    db.upsert_goal_analysis(meta_2, payload_2)
    assert db.count_analyses() == 2

    # Window-function ranking: LOST_MARKING_ASSIGNMENT (2 occurrences) must be impact_rank 1
    all_sum = db.get_cross_goal_summary()
    assert all_sum["kpis"]["total_goals_analyzed"] == 2
    assert all_sum["kpis"]["total_mistakes_logged"] == 3
    assert all_sum["kpis"]["top_mistake_type"] == "LOST_MARKING_ASSIGNMENT"
    assert all_sum["kpis"]["avg_ghost_reduction_pct"] == 17.0  # avg(14.0, 20.0)
    mb = all_sum["mistake_breakdown"]
    assert mb[0]["mistake_type"] == "LOST_MARKING_ASSIGNMENT"
    assert mb[0]["impact_rank"] == 1
    assert mb[0]["occurrences"] == 2
    assert mb[1]["mistake_type"] == "UNPRESSURED_BALL_CARRIER"
    assert mb[1]["impact_rank"] == 2

    # Filters: source_type & defending_team
    vid_sum = db.get_cross_goal_summary(source_type="video")
    assert vid_sum["kpis"]["total_goals_analyzed"] == 1
    assert vid_sum["goals_ledger"][0]["sequence_id"] == "vid_clip123"

    home_sum = db.get_cross_goal_summary(defending_team="Home")
    assert home_sum["kpis"]["total_goals_analyzed"] == 1
    assert home_sum["goals_ledger"][0]["sequence_id"] == "seq_g2_goal_away"

    away_sum = db.get_cross_goal_summary(defending_team="Away")
    assert away_sum["kpis"]["total_goals_analyzed"] == 1
    assert away_sum["goals_ledger"][0]["defending_team"] == "Away"

    # CSV export sanitization check
    assert _sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert _sanitize_csv_cell("+cmd") == "'+cmd"
    csv_text = db.generate_csv_export()
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(rows) == 3
    assert "mistake_type" in rows[0]


def test_cross_goal_routes_sync_summary_and_export(tmp_path: Path, monkeypatch):
    temp_db = AnalyticsDB(db_path=tmp_path / "routes_test.db")
    monkeypatch.setattr(routes_cross_goal, "default_analytics_db", temp_db)

    # /summary auto-syncs curated Metrica goals when DB is empty
    summary = routes_cross_goal.get_cross_goal_summary(source_type="all", defending_team="all")
    assert summary["kpis"]["total_goals_analyzed"] >= 4
    assert summary["kpis"]["total_mistakes_logged"] >= 4
    assert len(summary["mistake_breakdown"]) >= 1
    assert summary["mistake_breakdown"][0]["impact_rank"] == 1

    # /sync endpoint returns synced_count + summary
    sync_res = routes_cross_goal.trigger_cross_goal_sync()
    assert sync_res["synced_count"] >= 4
    assert sync_res["summary"]["kpis"]["total_goals_analyzed"] >= 4

    # /export.csv returns downloadable CSV response
    csv_resp = routes_cross_goal.export_cross_goal_csv(source_type="all", defending_team="all")
    assert "text/csv" in csv_resp.media_type
    assert 'filename="tacticalghost_goal_mistakes.csv"' in csv_resp.headers["content-disposition"]
    body = csv_resp.body.decode("utf-8")
    assert "analysis_key" in body
    assert "seq_g2_goal_away" in body
