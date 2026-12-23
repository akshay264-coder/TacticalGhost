"""
Tests for Phase 1: Multi-Match Sequence Resolution & GoalConcededMistakeAnalyzer.
Covers unit tests, edge cases, goalkeeper exclusion, and end-to-end validation
on real Metrica Game 2 data (seq_g2_goal_away) and Game 1 (seq_goal_1).
"""

import json
import pytest
from fastapi import HTTPException

from app.api.routes_sequences import (
    list_sequences,
    get_sequence_details,
    get_sequence_tracking_data,
    get_sequence_and_manager,
)
from app.api.routes_analytics import (
    get_sequence_space_creation,
    get_sequence_defensive_vulnerability,
    get_sequence_pressing,
    get_sequence_interactions,
    get_sequence_decisions,
    get_sequence_goal_mistakes,
)
from app.modules.goal_mistake_analyzer import (
    GoalConcededMistakeAnalyzer,
    infer_defending_goal_x,
    format_timestamp,
)


# ---------------------------------------------------------------------------
# 1. Multi-Match Sequence Resolution Tests
# ---------------------------------------------------------------------------

def test_list_sequences_returns_both_matches():
    seqs = list_sequences()
    match_ids = {s["match_id"] for s in seqs}
    assert "metrica_game_1" in match_ids
    assert "metrica_game_2" in match_ids
    seq_ids = {s["sequence_id"] for s in seqs}
    assert "seq_goal_1" in seq_ids
    assert "seq_g2_goal_away" in seq_ids

    g2_only = list_sequences(match_id="metrica_game_2")
    assert len(g2_only) >= 1
    assert all(s["match_id"] == "metrica_game_2" for s in g2_only)

    with pytest.raises(HTTPException) as exc:
        list_sequences(match_id="unknown_match")
    assert exc.value.status_code == 404


def test_get_sequence_and_manager_resolution():
    seq_g1, mgr_g1 = get_sequence_and_manager("seq_goal_1")
    assert seq_g1["match_id"] == "metrica_game_1"
    assert mgr_g1.match_id == "metrica_game_1"

    seq_g2, mgr_g2 = get_sequence_and_manager("seq_g2_goal_away")
    assert seq_g2["match_id"] == "metrica_game_2"
    assert mgr_g2.match_id == "metrica_game_2"
    assert seq_g2["start_frame"] == 52980
    assert seq_g2["end_frame"] == 53090

    with pytest.raises(HTTPException) as exc:
        get_sequence_and_manager("does_not_exist")
    assert exc.value.status_code == 404


def test_sequence_and_analytics_routes_support_g2_goal_away():
    details = get_sequence_details("seq_g2_goal_away")
    assert details["match_id"] == "metrica_game_2"

    tr = get_sequence_tracking_data("seq_g2_goal_away")
    assert tr["tracking"]["total_frames"] == 111

    sc = get_sequence_space_creation("seq_g2_goal_away")
    assert sc["match_id"] == "metrica_game_2"
    assert sc["attacking_team"] == "Away"

    dv = get_sequence_defensive_vulnerability("seq_g2_goal_away", frame=53027)
    assert dv["analysis"]["defending_team"] == "Home"
    # Home defends x=105.0 in Metrica Game 2 Period 1, so defensive line should be near 90-100m
    assert dv["analysis"]["defensive_line_height_m"] > 80.0

    pr = get_sequence_pressing("seq_g2_goal_away", frame=53027)
    assert 0.0 <= pr["pressure"]["total_pressure_score"] <= 1.0

    pi = get_sequence_interactions("seq_g2_goal_away", frame=53027)
    assert pi["ball_carrier"] is not None
    assert "passing_options" in pi

    dc = get_sequence_decisions("seq_g2_goal_away", frame=53040)
    assert len(dc["decision_evaluations"]) == 1

    gm = get_sequence_goal_mistakes("seq_g2_goal_away")
    assert gm["match_id"] == "metrica_game_2"
    assert gm["analysis"]["defending_goal_x"] == 105.0


# ---------------------------------------------------------------------------
# 2. Unit Tests for GoalConcededMistakeAnalyzer
# ---------------------------------------------------------------------------

def _make_synthetic_frame(frame_num, time_s, home_players, away_players, ball):
    return {
        "frame": frame_num,
        "time_s": time_s,
        "home_players": home_players,
        "away_players": away_players,
        "ball": ball,
    }


