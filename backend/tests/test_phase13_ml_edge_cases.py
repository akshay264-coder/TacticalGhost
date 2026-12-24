"""
Phase 13 Tests — ML Validation Transparency & Zero-Mistake Goal Handling:
1. /api/analytics/cross-goal/model-validation exposes real_shot_count, prior_sample_count,
   and out-of-fold real_shots_validation with valid Brier score in [0, 1].
2. GoalConcededMistakeAnalyzer & GoalMistakeReportGenerator cleanly handle a tightly
   defended long-range goal yielding 0 mistakes (no IndexError, crisp simple_summary,
   and explicit 'No Critical Defensive Error Detected' callout in the dossier).
"""

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
from app.reporting.generators.goal_mistake_report import GoalMistakeReportGenerator
from app.reporting.report_schema import ExportFormat, ReportGenerationRequest, ReportType


client = TestClient(app)


def test_model_validation_exposes_real_shots_only_split():
    res = client.get("/api/analytics/cross-goal/model-validation")
    assert res.status_code == 200
    body = res.json()

    assert body["real_shot_count"] > 0
    assert body["prior_sample_count"] > 0
    assert body["sample_count"] == body["real_shot_count"] + body["prior_sample_count"]

    rsv = body["real_shots_validation"]
    assert rsv["sample_count"] == body["real_shot_count"]
    assert rsv["brier_score"] is not None
    assert 0.0 <= rsv["brier_score"] <= 1.0
    assert rsv["log_loss"] is not None and rsv["log_loss"] >= 0.0
    assert rsv["accuracy"] is not None and 0.0 <= rsv["accuracy"] <= 1.0
    if rsv["roc_auc"] is not None:
        assert 0.0 <= rsv["roc_auc"] <= 1.0


def test_zero_mistake_goal_summary_and_report_dossier():
    # Compact, disciplined Home block defending x=0.0 facing a long-range Away shot from x=36m
    frames = []
    for i in range(12):
        fnum = i * 5
        t_s = round(i * 0.2, 2)
        frames.append(
            {
                "frame": fnum,
                "time_s": t_s,
                "ball": {"x": 36.0 - 0.1 * i, "y": 34.0, "vx": -0.5, "vy": 0.0},
                "home_players": [
                    {"player_id": "Home_1", "jersey_number": "1", "team": "Home", "x": 3.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_2", "jersey_number": "2", "team": "Home", "x": 14.0, "y": 24.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_3", "jersey_number": "3", "team": "Home", "x": 14.0, "y": 30.5, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_4", "jersey_number": "4", "team": "Home", "x": 14.0, "y": 37.5, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    {"player_id": "Home_5", "jersey_number": "5", "team": "Home", "x": 14.0, "y": 44.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
                    # Tight midfielder right on the shooter to prevent unpressured/exposed errors
                    {"player_id": "Home_6", "jersey_number": "6", "team": "Home", "x": 34.8 - 0.1 * i, "y": 34.0, "vx": -0.5, "vy": 0.0, "speed": 3.5},
                ],
                "away_players": [
                    {"player_id": "Away_10", "jersey_number": "10", "team": "Away", "x": 36.2 - 0.1 * i, "y": 34.0, "vx": -0.5, "vy": 0.0, "speed": 1.0},
                ],
            }
        )

    analyzer = GoalConcededMistakeAnalyzer()
    # Force empty mistakes list deterministically to exercise the exact 0-mistake summary & dossier paths
    with patch.object(analyzer, "_detect_mistakes", return_value=[]):
        analysis = analyzer.analyze_conceded_goal(
            frames=frames,
            defending_team="Home",
            goal_frame=frames[-1]["frame"],
            defending_goal_x=0.0,
        )

    assert analysis["mistakes"] == []
    ss = analysis["simple_summary"]
    assert ss is not None
    assert ss["headline"] == "Well-defended move — beaten by a high-quality finish"
    assert len(ss["story_chapters"]) == 4
    assert all(ch["body"] for ch in ss["story_chapters"])
    assert any("No major defensive error" in tk["text"] for tk in ss["key_takeaways"])

    class _FakeMgr:
        def get_sequence_tracking(self, start_frame=None, end_frame=None):
            return {"frames": frames, "events": []}

    fake_seq = {
        "sequence_id": "seq_zero_mistake_test",
        "match_id": "metrica_game_2",
        "title": "Long-Range Worldie Test",
        "defending_team": "Home",
        "attacking_team": "Away",
        "start_frame": 0,
        "end_frame": frames[-1]["frame"],
    }

    gen = GoalMistakeReportGenerator()
    with patch(
        "app.api.routes_sequences.get_sequence_and_manager",
        return_value=(fake_seq, _FakeMgr()),
    ), patch(
        "app.modules.goal_mistake_analyzer.GoalConcededMistakeAnalyzer",
        return_value=analyzer,
    ), patch.object(analyzer, "_detect_mistakes", return_value=[]):
        report = gen.generate(
            sequence_id="seq_zero_mistake_test",
            defending_team="Home",
            match_id="metrica_game_2",
        )

    assert "No Critical Defensive Error Detected" in report.sections[2].content_markdown