def test_analyzer_edge_cases():
    analyzer = GoalConcededMistakeAnalyzer()

    # Empty frames
    empty_res = analyzer.analyze_conceded_goal([], defending_team="Home")
    assert empty_res["data_quality"]["status"] == "INSUFFICIENT_DATA"
    assert empty_res["mistakes"] == []
    assert empty_res["primary_mistake"] is None

    # Invalid defending team
    with pytest.raises(ValueError):
        analyzer.analyze_conceded_goal([], defending_team="Referees")

    # Insufficient defenders (< 3)
    few_defs = [
        _make_synthetic_frame(
            1, 0.04,
            [{"player_id": "Home_1", "x": 10.0, "y": 34.0}],
            [{"player_id": "Away_9", "x": 15.0, "y": 34.0}],
            {"x": 15.0, "y": 34.0},
        )
    ]
    few_res = analyzer.analyze_conceded_goal(few_defs, defending_team="Home")
    assert few_res["data_quality"]["status"] == "INSUFFICIENT_DEFENDERS"
    assert few_res["mistakes"] == []


def test_infer_defending_goal_x_both_orientations():
    # Home defending left (0.0)
    left_frames = [
        _make_synthetic_frame(
            1, 0.0,
            [
                {"player_id": "Home_1", "x": 3.0, "y": 34.0},
                {"player_id": "Home_2", "x": 15.0, "y": 25.0},
                {"player_id": "Home_3", "x": 20.0, "y": 40.0},
            ],
            [
                {"player_id": "Away_1", "x": 98.0, "y": 34.0},
                {"player_id": "Away_9", "x": 22.0, "y": 34.0},
            ],
            {"x": 22.0, "y": 34.0},
        )
    ]
    assert infer_defending_goal_x(left_frames, "Home") == 0.0
    assert infer_defending_goal_x(left_frames, "Away") == 105.0

    # Home defending right (105.0)
    right_frames = [
        _make_synthetic_frame(
            1, 0.0,
            [
                {"player_id": "Home_11", "x": 102.0, "y": 34.0},
                {"player_id": "Home_2", "x": 92.0, "y": 25.0},
                {"player_id": "Home_3", "x": 85.0, "y": 40.0},
            ],
            [
                {"player_id": "Away_25", "x": 12.0, "y": 34.0},
                {"player_id": "Away_24", "x": 88.0, "y": 34.0},
            ],
            {"x": 88.0, "y": 34.0},
        )
    ]
    assert infer_defending_goal_x(right_frames, "Home") == 105.0
    assert infer_defending_goal_x(right_frames, "Away") == 0.0


def test_goalkeeper_not_flagged_as_broken_line_and_outfield_detected():
    # GK sits 5.5m behind backline (< 8m legacy cutoff), outfield line is flat EXCEPT Home_4 drops 4m deeper
    def build_home(cb4_x):
        return [
            {"player_id": "Home_11", "x": 102.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},  # GK
            {"player_id": "Home_2", "x": 96.5, "y": 22.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_3", "x": 96.5, "y": 32.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_4", "x": cb4_x, "y": 42.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_5", "x": 96.5, "y": 50.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        ]

    away = [
        {"player_id": "Away_25", "x": 15.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Away_24", "x": 96.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
    ]

    # Case A: flat outfield line -> NO broken line mistake, GK excluded
    flat_frames = [
        _make_synthetic_frame(i, i * 0.04, build_home(96.5), away, {"x": 96.0, "y": 34.0})
        for i in range(100, 115)
    ]
    analyzer = GoalConcededMistakeAnalyzer(sample_stride=3)
    res_flat = analyzer.analyze_conceded_goal(flat_frames, defending_team="Home", defending_goal_x=105.0)
    assert res_flat["goalkeeper_id"] == "Home_11"
    assert not any(m["mistake_type"] == "BROKEN_OFFSIDE_LINE" for m in res_flat["mistakes"])

    # Case B: Home_4 drops to 100.5 (4m deeper than 96.5 median) -> Home_4 flagged, NOT Home_11
    broken_frames = [
        _make_synthetic_frame(i, i * 0.04, build_home(100.5), away, {"x": 96.0, "y": 34.0})
        for i in range(100, 115)
    ]
    res_broken = analyzer.analyze_conceded_goal(broken_frames, defending_team="Home", defending_goal_x=105.0)
    broken_m = next((m for m in res_broken["mistakes"] if m["mistake_type"] == "BROKEN_OFFSIDE_LINE"), None)
    assert broken_m is not None
    assert "Home_4" in broken_m["involved_defenders"]
    assert "Home_11" not in broken_m["involved_defenders"]


def test_missing_ball_frames_handled_without_crash():
    frames = []
    home = [
        {"player_id": "Home_1", "x": 102.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Home_2", "x": 90.0, "y": 30.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Home_3", "x": 90.0, "y": 38.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Home_4", "x": 85.0, "y": 25.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
    ]
    away = [
        {"player_id": "Away_9", "x": 91.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Away_1", "x": 10.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
    ]
    for i in range(10):
        ball = {"x": None, "y": None} if i >= 5 else {"x": 91.0, "y": 34.0}
        frames.append(_make_synthetic_frame(i, i * 0.04, home, away, ball))

    analyzer = GoalConcededMistakeAnalyzer(sample_stride=2)
    res = analyzer.analyze_conceded_goal(frames, defending_team="Home")
    assert res["data_quality"]["ball_coverage_pct"] == 50.0
    assert any("Ball tracking is missing" in lim for lim in res["limitations"])
    # Ensure missing ball frames report None pressure rather than fabricated 0.0
    missing_entries = [t for t in res["timeline"] if not t["has_ball"]]
    assert len(missing_entries) > 0
    assert all(t["pressure_score"] is None for t in missing_entries)


# ---------------------------------------------------------------------------
# 3. End-to-End Real-Data Validation Tests
# ---------------------------------------------------------------------------

def test_end_to_end_seq_g2_goal_away():
    res = get_sequence_goal_mistakes("seq_g2_goal_away")
    analysis = res["analysis"]

    assert analysis["defending_team"] == "Home"
    assert analysis["attacking_team"] == "Away"
    assert analysis["defending_goal_x"] == 105.0
    assert analysis["goal_x_inferred"] is True
    assert analysis["goalkeeper_id"] == "Home_11"
    assert analysis["scorer_id"] == "Away_24"
    assert analysis["assister_id"] == "Away_23"
    assert analysis["goal_frame"] == 53049
    assert analysis["data_quality"]["status"] == "VALID"
    assert analysis["data_quality"]["min_defenders"] == 11

    assert len(analysis["mistakes"]) >= 2
    mistake_types = {m["mistake_type"] for m in analysis["mistakes"]}
    assert "LOST_MARKING_ASSIGNMENT" in mistake_types
    assert "UNPRESSURED_BALL_CARRIER" in mistake_types

    # Goalkeeper Home_11 must never be falsely accused of breaking the offside line
    for m in analysis["mistakes"]:
        if m["mistake_type"] == "BROKEN_OFFSIDE_LINE":
            assert "Home_11" not in m["involved_defenders"]
        assert 0.0 <= m["severity_score"] <= 1.0
        assert m["severity"] in ("HIGH", "MEDIUM", "LOW")
        assert 52980 <= m["key_frame"] <= 53090

    # Home_2 should show measured separation from Away_24 in accountability table
    home_2_row = next((r for r in analysis["defensive_accountability"] if r["defender_id"] == "Home_2"), None)
    assert home_2_row is not None
    assert home_2_row["dist_to_scorer_at_pass_m"] > home_2_row["min_dist_to_scorer_m"] + 2.5

    # Phase 1B: Counterfactual ghost_fix verification on top 1-2 mistakes
    assert "max_counterfactual_reduction_pct" in analysis
    assert analysis["max_counterfactual_reduction_pct"] >= 0.0
    ghost_fixes = [m["ghost_fix"] for m in analysis["mistakes"] if "ghost_fix" in m]
    assert 1 <= len(ghost_fixes) <= 2
    for gf in ghost_fixes:
        assert gf["culprit_player_id"] != "Home_11"  # never blame GK
        assert 52980 <= gf["frame"] <= 53090
        for pt_key in ("actual_position", "ghost_position", "target_zone"):
            assert 0.0 <= gf[pt_key]["x"] <= 105.0
            assert 0.0 <= gf[pt_key]["y"] <= 68.0
        assert 0.0 <= gf["attacking_control_before"] <= 1.0
        assert 0.0 <= gf["attacking_control_after"] <= 1.0
        assert gf["attacking_control_after"] <= gf["attacking_control_before"]
        assert gf["danger_reduction_pct"] >= 0.0
        assert isinstance(gf["recommendation"], str) and len(gf["recommendation"]) > 10
    assert analysis["max_counterfactual_reduction_pct"] == max(gf["danger_reduction_pct"] for gf in ghost_fixes)
    assert analysis["max_counterfactual_reduction_pct"] > 0.0

    # Entire payload must be JSON-serializable
    serialized = json.dumps(res)
    assert len(serialized) > 500


def test_ghost_fix_broken_offside_line_aligns_x_to_median():
    def make_home(cb4_x):
        return [
            {"player_id": "Home_11", "x": 102.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_2", "x": 96.0, "y": 22.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_3", "x": 96.0, "y": 32.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_4", "x": cb4_x, "y": 42.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
            {"player_id": "Home_5", "x": 96.0, "y": 50.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        ]
    away = [
        {"player_id": "Away_25", "x": 15.0, "y": 34.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
        {"player_id": "Away_24", "x": 95.5, "y": 42.0, "vx": 0.0, "vy": 0.0, "speed": 0.0},
    ]
    frames = [
        _make_synthetic_frame(i, i * 0.04, make_home(100.5), away, {"x": 95.5, "y": 42.0})
        for i in range(100, 115)
    ]
    analyzer = GoalConcededMistakeAnalyzer(sample_stride=3)
    res = analyzer.analyze_conceded_goal(frames, defending_team="Home", defending_goal_x=105.0)
    broken_m = next((m for m in res["mistakes"] if m["mistake_type"] == "BROKEN_OFFSIDE_LINE"), None)
    assert broken_m is not None
    if "ghost_fix" in broken_m:
        gf = broken_m["ghost_fix"]
        assert gf["culprit_player_id"] == "Home_4"
        assert 0.0 <= gf["ghost_position"]["x"] <= 105.0
        assert 0.0 <= gf["ghost_position"]["y"] <= 68.0
        assert abs(gf["ghost_position"]["x"] - 96.0) <= 0.1


def test_end_to_end_seq_goal_1_generalization():
    res = get_sequence_goal_mistakes("seq_goal_1")
    analysis = res["analysis"]
    assert analysis["defending_team"] == "Away"
    assert analysis["attacking_team"] == "Home"
    assert analysis["defending_goal_x"] in (0.0, 105.0)
    assert analysis["total_frames"] > 100
    assert json.dumps(res)


# ---------------------------------------------------------------------------
# 4. Phase 3B: Home/Away Distinctness, MM:SS.s Timestamps & Escape Breakdown
# ---------------------------------------------------------------------------

def test_format_timestamp_mm_ss():
    assert format_timestamp(0.0) == "00:00.0"
    assert format_timestamp(8.4) == "00:08.4"
    assert format_timestamp(59.96) == "01:00.0"
    assert format_timestamp(2121.92) == "35:21.9"
    assert format_timestamp(None) == "--:--.-"


def test_home_vs_away_distinct_and_escape_breakdown_seq_g2_goal_away():
    res_home = get_sequence_goal_mistakes("seq_g2_goal_away", defending_team="Home")
    res_away = get_sequence_goal_mistakes("seq_g2_goal_away", defending_team="Away")

    ha = res_home["analysis"]
    aa = res_away["analysis"]

    assert ha["defending_team"] == "Home"
    assert aa["defending_team"] == "Away"
    assert ha["defending_goal_x"] == 105.0
    assert aa["defending_goal_x"] == 0.0
    assert ha["summary"] != aa["summary"]
    assert ha["goal_timestamp_label"] == "35:22.0"

    # Strict team-scoped culprit attribution
    for m in ha["mistakes"]:
        assert all(pid.startswith("Home_") for pid in m["involved_defenders"])
        assert ":" in m["timestamp_label"] and "." in m["timestamp_label"]
    for m in aa["mistakes"]:
        assert all(pid.startswith("Away_") for pid in m["involved_defenders"])
        assert ":" in m["timestamp_label"] and "." in m["timestamp_label"]

    # Escape breakdown assertions on Home conceding seq_g2_goal_away
    eb = ha["escape_breakdown"]
    assert eb is not None
    lm = eb["local_matchup"]
    assert "v" in lm["ratio_label"]
    assert lm["defenders_in_zone"] >= 0
    assert lm["attackers_in_zone"] >= 0
    assert ":" in lm["timestamp_label"]
    assert isinstance(eb["tactical_story"], str) and len(eb["tactical_story"]) > 30
    assert len(eb["timeline_steps"]) == 3
    phases = [s["phase"] for s in eb["timeline_steps"]]
    assert phases == ["1. Setup", "2. How They Escaped", "3. Goal / Shot Moment"]
    for step in eb["timeline_steps"]:
        assert ":" in step["timestamp_label"] and "." in step["timestamp_label"]
        assert 52980 <= step["frame"] <= 53090
    assert json.dumps(res_home)
    assert json.dumps(res_away)


def test_phase3c_chance_timeline_approach_and_finish_seq_g2_goal_away():
    res = get_sequence_goal_mistakes("seq_g2_goal_away", defending_team="Home")
    a = res["analysis"]

    # 1. chance_timeline
    ct = a["chance_timeline"]
    assert len(ct) >= 4
    for pt in ct:
        assert 0.0 <= pt["goal_chance_pct"] <= 100.0
        assert 0.0 <= pt["home_stop_prob_pct"] <= 100.0
        assert abs((pt["goal_chance_pct"] + pt["home_stop_prob_pct"]) - 100.0) <= 0.2
        assert ":" in pt["timestamp_label"]
        assert pt["model_type"] == "geometric_threat_heuristic"
        assert pt["is_calibrated_probability"] is False
    for m in a["mistakes"]:
        assert "chance_delta_pct" in m and m["chance_delta_pct"] >= 0.0

    # 2. moment_chances
    mc = a["moment_chances"]
    assert mc is not None
    assert mc["model_type"] == "geometric_threat_heuristic"
    assert mc["is_calibrated_probability"] is False
    assert 0.0 <= mc["chance_before_mistake_pct"] <= 100.0
    assert 0.0 <= mc["chance_after_mistake_pct"] <= 100.0
    assert 0.0 <= mc["chance_at_goal_pct"] <= 100.0
    assert abs((mc["chance_at_goal_pct"] + mc["home_stop_chance_pct"]) - 100.0) <= 0.2
    assert len(mc["options"]) >= 1

    # 3. scorer_approach
    sa = a["scorer_approach"]
    assert sa is not None
    assert sa["scorer_id"] == "Away_24"
    assert sa["run_distance_m"] > 0.0
    assert sa["peak_speed_mps"] > 0.0
    assert ":" in sa["acceleration_burst_time"]
    assert sa["approach_pattern"] in (
        "DIAGONAL_BLINDSIDE_RUN",
        "CENTRAL_SEAM_SPLIT",
        "BACK_POST_OR_CUTBACK_ARRIVAL",
        "WIDE_CUT_INSIDE",
        "DIRECT_COUNTER_CARRY",
    )
    assert len(sa["approach_path"]) >= 3
    for pt in sa["approach_path"]:
        assert 0.0 <= pt["x"] <= 105.0
        assert 0.0 <= pt["y"] <= 68.0
        assert 0.0 <= pt["goal_chance_pct"] <= 100.0
    # Phase 3A bypass gate fix: exclude far-side defenders (> 10.0m min_gap_m)
    for b in sa["defenders_bypassed"]:
        assert b["min_gap_m"] <= 10.0
    assert not any(b["player_id"] == "Home_4" for b in sa["defenders_bypassed"])

    # 4. goal_finish
    gf = a["goal_finish"]
    assert gf is not None
    assert 0.0 < gf["shot_distance_m"] < 40.0
    assert 0.0 < gf["open_goal_angle_deg"] < 180.0
    assert gf["nearest_blocker_dist_m"] >= 0.0
    assert 0.0 <= gf["final_goal_chance_pct"] <= 100.0
    assert gf["model_type"] == "geometric_threat_heuristic"
    assert gf["is_calibrated_probability"] is False
    assert isinstance(gf["approach_to_goal_story"], str) and len(gf["approach_to_goal_story"]) > 30
    assert "Build-Up (Central) to Build-Up" not in gf["approach_to_goal_story"]
    assert "0v0" not in a["escape_breakdown"]["local_matchup"]["ratio_label"]

    # 5. Phase 4: simple_summary plain-English pundit story
    ss = a["simple_summary"]
    assert ss is not None
    assert isinstance(ss["headline"], str) and len(ss["headline"]) > 15
    assert "Home_" not in ss["headline"] and "Away_" not in ss["headline"]
    assert "→" in ss["threat_verdict"]
    assert len(ss["story_chapters"]) == 4
    for ch in ss["story_chapters"]:
        assert ":" in ch["time_label"] and "." not in ch["time_label"]  # clean MM:SS
        assert "Home_" not in ch["body"] and "Away_" not in ch["body"]
        assert "Build-Up (Central)" not in ch["body"]
    assert len(ss["key_takeaways"]) == 3
    assert json.dumps(res)
