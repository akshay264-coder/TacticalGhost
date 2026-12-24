"""
Goal-Conceded Mistake Intelligence Engine (Phase 1).

Analyzes tracking and optional event sequences leading up to a conceded goal,
reusing TacticalGhost's existing analytical engines:
- DefensiveVulnerabilityDetector (compactness, stretch index, inter-line gaps, zone danger)
- PressingIntelligenceAnalyzer (carrier pressure, closing speed, TTC, cover shadows)
- PitchControlEngine (Spearman TTI arrival advantage & spatial control probabilities)

Epistemic & Scientific Rules:
- Infers defending_goal_x dynamically from tracking coordinates when not explicitly provided
  (handles period-2 end switches and Metrica Game 2 Period 1 where Home defends x=105.0).
- Persistently identifies and excludes the goalkeeper from outfield backline/broken-line checks
  so a GK positioned naturally inside the six-yard box is never falsely flagged.
- Never invents missing ball coordinates or blames players on unobserved frames.
- Distinguishes measured tracking observations from model-derived scores and coaching interpretations.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from app.core.pitch import PITCH_DIMS
from app.core.pitch_control import PitchControlEngine
from app.modules.defensive_vulnerability import DefensiveVulnerabilityDetector
from app.modules.pressing import PressingIntelligenceAnalyzer
from app.modules.tactical_decision import TacticalDecisionIntelligenceEngine
from app.modules.tactical_role_labels import assign_sequence_role_labels
from app.modules.xg_model import get_default_xg_model


GOAL_CENTER_Y = PITCH_DIMS.width / 2.0  # 34.0 m on 105m x 68m pitch
GOAL_POST_LOW_Y = 30.34
GOAL_POST_HIGH_Y = 37.66


def _team_keys(defending_team: str) -> Tuple[str, str, str]:
    """Returns (attacking_team, defending_key, attacking_key)."""
    if defending_team == "Home":
        return "Away", "home_players", "away_players"
    if defending_team == "Away":
        return "Home", "away_players", "home_players"
    raise ValueError(f"defending_team must be 'Home' or 'Away', got {defending_team!r}")


def _normalize_event_player_id(raw_id: Optional[str], team: Optional[str]) -> Optional[str]:
    """
    Maps Metrica event player labels (e.g. 'Player24', '24', 'Away_24')
    to tracking player IDs (e.g. 'Away_24').
    """
    if not raw_id or not team:
        return None
    text = str(raw_id).strip()
    if not text or text.lower() == "nan":
        return None
    if text.startswith("Home_") or text.startswith("Away_"):
        return text
    if text.lower().startswith("player"):
        jersey = text[6:].strip()
        return f"{team}_{jersey}" if jersey else None
    return f"{team}_{text}"


def infer_defending_goal_x(
    frames: List[Dict[str, Any]],
    defending_team: str = "Home",
    pitch_length: float = PITCH_DIMS.length,
) -> float:
    """
    Infers which goal line (0.0 or pitch_length) the defending team is protecting
    by comparing both teams' deepest player bounds across sampled frames.
    Symmetric across high-pressing and deep-block states.
    """
    _, def_key, att_key = _team_keys(defending_team)
    if not frames:
        return 0.0 if defending_team == "Home" else pitch_length

    stride = max(1, len(frames) // 15)
    def_mins, def_maxs = [], []
    att_mins, att_maxs = [], []

    for f in frames[::stride]:
        def_xs = [p["x"] for p in f.get(def_key, []) if p.get("x") is not None]
        att_xs = [p["x"] for p in f.get(att_key, []) if p.get("x") is not None]
        if def_xs:
            def_mins.append(min(def_xs))
            def_maxs.append(max(def_xs))
        if att_xs:
            att_mins.append(min(att_xs))
            att_maxs.append(max(att_xs))

    if not def_mins:
        return 0.0 if defending_team == "Home" else pitch_length

    d_min = float(np.median(def_mins))
    d_max = float(np.median(def_maxs))

    if att_mins:
        a_min = float(np.median(att_mins))
        a_max = float(np.median(att_maxs))
        left_fit = d_min + (pitch_length - a_max)
        right_fit = (pitch_length - d_max) + a_min
        return pitch_length if right_fit < left_fit else 0.0

    return pitch_length if (pitch_length - d_max) < d_min else 0.0


def _severity_label(score: float) -> str:
    if score >= 0.70:
        return "HIGH"
    if score >= 0.45:
        return "MEDIUM"
    return "LOW"


def format_timestamp(seconds: Optional[float]) -> str:
    """Formats seconds as MM:SS.s (e.g. 00:08.4, 35:21.9) without 60.0 rollover bugs."""
    if seconds is None or (isinstance(seconds, float) and np.isnan(seconds)):
        return "--:--.-"
    tenths = int(round(max(0.0, float(seconds)) * 10))
    mins, rem_tenths = divmod(tenths, 600)
    secs = rem_tenths / 10.0
    return f"{mins:02d}:{secs:04.1f}"


def format_mm_ss(seconds: Optional[float]) -> str:
    """Formats seconds as clean MM:SS for everyday viewers (e.g. 00:08, 35:22)."""
    if seconds is None or (isinstance(seconds, float) and np.isnan(seconds)):
        return "--:--"
    whole = int(round(max(0.0, float(seconds))))
    mins, secs = divmod(whole, 60)
    return f"{mins:02d}:{secs:02d}"


def _chance_label(pct: float) -> str:
    if pct >= 45.0:
        return "Big Chance"
    if pct >= 25.0:
        return "Good Chance"
    if pct >= 12.0:
        return "Half Chance"
    return "Low Chance"


def _human_defender_name(player_id: Optional[str], defending_team: str) -> str:
    if not player_id:
        return f"a {defending_team} defender"
    parts = player_id.split("_")
    team = parts[0] if len(parts) >= 2 else defending_team
    num = parts[-1]
    return f"{team} Defender #{num}"


def _human_attacker_name(player_id: Optional[str], attacking_team: str) -> str:
    if not player_id:
        return f"the {attacking_team} attacker"
    parts = player_id.split("_")
    team = parts[0] if len(parts) >= 2 else attacking_team
    num = parts[-1]
    return f"{team} #{num}"


def _fmt_jersey(player_id: Optional[str]) -> str:
    if not player_id:
        return "unknown"
    parts = player_id.split("_")
    return f"{parts[0]} #{parts[-1]}" if len(parts) >= 2 else f"#{parts[-1]}"


def _replace_ids_with_roles(
    text: str,
    role_labels: Dict[str, Dict[str, str]],
) -> str:
    """Replaces raw tracker IDs (Home_52, Home #52, Home Defender #52) with spatial role labels."""
    if not text or not role_labels:
        return text
    out = text
    # Sort longest IDs first so Home_12 is replaced before Home_1
    for pid in sorted(role_labels.keys(), key=len, reverse=True):
        info = role_labels[pid]
        full = info["full_label"]
        poss = info["possessive_label"]
        parts = pid.split("_")
        if len(parts) >= 2:
            team = re.escape(parts[0])
            num = re.escape(parts[-1])
            # Possessive forms first: "Home_52's", "Home Defender #52's", "Home #52's"
            out = re.sub(rf"\b{team}\s+Defender\s+#{num}'s\b", poss, out, flags=re.IGNORECASE)
            out = re.sub(rf"\b{team}\s+#{num}'s\b", poss, out, flags=re.IGNORECASE)
            out = re.sub(rf"\b{re.escape(pid)}'s\b", poss, out, flags=re.IGNORECASE)
            # Plain forms
            out = re.sub(rf"\b{team}\s+Defender\s+#{num}\b", full, out, flags=re.IGNORECASE)
            out = re.sub(rf"\b{team}\s+#{num}\b", full, out, flags=re.IGNORECASE)
        out = re.sub(rf"\b{re.escape(pid)}\b", full, out, flags=re.IGNORECASE)
    # Clean any accidental double possessive like "Home Right-Back's" -> keep natural grammar
    return out


@dataclass
class GoalMistakeThresholds:
    unpressured_zone_dist_m: float = 30.0
    low_pressure_threshold: float = 0.35
    unmarked_dist_m: float = 3.5
    marker_separation_gain_m: float = 2.5
    broken_line_threshold_m: float = 2.5
    interline_gap_threshold_m: float = 15.0
    high_attacking_control_threshold: float = 0.55
    high_danger_zone_threshold: float = 0.45
    late_recovery_start_dist_m: float = 4.0
    late_recovery_final_dist_m: float = 1.2
    late_recovery_min_speed_mps: float = 4.5
    high_stretch_index_m: float = 17.0
    stretch_growth_pct_threshold: float = 20.0


class GoalConcededMistakeAnalyzer:
    """
    Reconstructs defensive mistakes leading up to a conceded goal from tracking + event data.
    Reuses DefensiveVulnerabilityDetector, PressingIntelligenceAnalyzer, and PitchControlEngine.
    """

    def __init__(
        self,
        pitch_control_engine: Optional[PitchControlEngine] = None,
        defensive_detector: Optional[DefensiveVulnerabilityDetector] = None,
        pressing_analyzer: Optional[PressingIntelligenceAnalyzer] = None,
        decision_engine: Optional[TacticalDecisionIntelligenceEngine] = None,
        thresholds: Optional[GoalMistakeThresholds] = None,
        sample_stride: int = 5,
    ):
        self.pc_engine = pitch_control_engine or PitchControlEngine()
        self.defensive_detector = defensive_detector or DefensiveVulnerabilityDetector(
            pitch_control_engine=self.pc_engine
        )
        self.pressing_analyzer = pressing_analyzer or PressingIntelligenceAnalyzer()
        self.decision_engine = decision_engine or TacticalDecisionIntelligenceEngine(
            pitch_control_engine=self.pc_engine
        )
        self.thresholds = thresholds or GoalMistakeThresholds()
        self.sample_stride = max(1, int(sample_stride))

    def identify_goalkeeper(
        self,
        frames: List[Dict[str, Any]],
        defending_team: str,
        defending_goal_x: float,
    ) -> Optional[str]:
        """
        Persistently identifies the defending team's goalkeeper across the sequence
        so they are never misclassified as an outfield defender breaking the offside line.
        """
        _, def_key, _ = _team_keys(defending_team)
        min_appearances = max(1, len(frames) // 3)
        goal_dists: Dict[str, List[float]] = {}
        long_dists: Dict[str, List[float]] = {}

        for f in frames:
            for p in f.get(def_key, []):
                pid = p.get("player_id")
                px, py = p.get("x"), p.get("y")
                if pid is None or px is None or py is None:
                    continue
                goal_dists.setdefault(pid, []).append(float(np.hypot(px - defending_goal_x, py - GOAL_CENTER_Y)))
                long_dists.setdefault(pid, []).append(abs(float(px) - defending_goal_x))

        candidates = [
            (pid, float(np.median(long_dists[pid])), float(np.median(goal_dists[pid])))
            for pid in goal_dists
            if len(goal_dists[pid]) >= min_appearances
        ]
        if len(candidates) < 2:
            return None

        candidates.sort(key=lambda c: c[2])  # sort by median distance to goal center
        best_pid, best_long, best_goal_dist = candidates[0]
        second_long = sorted(c[1] for c in candidates[1:])[0]

        if best_long < 22.0 and ((second_long - best_long) >= 2.0 or best_goal_dist < 10.0):
            return best_pid
        return None

    def _extract_goal_context(
        self,
        frames: List[Dict[str, Any]],
        events: Optional[List[Dict[str, Any]]],
        attacking_team: str,
        goal_frame: Optional[int],
    ) -> Dict[str, Any]:
        """Extracts shot/goal event, assist pass event, goal frame, scorer ID, and assister ID."""
        events = events or []
        frame_nums = [int(f["frame"]) for f in frames]
        min_f, max_f = frame_nums[0], frame_nums[-1]

        shot_event = None
        assist_event = None

        att_shots = [
            ev for ev in events
            if str(ev.get("team", "")) == attacking_team
            and "SHOT" in str(ev.get("type", "")).upper()
            and int(ev.get("start_frame", -1)) <= max_f
            and int(ev.get("end_frame", max_f + 1)) >= min_f
        ]
        if att_shots:
            goal_shots = [
                ev for ev in att_shots
                if "GOAL" in str(ev.get("subtype") or "").upper()
            ]
            shot_event = goal_shots[-1] if goal_shots else att_shots[-1]

        # Determine decisive goal/shot frame
        resolved_goal_frame = goal_frame
        if resolved_goal_frame is None and shot_event is not None:
            resolved_goal_frame = int(shot_event["start_frame"])
        if resolved_goal_frame is None:
            valid_ball_frames = [
                int(f["frame"]) for f in frames
                if f.get("ball", {}).get("x") is not None and f.get("ball", {}).get("y") is not None
            ]
            resolved_goal_frame = valid_ball_frames[-1] if valid_ball_frames else max_f

        # Find closest attacking pass immediately preceding the shot
        if shot_event is not None:
            shot_start = int(shot_event["start_frame"])
            prior_passes = [
                ev for ev in events
                if str(ev.get("team", "")) == attacking_team
                and "PASS" in str(ev.get("type", "")).upper()
                and int(ev.get("start_frame", -1)) < shot_start
                and (shot_start - int(ev.get("start_frame", -1))) <= 125  # within 5s @ 25fps
            ]
            if prior_passes:
                assist_event = prior_passes[-1]

        scorer_id = _normalize_event_player_id(
            shot_event.get("from_player") if shot_event else None,
            attacking_team
        )
        assister_id = _normalize_event_player_id(
            assist_event.get("from_player") if assist_event else None,
            attacking_team
        )

        # Fallback scorer identification: nearest attacker to ball at resolved_goal_frame
        if scorer_id is None:
            goal_f_obj = min(frames, key=lambda f: abs(int(f["frame"]) - resolved_goal_frame))
            bx = goal_f_obj.get("ball", {}).get("x")
            by = goal_f_obj.get("ball", {}).get("y")
            att_key = "home_players" if attacking_team == "Home" else "away_players"
            att_players = goal_f_obj.get(att_key, [])
            if bx is not None and by is not None and att_players:
                nearest = min(att_players, key=lambda p: np.hypot(p["x"] - bx, p["y"] - by))
                scorer_id = nearest["player_id"]

        return {
            "goal_frame": resolved_goal_frame,
            "shot_event": shot_event,
            "assist_event": assist_event,
            "scorer_id": scorer_id,
            "assister_id": assister_id,
        }

    def _compute_outfield_line_metrics(
        self,
        outfield_defenders: List[Dict[str, Any]],
        defending_goal_x: float,
    ) -> Dict[str, Any]:
        """Computes backline median height and broken offside line strictly on outfield defenders."""
        if len(outfield_defenders) < 3:
            return {
                "outfield_def_line_x": defending_goal_x,
                "outfield_is_broken": False,
                "outfield_broken_defender_id": None,
                "outfield_broken_depth_m": 0.0,
            }

        reverse = defending_goal_x > (PITCH_DIMS.length / 2.0)
        sorted_defs = sorted(outfield_defenders, key=lambda p: p["x"], reverse=reverse)
        backline = sorted_defs[:min(4, len(sorted_defs))]
        line_x = float(np.median([p["x"] for p in backline]))

        deepest = backline[0]
        depth_behind = (deepest["x"] - line_x) if reverse else (line_x - deepest["x"])
        is_broken = depth_behind >= self.thresholds.broken_line_threshold_m

        return {
            "outfield_def_line_x": round(line_x, 2),
            "outfield_is_broken": bool(is_broken),
            "outfield_broken_defender_id": deepest["player_id"] if is_broken else None,
            "outfield_broken_depth_m": round(max(0.0, float(depth_behind)), 2),
        }

    def _select_analysis_frames(
        self,
        frames: List[Dict[str, Any]],
        key_frame_nums: List[int],
    ) -> List[Dict[str, Any]]:
        """Samples frames at stride while guaranteeing all key event frames are included."""
        key_set = set(key_frame_nums)
        selected = []
        for idx, f in enumerate(frames):
            fnum = int(f["frame"])
            if idx % self.sample_stride == 0 or idx == len(frames) - 1 or fnum in key_set:
                selected.append(f)
        return selected

    def analyze_conceded_goal(
        self,
        frames: List[Dict[str, Any]],
        defending_team: str = "Home",
        goal_frame: Optional[int] = None,
        defending_goal_x: Optional[float] = None,
        events: Optional[List[Dict[str, Any]]] = None,
        use_tactical_roles: bool = False,
    ) -> Dict[str, Any]:
        """
        Performs multi-factor defensive mistake analysis on a conceded goal sequence.

        Args:
            frames: Chronological tracking frames matching TacticalGhost MatchDataManager schema.
            defending_team: 'Home' or 'Away'.
            goal_frame: Optional explicit shot/goal frame number.
            defending_goal_x: Optional goal-line X coordinate (0.0 or 105.0). Inferred if omitted.
            events: Optional list of synchronized event dicts.
            use_tactical_roles: When True (e.g. uploaded `vid_*` clips), replaces raw tracker
                IDs in user-facing copy with deterministic spatial tactical role labels.

        Returns:
            Structured, evidence-linked mistake intelligence dictionary.
        """
        attacking_team, def_key, att_key = _team_keys(defending_team)

        if not frames:
            return {
                "defending_team": defending_team,
                "attacking_team": attacking_team,
                "defending_goal_x": defending_goal_x if defending_goal_x is not None else (0.0 if defending_team == "Home" else PITCH_DIMS.length),
                "goal_x_inferred": defending_goal_x is None,
                "goal_frame": goal_frame,
                "goal_time_s": None,
                "goal_timestamp_label": format_timestamp(None),
                "shot_event": None,
                "assist_event": None,
                "scorer_id": None,
                "assister_id": None,
                "goalkeeper_id": None,
                "frame_range": None,
                "total_frames": 0,
                "frames_analyzed": 0,
                "data_quality": {
                    "ball_coverage_pct": 0.0,
                    "min_defenders": 0,
                    "max_defenders": 0,
                    "status": "INSUFFICIENT_DATA",
                },
                "mistakes": [],
                "primary_mistake": None,
                "max_counterfactual_reduction_pct": 0.0,
                "escape_breakdown": None,
                "chance_timeline": [],
                "moment_chances": None,
                "scorer_approach": None,
                "goal_finish": None,
                "simple_summary": None,
                "player_role_labels": {},
                "defensive_accountability": [],
                "timeline": [],
                "summary": "No tracking frames were provided; goal-conceded mistake analysis could not be performed.",
                "limitations": ["Empty tracking frame input."],
            }

        def _strip_officials(frame_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            cleaned: List[Dict[str, Any]] = []
            for f in frame_list:
                hp = [p for p in f.get("home_players", []) if not str(p.get("player_id", "")).startswith("Official") and str(p.get("team", "")) != "Official"]
                ap = [p for p in f.get("away_players", []) if not str(p.get("player_id", "")).startswith("Official") and str(p.get("team", "")) != "Official"]
                cleaned.append({**f, "home_players": hp, "away_players": ap})
            return cleaned

        ordered_frames = _strip_officials(sorted(frames, key=lambda f: int(f["frame"])))

        # Phase 15B: Filter out non-pitch intro/title-card/crowd frames when tagged
        has_pitch_flags = any("is_pitch_frame" in f for f in ordered_frames)
        if has_pitch_flags:
            live_frames = [f for f in ordered_frames if f.get("is_pitch_frame", True) is not False]
            if len(live_frames) < 8:
                msg = (
                    "No live football pitch detected in this clip window (looks like an intro, "
                    "title card, or replay graphic). Move the window to the actual goal."
                )
                return {
                    "defending_team": defending_team,
                    "attacking_team": attacking_team,
                    "defending_goal_x": defending_goal_x if defending_goal_x is not None else (0.0 if defending_team == "Home" else PITCH_DIMS.length),
                    "goal_x_inferred": defending_goal_x is None,
                    "goal_frame": None,
                    "goal_time_s": None,
                    "goal_timestamp_label": format_timestamp(None),
                    "shot_event": None,
                    "assist_event": None,
                    "scorer_id": None,
                    "assister_id": None,
                    "goalkeeper_id": None,
                    "frame_range": {"start": int(ordered_frames[0]["frame"]), "end": int(ordered_frames[-1]["frame"])},
                    "total_frames": len(ordered_frames),
                    "frames_analyzed": 0,
                    "analysis_suppressed": True,
                    "suppression_reason": "NO_PITCH_FOOTAGE",
                    "data_quality": {
                        "ball_coverage_pct": 0.0,
                        "min_defenders": 0,
                        "max_defenders": 0,
                        "status": "NO_PITCH_FOOTAGE",
                    },
                    "mistakes": [],
                    "primary_mistake": None,
                    "max_counterfactual_reduction_pct": 0.0,
                    "escape_breakdown": None,
                    "chance_timeline": [],
                    "moment_chances": None,
                    "scorer_approach": None,
                    "goal_finish": None,
                    "simple_summary": None,
                    "player_role_labels": {},
                    "defensive_accountability": [],
                    "timeline": [],
                    "summary": msg,
                    "limitations": [msg],
                }
            ordered_frames = live_frames
            if goal_frame is not None and int(goal_frame) < int(ordered_frames[0]["frame"]):
                goal_frame = None

        goal_x_inferred = defending_goal_x is None
        resolved_goal_x = (
            float(defending_goal_x)
            if defending_goal_x is not None
            else infer_defending_goal_x(ordered_frames, defending_team=defending_team)
        )

        # Data quality metrics across entire sequence
        ball_valid_count = sum(
            1 for f in ordered_frames
            if f.get("ball", {}).get("x") is not None and f.get("ball", {}).get("y") is not None
        )
        def_counts = [len(f.get(def_key, [])) for f in ordered_frames]
        ball_coverage_pct = round(100.0 * ball_valid_count / len(ordered_frames), 1)
        min_defenders = min(def_counts) if def_counts else 0
        max_defenders = max(def_counts) if def_counts else 0

        if max_defenders < 3:
            return {
                "defending_team": defending_team,
                "attacking_team": attacking_team,
                "defending_goal_x": resolved_goal_x,
                "goal_x_inferred": goal_x_inferred,
                "goal_frame": goal_frame,
                "goal_time_s": None,
                "goal_timestamp_label": format_timestamp(None),
                "shot_event": None,
                "assist_event": None,
                "scorer_id": None,
                "assister_id": None,
                "goalkeeper_id": None,
                "frame_range": {"start": int(ordered_frames[0]["frame"]), "end": int(ordered_frames[-1]["frame"])},
                "total_frames": len(ordered_frames),
                "frames_analyzed": 0,
                "data_quality": {
                    "ball_coverage_pct": ball_coverage_pct,
                    "min_defenders": min_defenders,
                    "max_defenders": max_defenders,
                    "status": "INSUFFICIENT_DEFENDERS",
                },
                "mistakes": [],
                "primary_mistake": None,
                "max_counterfactual_reduction_pct": 0.0,
                "escape_breakdown": None,
                "chance_timeline": [],
                "moment_chances": None,
                "scorer_approach": None,
                "goal_finish": None,
                "simple_summary": None,
                "player_role_labels": {},
                "defensive_accountability": [],
                "timeline": [],
                "summary": "Fewer than 3 defending players tracked; structural mistake attribution is unreliable and was suppressed.",
                "limitations": ["Insufficient defending player tracking data (< 3 players)."],
            }

        gk_id = self.identify_goalkeeper(ordered_frames, defending_team, resolved_goal_x)
        att_gk_id = self.identify_goalkeeper(ordered_frames, attacking_team, PITCH_DIMS.length - resolved_goal_x)
        player_role_labels = assign_sequence_role_labels(
            ordered_frames,
            defending_team=defending_team,
            defending_goal_x=resolved_goal_x,
            goalkeeper_ids={defending_team: gk_id, attacking_team: att_gk_id},
        )
        ctx = self._extract_goal_context(ordered_frames, events, attacking_team, goal_frame)
        resolved_goal_frame = ctx["goal_frame"]
        shot_event = ctx["shot_event"]
        assist_event = ctx["assist_event"]
        scorer_id = ctx["scorer_id"]
        assister_id = ctx["assister_id"]

        # Closest frame object to resolved_goal_frame
        goal_frame_obj = min(ordered_frames, key=lambda f: abs(int(f["frame"]) - resolved_goal_frame))
        goal_time_s = round(float(goal_frame_obj.get("time_s", 0.0)), 2)

        key_frame_nums = [int(ordered_frames[0]["frame"]), int(goal_frame_obj["frame"])]
        if assist_event is not None:
            key_frame_nums.append(int(assist_event["start_frame"]))
            key_frame_nums.append(int(assist_event["end_frame"]))
        if shot_event is not None:
            key_frame_nums.append(int(shot_event["start_frame"]))

        sampled_frames = self._select_analysis_frames(ordered_frames, key_frame_nums)

        timeline: List[Dict[str, Any]] = []
        # Track per-defender accountability metrics across pre-shot window (<= goal_frame + 5)
        pre_shot_frames = [f for f in ordered_frames if int(f["frame"]) <= int(goal_frame_obj["frame"])]
        if not pre_shot_frames:
            pre_shot_frames = ordered_frames

        scorer_dist_history: Dict[str, List[Tuple[int, float, float]]] = {}  # def_id -> [(frame, dist, speed)]
        nearest_outfield_to_scorer_series: List[Dict[str, Any]] = []

        for f in pre_shot_frames:
            fnum = int(f["frame"])
            scorer = next((p for p in f.get(att_key, []) if p["player_id"] == scorer_id), None)
            if not scorer:
                continue
            sx, sy = scorer["x"], scorer["y"]
            outfield = [p for p in f.get(def_key, []) if p["player_id"] != gk_id]
            for d in outfield:
                dist = float(np.hypot(d["x"] - sx, d["y"] - sy))
                spd = float(d.get("speed", np.hypot(d.get("vx", 0.0), d.get("vy", 0.0))))
                scorer_dist_history.setdefault(d["player_id"], []).append((fnum, dist, spd))
            if outfield:
                nearest = min(outfield, key=lambda d: np.hypot(d["x"] - sx, d["y"] - sy))
                ndist = float(np.hypot(nearest["x"] - sx, nearest["y"] - sy))
                nspd = float(nearest.get("speed", np.hypot(nearest.get("vx", 0.0), nearest.get("vy", 0.0))))
                nearest_outfield_to_scorer_series.append({
                    "frame": fnum,
                    "time_s": round(float(f.get("time_s", 0.0)), 2),
                    "defender_id": nearest["player_id"],
                    "distance_m": round(ndist, 2),
                    "speed_mps": round(nspd, 2),
                })

        # Evaluate sampled frames using existing core engines
        for f in sampled_frames:
            fnum = int(f["frame"])
            def_players = f.get(def_key, [])
            att_players = f.get(att_key, [])
            outfield_defs = [p for p in def_players if p["player_id"] != gk_id]
            ball = f.get("ball", {})
            bx, by = ball.get("x"), ball.get("y")
            has_ball = bx is not None and by is not None

            # Pressing analysis (reuses PressingIntelligenceAnalyzer)
            press_res = self.pressing_analyzer.analyze_pressing_frame(
                frame=f,
                attacking_team=attacking_team,
                defending_team=defending_team,
            )
            pressure_score = float(press_res["pressure"]["total_pressure_score"]) if has_ball else None
            primary_presser_id = press_res["pressure"]["primary_presser_id"] if has_ball else None
            ttc_s = float(press_res["pressure"]["time_to_contact_s"]) if has_ball else None
            closing_speed = float(press_res["pressure"]["primary_closing_speed_mps"]) if has_ball else None
            ball_carrier_id = press_res["ball_carrier"]["player_id"] if press_res["ball_carrier"] else None

            # Defensive vulnerability analysis (reuses DefensiveVulnerabilityDetector)
            dv_res = self.defensive_detector.analyze_defensive_frame(
                defending_players=def_players,
                attacking_players=att_players,
                ball_pos=ball,
                carrier_pressure_score=pressure_score if pressure_score is not None else 0.0,
                defending_team=defending_team,
                defending_goal_x=resolved_goal_x,
            )

            # Outfield-only backline & broken-line check (prevents GK false positives)
            line_metrics = self._compute_outfield_line_metrics(outfield_defs, resolved_goal_x)

            # Pitch control at ball/scorer location (reuses PitchControlEngine)
            att_control_at_ball = None
            att_control_at_scorer = None
            ball_dist_to_goal = None
            if has_ball:
                ball_dist_to_goal = round(float(np.hypot(bx - resolved_goal_x, by - GOAL_CENTER_Y)), 2)
                ctrl_ball = self.pc_engine.evaluate_location_control(
                    target_x=bx,
                    target_y=by,
                    attacking_players=att_players,
                    defending_players=def_players,
                )
                att_control_at_ball = round(float(ctrl_ball["attacking_prob"]), 3)

            scorer = next((p for p in att_players if p["player_id"] == scorer_id), None)
            scorer_nearest_def_id = None
            scorer_nearest_dist = None
            if scorer and outfield_defs:
                ctrl_sc = self.pc_engine.evaluate_location_control(
                    target_x=scorer["x"],
                    target_y=scorer["y"],
                    attacking_players=att_players,
                    defending_players=def_players,
                )
                att_control_at_scorer = round(float(ctrl_sc["attacking_prob"]), 3)
                nd = min(outfield_defs, key=lambda d: np.hypot(d["x"] - scorer["x"], d["y"] - scorer["y"]))
                scorer_nearest_def_id = nd["player_id"]
                scorer_nearest_dist = round(float(np.hypot(nd["x"] - scorer["x"], nd["y"] - scorer["y"])), 2)

            top_vuln = max(dv_res["vulnerabilities"], key=lambda v: v["danger_score"]) if dv_res["vulnerabilities"] else None

            timeline.append({
                "frame": fnum,
                "time_s": round(float(f.get("time_s", 0.0)), 2),
                "timestamp_label": format_timestamp(float(f.get("time_s", 0.0))),
                "has_ball": has_ball,
                "ball": {"x": bx, "y": by},
                "ball_dist_to_goal_m": ball_dist_to_goal,
                "ball_carrier_id": ball_carrier_id,
                "pressure_score": round(pressure_score, 3) if pressure_score is not None else None,
                "primary_presser_id": primary_presser_id,
                "primary_closing_speed_mps": round(closing_speed, 2) if closing_speed is not None else None,
                "time_to_contact_s": round(ttc_s, 2) if ttc_s is not None else None,
                "is_coordinated_trap": bool(press_res["pressure"]["is_coordinated_trap"]) if has_ball else False,
                "active_cover_shadows": sum(1 for s in press_res["cover_shadows"] if s.get("is_active_block")),
                "convex_hull_area_m2": dv_res["convex_hull_area_m2"],
                "stretch_index_m": dv_res["stretch_index_m"],
                "midfield_defense_gap_m": dv_res["midfield_defense_gap_m"],
                "defensive_line_height_m": line_metrics["outfield_def_line_x"],
                "is_broken_line": line_metrics["outfield_is_broken"],
                "broken_defender_id": line_metrics["outfield_broken_defender_id"],
                "broken_depth_m": line_metrics["outfield_broken_depth_m"],
                "attacking_control_at_ball": att_control_at_ball,
                "attacking_control_at_scorer": att_control_at_scorer,
                "scorer_nearest_defender_id": scorer_nearest_def_id,
                "scorer_nearest_dist_m": scorer_nearest_dist,
                "top_vulnerability": top_vuln,
            })

        # Detect specific, evidence-backed mistakes
        mistakes = self._detect_mistakes(
            timeline=timeline,
            pre_shot_end_frame=int(goal_frame_obj["frame"]),
            assist_event=assist_event,
            shot_event=shot_event,
            scorer_id=scorer_id,
            assister_id=assister_id,
            scorer_dist_history=scorer_dist_history,
            nearest_outfield_to_scorer_series=nearest_outfield_to_scorer_series,
            defending_team=defending_team,
            gk_id=gk_id,
        )

        # Build player-level defensive accountability table
        accountability = self._build_accountability(
            scorer_dist_history=scorer_dist_history,
            mistakes=mistakes,
            assist_frame=int(assist_event["start_frame"]) if assist_event else None,
            shot_frame=int(goal_frame_obj["frame"]),
            gk_id=gk_id,
        )

        # Sort mistakes by severity score descending and ensure MM:SS.s timestamp_label
        mistakes.sort(key=lambda m: m["severity_score"], reverse=True)
        for m in mistakes:
            m["timestamp_label"] = format_timestamp(m.get("time_s"))

        # Attach counterfactual "ghost_fix" to the top 1-2 highest-severity mistakes
        max_reduction_pct = self._attach_ghost_fixes(
            mistakes=mistakes,
            ordered_frames=ordered_frames,
            timeline=timeline,
            defending_team=defending_team,
            attacking_team=attacking_team,
            scorer_id=scorer_id,
            gk_id=gk_id,
            max_fixes=2,
        )

        # Phase 3B: "How They Escaped" tactical breakdown
        escape_breakdown = self._build_escape_breakdown(
            ordered_frames=ordered_frames,
            timeline=timeline,
            goal_frame_obj=goal_frame_obj,
            assist_event=assist_event,
            defending_team=defending_team,
            attacking_team=attacking_team,
            resolved_goal_x=resolved_goal_x,
            scorer_id=scorer_id,
            assister_id=assister_id,
            gk_id=gk_id,
            mistakes=mistakes,
        )

        # Phase 3C: Live Goal Chance Timeline, Moment Options, Scorer Approach & Result-to-Goal
        chance_timeline, moment_chances, scorer_approach, goal_finish = self._build_phase3c_intelligence(
            ordered_frames=ordered_frames,
            timeline=timeline,
            goal_frame_obj=goal_frame_obj,
            assist_event=assist_event,
            shot_event=shot_event,
            defending_team=defending_team,
            attacking_team=attacking_team,
            resolved_goal_x=resolved_goal_x,
            scorer_id=scorer_id,
            assister_id=assister_id,
            gk_id=gk_id,
            mistakes=mistakes,
            escape_breakdown=escape_breakdown,
        )

        # Phase 4 + 15: Plain-English "Match of the Day" simple_summary + 1 Main Mistake breakdown
        simple_summary = self._build_simple_summary(
            ordered_frames=ordered_frames,
            goal_frame_obj=goal_frame_obj,
            defending_team=defending_team,
            attacking_team=attacking_team,
            scorer_id=scorer_id,
            assister_id=assister_id,
            mistakes=mistakes,
            escape_breakdown=escape_breakdown,
            moment_chances=moment_chances,
            scorer_approach=scorer_approach,
            goal_finish=goal_finish,
            player_role_labels=player_role_labels,
        )

        primary_mistake = mistakes[0] if mistakes else None

        summary = self._build_summary(
            defending_team=defending_team,
            attacking_team=attacking_team,
            goal_frame=int(goal_frame_obj["frame"]),
            goal_time_s=goal_time_s,
            scorer_id=scorer_id,
            assister_id=assister_id,
            mistakes=mistakes,
            resolved_goal_x=resolved_goal_x,
            goal_x_inferred=goal_x_inferred,
        )

        # Always attach role metadata on mistakes/ghost/bypass/options for UI & Pro inspection
        for m in mistakes:
            m["involved_defenders_display"] = [
                {
                    "player_id": pid,
                    "display_label": player_role_labels.get(pid, {}).get("full_label", _fmt_jersey(pid)),
                    "short_code": player_role_labels.get(pid, {}).get("short_code", pid.split("_")[-1]),
                }
                for pid in (m.get("involved_defenders") or [])
            ]
            gf = m.get("ghost_fix")
            if gf and gf.get("culprit_player_id"):
                cpid = gf["culprit_player_id"]
                info = player_role_labels.get(cpid, {})
                gf["display_label"] = info.get("full_label", _fmt_jersey(cpid))
                gf["short_code"] = info.get("short_code", cpid.split("_")[-1])
        if scorer_approach:
            for b in scorer_approach.get("defenders_bypassed") or []:
                bpid = b.get("player_id", "")
                info = player_role_labels.get(bpid, {})
                b["display_label"] = info.get("full_label", _fmt_jersey(bpid))
                b["short_code"] = info.get("short_code", b.get("jersey", ""))
        if moment_chances:
            for opt in moment_chances.get("options") or []:
                tpid = opt.get("target_player_id")
                if tpid:
                    info = player_role_labels.get(tpid, {})
                    opt["display_label"] = info.get("full_label", _fmt_jersey(tpid))
                    opt["short_code"] = info.get("short_code", opt.get("target_jersey", ""))
                    if use_tactical_roles and opt.get("action_type") == "PASS" and info.get("full_label"):
                        opt["label"] = f"Pass → {info['full_label']}"

        # When use_tactical_roles=True (uploaded videos), rewrite all prose copy to natural TV commentary
        if use_tactical_roles and player_role_labels:
            for m in mistakes:
                m["title"] = _replace_ids_with_roles(m.get("title", ""), player_role_labels)
                m["tactical_explanation"] = _replace_ids_with_roles(m.get("tactical_explanation", ""), player_role_labels)
                gf = m.get("ghost_fix")
                if gf:
                    gf["recommendation"] = _replace_ids_with_roles(gf.get("recommendation", ""), player_role_labels)
            if escape_breakdown:
                escape_breakdown["tactical_story"] = _replace_ids_with_roles(
                    escape_breakdown.get("tactical_story", ""), player_role_labels
                )
                for mech in escape_breakdown.get("escape_mechanisms") or []:
                    mech["detail"] = _replace_ids_with_roles(mech.get("detail", ""), player_role_labels)
                for st in escape_breakdown.get("timeline_steps") or []:
                    st["headline"] = _replace_ids_with_roles(st.get("headline", ""), player_role_labels)
                    st["detail"] = _replace_ids_with_roles(st.get("detail", ""), player_role_labels)
            if goal_finish:
                goal_finish["approach_to_goal_story"] = _replace_ids_with_roles(
                    goal_finish.get("approach_to_goal_story", ""), player_role_labels
                )
            if simple_summary:
                simple_summary["headline"] = _replace_ids_with_roles(simple_summary.get("headline", ""), player_role_labels)
                for ch in simple_summary.get("story_chapters") or []:
                    ch["body"] = _replace_ids_with_roles(ch.get("body", ""), player_role_labels)
                for tk in simple_summary.get("key_takeaways") or []:
                    tk["text"] = _replace_ids_with_roles(tk.get("text", ""), player_role_labels)
            summary = _replace_ids_with_roles(summary, player_role_labels)
            primary_mistake = mistakes[0] if mistakes else None

        limitations = [
            "Anonymous Metrica tracking identifiers are used; no real-world player names or tactical assignments are known.",
            "Mistake attribution reflects measured spatial proximity, kinematics, and model-derived pressure/pitch-control metrics; it cannot observe verbal communication, coaching instructions, or ball-watching orientation.",
            "If event data is omitted, the decisive shot/goal frame and scorer ID are inferred from ball tracking coordinates.",
            "Goal Chance (%) values are produced by a calibrated scikit-learn logistic regression xG model (training_source: metrica_shots_plus_geometry_priors); inspect Cross-Goal Model Validation for held-out ROC-AUC and Brier score.",
        ]
        if ball_coverage_pct < 90.0:
            limitations.append(
                f"Ball tracking is missing on {round(100.0 - ball_coverage_pct, 1)}% of frames; pressing and pitch-control checks are evaluated only on observed-ball frames."
            )

        return {
            "defending_team": defending_team,
            "attacking_team": attacking_team,
            "defending_goal_x": resolved_goal_x,
            "goal_x_inferred": goal_x_inferred,
            "goal_frame": int(goal_frame_obj["frame"]),
            "goal_time_s": goal_time_s,
            "goal_timestamp_label": format_timestamp(goal_time_s),
            "shot_event": shot_event,
            "assist_event": assist_event,
            "scorer_id": scorer_id,
            "assister_id": assister_id,
            "goalkeeper_id": gk_id,
            "frame_range": {"start": int(ordered_frames[0]["frame"]), "end": int(ordered_frames[-1]["frame"])},
            "total_frames": len(ordered_frames),
            "frames_analyzed": len(timeline),
            "data_quality": {
                "ball_coverage_pct": ball_coverage_pct,
                "min_defenders": min_defenders,
                "max_defenders": max_defenders,
                "status": "VALID" if ball_coverage_pct >= 60.0 and min_defenders >= 8 else "PARTIAL",
            },
            "mistakes": mistakes,
            "primary_mistake": primary_mistake,
            "max_counterfactual_reduction_pct": max_reduction_pct,
            "escape_breakdown": escape_breakdown,
            "chance_timeline": chance_timeline,
            "moment_chances": moment_chances,
            "scorer_approach": scorer_approach,
            "goal_finish": goal_finish,
            "simple_summary": simple_summary,
            "player_role_labels": player_role_labels,
            "model_meta": get_default_xg_model().get_compact_meta(),
            "defensive_accountability": accountability,
            "timeline": timeline,
            "summary": summary,
            "limitations": limitations,
        }

    @staticmethod
    def _classify_pitch_zone(x: float, y: float, defending_goal_x: float) -> str:
        """Maps pitch (x, y) into plain, natural football language relative to the defending goal."""
        dist_goal_x = abs(defending_goal_x - x)
        dy = y - GOAL_CENTER_Y
        is_right_goal = defending_goal_x > 52.5

        if abs(dy) <= 10.0:
            side = "middle"
        elif dy < -10.0:
            side = "right side" if is_right_goal else "left side"
        else:
            side = "left side" if is_right_goal else "right side"

        if dist_goal_x <= 6.0 and abs(dy) <= 9.5:
            return "six-yard box"
        if dist_goal_x <= 16.5 and abs(dy) <= 20.2:
            return "inside the penalty box" if side == "middle" else f"penalty box ({side})"
        if dist_goal_x <= 24.0:
            if side == "middle":
                return "edge of the box"
            return "right wing" if "right" in side else "left wing"
        if dist_goal_x <= 38.0:
            if side == "middle":
                return "outside the box"
            return "right wing" if "right" in side else "left wing"
        if dist_goal_x <= 60.0:
            return "centre of midfield" if side == "middle" else f"wide midfield ({side})"
        return "near halfway" if side == "middle" else f"wide near halfway ({side})"

    def _compute_shot_geometry_and_chance(
        self,
        pos_x: float,
        pos_y: float,
        defending_goal_x: float,
        def_players: List[Dict[str, Any]],
        att_players: List[Dict[str, Any]],
        gk_id: Optional[str],
        carrier_pressure: float = 0.25,
    ) -> Dict[str, Any]:
        """
        Computes explainable geometric shot metrics and a heuristic Goal Chance (%).
        Explicitly NOT a calibrated historical xG model.
        """
        dx_c = defending_goal_x - pos_x
        dy_c = GOAL_CENTER_Y - pos_y
        shot_dist = float(np.hypot(dx_c, dy_c))

        v1 = np.array([defending_goal_x - pos_x, GOAL_POST_LOW_Y - pos_y], dtype=float)
        v2 = np.array([defending_goal_x - pos_x, GOAL_POST_HIGH_Y - pos_y], dtype=float)
        n1, n2 = float(np.linalg.norm(v1)), float(np.linalg.norm(v2))
        if n1 > 1e-4 and n2 > 1e-4:
            cos_theta = float(np.clip(np.dot(v1, v2) / (n1 * n2), -1.0, 1.0))
            open_angle_deg = float(np.degrees(np.arccos(cos_theta)))
        else:
            open_angle_deg = 180.0

        # Count defenders (including GK) inside the shot cone triangle
        def _cross2(a: np.ndarray, b: np.ndarray) -> float:
            return float(a[0] * b[1] - a[1] * b[0])

        origin = np.array([pos_x, pos_y], dtype=float)
        p_low = np.array([defending_goal_x, GOAL_POST_LOW_Y], dtype=float)
        p_high = np.array([defending_goal_x, GOAL_POST_HIGH_Y], dtype=float)
        d1 = p_low - origin
        d2 = p_high - origin
        d_edge = p_high - p_low

        blockers_in_cone = 0
        outfield_dists = []
        gk_offset = None

        for d in def_players:
            dp = np.array([float(d["x"]), float(d["y"])], dtype=float)
            dist_to_shooter = float(np.hypot(dp[0] - pos_x, dp[1] - pos_y))
            if d.get("player_id") == gk_id:
                if shot_dist > 1e-4:
                    num = abs(dy_c * dp[0] - dx_c * dp[1] + defending_goal_x * pos_y - GOAL_CENTER_Y * pos_x)
                    gk_offset = float(num / shot_dist)
                else:
                    gk_offset = dist_to_shooter
            else:
                outfield_dists.append(dist_to_shooter)

            # Check if defender sits strictly inside the shot triangle
            if 0.3 <= dist_to_shooter <= shot_dist + 0.5:
                c1 = _cross2(d1, dp - origin)
                c2 = _cross2(d_edge, dp - p_low)
                c3 = _cross2(-d2, dp - p_high)
                has_neg = (c1 < 0) or (c2 < 0) or (c3 < 0)
                has_pos = (c1 > 0) or (c2 > 0) or (c3 > 0)
                if not (has_neg and has_pos):
                    blockers_in_cone += 1

        nearest_blocker = min(outfield_dists) if outfield_dists else shot_dist
        ctrl = self.pc_engine.evaluate_location_control(
            target_x=pos_x,
            target_y=pos_y,
            attacking_players=att_players,
            defending_players=def_players,
        )
        att_ctrl = float(ctrl["attacking_prob"])
        carrier_freedom = float(np.clip(1.0 - carrier_pressure, 0.1, 1.0))
        is_inside_box = abs(defending_goal_x - pos_x) <= 16.5 and abs(pos_y - GOAL_CENTER_Y) <= 20.16

        model_type = "calibrated_logistic_xg"
        is_calibrated = True
        try:
            xg_model = get_default_xg_model()
            goal_chance_pct = xg_model.predict_chance_pct(
                shot_distance_m=shot_dist,
                open_goal_angle_deg=open_angle_deg,
                blockers_in_cone=blockers_in_cone,
                nearest_blocker_dist_m=nearest_blocker,
                goalkeeper_offset_m=gk_offset,
                carrier_pressure=carrier_pressure,
                is_inside_box=is_inside_box,
            )
            # Blend slight Spearman pitch control modulation for off-ball danger continuity
            goal_chance_pct = round(float(np.clip(goal_chance_pct * (0.85 + 0.30 * att_ctrl), 1.0, 95.0)), 1)
        except Exception:
            model_type = "geometric_threat_heuristic"
            is_calibrated = False
            dist_factor = float(np.exp(-shot_dist / 18.0))
            angle_factor = float(np.clip(open_angle_deg / 42.0, 0.05, 1.0))
            blocker_factor = float(max(0.32, 0.86 ** blockers_in_cone))
            freedom_factor = 0.55 + 0.45 * carrier_freedom
            control_factor = 0.60 + 0.40 * att_ctrl
            raw_pct = 100.0 * (0.55 * dist_factor + 0.45 * angle_factor) * blocker_factor * freedom_factor * control_factor
            goal_chance_pct = round(float(np.clip(raw_pct, 1.0, 95.0)), 1)

        return {
            "shot_distance_m": round(shot_dist, 2),
            "open_goal_angle_deg": round(open_angle_deg, 1),
            "blockers_in_cone": blockers_in_cone,
            "nearest_blocker_dist_m": round(nearest_blocker, 2),
            "goalkeeper_offset_m": round(gk_offset, 2) if gk_offset is not None else None,
            "goal_chance_pct": goal_chance_pct,
            "home_stop_prob_pct": round(100.0 - goal_chance_pct, 1),
            "attacking_control_prob": round(att_ctrl, 3),
            "model_type": model_type,
            "is_calibrated_probability": is_calibrated,
        }

    def _build_phase3c_intelligence(
        self,
        ordered_frames: List[Dict[str, Any]],
        timeline: List[Dict[str, Any]],
        goal_frame_obj: Dict[str, Any],
        assist_event: Optional[Dict[str, Any]],
        shot_event: Optional[Dict[str, Any]],
        defending_team: str,
        attacking_team: str,
        resolved_goal_x: float,
        scorer_id: Optional[str],
        assister_id: Optional[str],
        gk_id: Optional[str],
        mistakes: List[Dict[str, Any]],
        escape_breakdown: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Optional[Dict[str, Any]], Dict[str, Any]]:
        """Builds chance_timeline, moment_chances, scorer_approach, and goal_finish."""
        _, def_key, att_key = _team_keys(defending_team)
        goal_fnum = int(goal_frame_obj["frame"])
        goal_time_s = round(float(goal_frame_obj.get("time_s", 0.0)), 2)
        goal_ts = format_timestamp(goal_time_s)

        pre_tl = [t for t in timeline if t["frame"] <= goal_fnum]
        if not pre_tl:
            pre_tl = timeline
        frame_by_num = {int(f["frame"]): f for f in ordered_frames}

        # 1. Live Goal Chance Timeline
        chance_timeline: List[Dict[str, Any]] = []
        chance_by_frame: Dict[int, float] = {}
        for t in pre_tl:
            fnum = int(t["frame"])
            fobj = frame_by_num.get(fnum)
            if not fobj:
                continue
            bx, by = t["ball"].get("x"), t["ball"].get("y")
            if bx is None or by is None:
                sc = next((p for p in fobj.get(att_key, []) if p["player_id"] == scorer_id), None)
                if not sc:
                    continue
                px, py = float(sc["x"]), float(sc["y"])
            else:
                px, py = float(bx), float(by)

            pressure = float(t["pressure_score"]) if t["pressure_score"] is not None else 0.25
            geom = self._compute_shot_geometry_and_chance(
                pos_x=px,
                pos_y=py,
                defending_goal_x=resolved_goal_x,
                def_players=fobj.get(def_key, []),
                att_players=fobj.get(att_key, []),
                gk_id=gk_id,
                carrier_pressure=pressure,
            )
            chance_by_frame[fnum] = geom["goal_chance_pct"]
            chance_timeline.append({
                "frame": fnum,
                "time_s": t["time_s"],
                "timestamp_label": format_timestamp(t["time_s"]),
                "goal_chance_pct": geom["goal_chance_pct"],
                "home_stop_prob_pct": geom["home_stop_prob_pct"],
                "ball_zone": self._classify_pitch_zone(px, py, resolved_goal_x),
                "model_type": geom["model_type"],
                "is_calibrated_probability": geom["is_calibrated_probability"],
            })

        # Ensure goal_frame itself has a chance entry
        g_defs = goal_frame_obj.get(def_key, [])
        g_atts = goal_frame_obj.get(att_key, [])
        g_scorer = next((p for p in g_atts if p["player_id"] == scorer_id), None)
        g_ball = goal_frame_obj.get("ball", {})
        if g_scorer is not None:
            fx, fy = float(g_scorer["x"]), float(g_scorer["y"])
        elif g_ball.get("x") is not None and g_ball.get("y") is not None:
            fx, fy = float(g_ball["x"]), float(g_ball["y"])
        else:
            fx, fy = resolved_goal_x, GOAL_CENTER_Y

        goal_tl = next((t for t in pre_tl if int(t["frame"]) == goal_fnum), None)
        goal_pressure = float(goal_tl["pressure_score"]) if (goal_tl and goal_tl["pressure_score"] is not None) else 0.25
        final_geom = self._compute_shot_geometry_and_chance(
            pos_x=fx,
            pos_y=fy,
            defending_goal_x=resolved_goal_x,
            def_players=g_defs,
            att_players=g_atts,
            gk_id=gk_id,
            carrier_pressure=goal_pressure,
        )
        chance_by_frame[goal_fnum] = final_geom["goal_chance_pct"]

        # Annotate every mistake with chance_delta_pct
        for m in mistakes:
            if not chance_timeline:
                m["chance_delta_pct"] = 0.0
                continue
            f_start = int(m["frame_range"]["start"])
            f_key = int(m["key_frame"])
            before_c = min(chance_timeline, key=lambda c: abs(c["frame"] - f_start))["goal_chance_pct"]
            after_candidates = [c["goal_chance_pct"] for c in chance_timeline if f_start <= c["frame"] <= min(goal_fnum, f_key + 15)]
            after_c = max(after_candidates) if after_candidates else min(chance_timeline, key=lambda c: abs(c["frame"] - f_key))["goal_chance_pct"]
            m["chance_delta_pct"] = round(max(0.0, float(after_c - before_c)), 1)

        # 2. Moments & Options (reuses TacticalDecisionIntelligenceEngine)
        breakdown_fnum = int(escape_breakdown["local_matchup"]["frame"])
        breakdown_fobj = frame_by_num.get(breakdown_fnum) or goal_frame_obj
        bd_time_s = round(float(breakdown_fobj.get("time_s", 0.0)), 2)

        dec_eval = self.decision_engine.evaluate_decision_frame(
            frame_data=breakdown_fobj,
            actual_event=assist_event or shot_event,
            attacking_team=attacking_team,
            attacking_goal_x=resolved_goal_x,
        )
        options_out: List[Dict[str, Any]] = []
        for alt in dec_eval.get("alternatives", []):
            dest = alt["destination"]
            dest_geom = self._compute_shot_geometry_and_chance(
                pos_x=float(dest["x"]),
                pos_y=float(dest["y"]),
                defending_goal_x=resolved_goal_x,
                def_players=breakdown_fobj.get(def_key, []),
                att_players=breakdown_fobj.get(att_key, []),
                gk_id=gk_id,
                carrier_pressure=0.20,
            )
            atype = alt["action_type"]
            if atype == "SHOT":
                lbl = f"Shot ({dest_geom['shot_distance_m']:.0f}m)"
                g_pct = dest_geom["goal_chance_pct"]
                if breakdown_fobj.get("ball", {}).get("x") is not None:
                    shot_from_ball = self._compute_shot_geometry_and_chance(
                        pos_x=float(breakdown_fobj["ball"]["x"]),
                        pos_y=float(breakdown_fobj["ball"]["y"]),
                        defending_goal_x=resolved_goal_x,
                        def_players=breakdown_fobj.get(def_key, []),
                        att_players=breakdown_fobj.get(att_key, []),
                        gk_id=gk_id,
                        carrier_pressure=goal_pressure,
                    )
                    g_pct = shot_from_ball["goal_chance_pct"]
            elif atype == "PASS":
                lbl = f"Pass → {attacking_team} #{alt.get('target_jersey') or '?'}"
                g_pct = dest_geom["goal_chance_pct"]
            else:
                lbl = "Carry into space"
                g_pct = dest_geom["goal_chance_pct"]

            options_out.append({
                "action_type": atype,
                "target_player_id": alt.get("target_player_id"),
                "target_jersey": alt.get("target_jersey"),
                "label": lbl,
                "is_actual_decision": bool(alt.get("is_actual_decision")),
                "success_prob_pct": round(float(alt.get("execution_success_prob", 0.5)) * 100.0, 1),
                "goal_chance_pct": g_pct,
                "xt_gain": alt.get("xt_gain", 0.0),
                "risk_level": alt.get("risk_level", "Moderate Risk"),
            })

        options_out.sort(
            key=lambda o: (1 if o["is_actual_decision"] else 0, o["goal_chance_pct"] * (o["success_prob_pct"] / 100.0)),
            reverse=True,
        )
        start_chance = chance_timeline[0]["goal_chance_pct"] if chance_timeline else final_geom["goal_chance_pct"]
        after_mistake_chance = (
            min(chance_timeline, key=lambda c: abs(c["frame"] - breakdown_fnum))["goal_chance_pct"]
            if chance_timeline
            else final_geom["goal_chance_pct"]
        )
        # If mistake spiked later (e.g. shot reception), use max up to goal
        if chance_timeline:
            after_mistake_chance = max(after_mistake_chance, chance_timeline[-1]["goal_chance_pct"])

        xg_meta = get_default_xg_model().get_compact_meta()
        moment_chances = {
            "model_type": xg_meta["model_type"],
            "is_calibrated_probability": xg_meta["is_calibrated_probability"],
            "model_meta": xg_meta,
            "frame": int(breakdown_fobj["frame"]),
            "time_s": bd_time_s,
            "timestamp_label": format_timestamp(bd_time_s),
            "chance_before_mistake_pct": start_chance,
            "chance_after_mistake_pct": after_mistake_chance,
            "chance_at_goal_pct": final_geom["goal_chance_pct"],
            "home_stop_chance_pct": final_geom["home_stop_prob_pct"],
            "options": options_out[:5],
        }

        # 3. Scorer Approach Path
        pre_frames = [f for f in ordered_frames if int(f["frame"]) <= goal_fnum]
        if not pre_frames:
            pre_frames = ordered_frames

        scorer_approach: Optional[Dict[str, Any]] = None
        bypassed_list: List[Dict[str, Any]] = []
        if scorer_id:
            sc_samples = []
            for f in pre_frames:
                sc = next((p for p in f.get(att_key, []) if p["player_id"] == scorer_id), None)
                if sc:
                    sc_samples.append((f, sc))

            if sc_samples:
                # Run distance & kinematics
                run_dist = 0.0
                peak_spd = 0.0
                peak_acc = -1e9
                burst_ts = format_timestamp(float(sc_samples[0][0].get("time_s", 0.0)))
                for idx, (f, sc) in enumerate(sc_samples):
                    spd = float(sc.get("speed", np.hypot(sc.get("vx", 0.0), sc.get("vy", 0.0))))
                    acc = float(sc.get("acceleration", 0.0))
                    if spd > peak_spd:
                        peak_spd = spd
                    if acc > peak_acc:
                        peak_acc = acc
                        burst_ts = format_timestamp(float(f.get("time_s", 0.0)))
                    if idx > 0:
                        prev_sc = sc_samples[idx - 1][1]
                        step = float(np.hypot(sc["x"] - prev_sc["x"], sc["y"] - prev_sc["y"]))
                        if step < 3.0:
                            run_dist += step

                if peak_acc <= 0.0:
                    # Fallback burst time to peak speed frame
                    best_f, _ = max(sc_samples, key=lambda item: float(item[1].get("speed", 0.0)))
                    burst_ts = format_timestamp(float(best_f.get("time_s", 0.0)))

                start_f, start_sc = sc_samples[0]
                end_f, end_sc = sc_samples[-1]
                sx, sy = float(start_sc["x"]), float(start_sc["y"])
                ex, ey = float(end_sc["x"]), float(end_sc["y"])
                lat_shift = abs(ey - sy)
                long_prog = abs(resolved_goal_x - sx) - abs(resolved_goal_x - ex)
                start_center_off = abs(sy - GOAL_CENTER_Y)
                end_center_off = abs(ey - GOAL_CENTER_Y)

                # Classify approach pattern from trajectory geometry
                assist_from_wide = (
                    assist_event is not None
                    and assist_event.get("start_y_m") is not None
                    and abs(float(assist_event["start_y_m"]) - GOAL_CENTER_Y) >= 12.0
                )
                if assist_from_wide and abs(resolved_goal_x - ex) <= 14.0 and end_center_off <= 10.0:
                    pattern = "BACK_POST_OR_CUTBACK_ARRIVAL"
                elif start_center_off >= 15.0 and (start_center_off - end_center_off) >= 5.0:
                    pattern = "WIDE_CUT_INSIDE"
                elif start_center_off <= 12.0 and end_center_off <= 12.0 and long_prog >= 3.0:
                    pattern = "CENTRAL_SEAM_SPLIT"
                elif lat_shift >= 4.0 and long_prog >= 4.0:
                    pattern = "DIAGONAL_BLINDSIDE_RUN"
                else:
                    pattern = "DIRECT_COUNTER_CARRY"

                # Defenders bypassed by scorer
                def_track: Dict[str, List[Tuple[int, float, float, float, float]]] = {}
                for f, sc in sc_samples:
                    fnum = int(f["frame"])
                    ft = float(f.get("time_s", 0.0))
                    sc_gx_dist = abs(resolved_goal_x - float(sc["x"]))
                    for d in f.get(def_key, []):
                        did = d.get("player_id")
                        if not did or did == gk_id:
                            continue
                        gap = float(np.hypot(d["x"] - sc["x"], d["y"] - sc["y"]))
                        d_gx_dist = abs(resolved_goal_x - float(d["x"]))
                        d_spd = float(d.get("speed", np.hypot(d.get("vx", 0.0), d.get("vy", 0.0))))
                        def_track.setdefault(did, []).append((fnum, ft, gap, d_gx_dist - sc_gx_dist, d_spd))

                for did, hist in def_track.items():
                    if len(hist) < 2:
                        continue
                    min_pt = min(hist, key=lambda h: h[2])
                    final_pt = hist[-1]
                    gap_gain = final_pt[2] - min_pt[2]
                    overtook = (hist[0][3] < -1.0 and final_pt[3] > 0.5)
                    if min_pt[2] <= 10.0 and ((min_pt[2] <= 6.5 and gap_gain >= 2.0) or overtook):
                        # Infer concise reason
                        if peak_spd - final_pt[4] >= 1.2 and overtook:
                            how = "beaten_for_pace"
                        elif any(
                            m["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT" and did in m.get("involved_defenders", [])
                            for m in escape_breakdown.get("escape_mechanisms", [])
                        ):
                            how = "drawn_toward_ball"
                        else:
                            how = "blindside_angle"
                        bypassed_list.append({
                            "player_id": did,
                            "jersey": did.split("_")[-1],
                            "timestamp_label": format_timestamp(final_pt[1]),
                            "min_gap_m": round(min_pt[2], 2),
                            "final_gap_m": round(final_pt[2], 2),
                            "how_bypassed": how,
                        })
                bypassed_list.sort(key=lambda b: b["min_gap_m"])
                bypassed_list = bypassed_list[:4]

                # Sample up to 18 points for pitch approach_path visualization
                path_stride = max(1, len(sc_samples) // 16)
                sampled_sc = sc_samples[::path_stride]
                if sampled_sc[-1][0]["frame"] != sc_samples[-1][0]["frame"]:
                    sampled_sc.append(sc_samples[-1])

                approach_path = []
                for f, sc in sampled_sc:
                    fnum = int(f["frame"])
                    ft = round(float(f.get("time_s", 0.0)), 2)
                    nearest_chance = chance_by_frame.get(fnum)
                    if nearest_chance is None and chance_by_frame:
                        closest_k = min(chance_by_frame.keys(), key=lambda k: abs(k - fnum))
                        nearest_chance = chance_by_frame[closest_k]
                    approach_path.append({
                        "frame": fnum,
                        "time_s": ft,
                        "timestamp_label": format_timestamp(ft),
                        "x": round(float(sc["x"]), 2),
                        "y": round(float(sc["y"]), 2),
                        "speed": round(float(sc.get("speed", 0.0)), 2),
                        "goal_chance_pct": nearest_chance if nearest_chance is not None else final_geom["goal_chance_pct"],
                    })

                scorer_approach = {
                    "scorer_id": scorer_id,
                    "scorer_jersey": scorer_id.split("_")[-1],
                    "start_zone": self._classify_pitch_zone(sx, sy, resolved_goal_x),
                    "finish_zone": self._classify_pitch_zone(ex, ey, resolved_goal_x),
                    "run_distance_m": round(run_dist, 1),
                    "peak_speed_mps": round(peak_spd, 2),
                    "acceleration_burst_time": burst_ts,
                    "approach_pattern": pattern,
                    "defenders_bypassed": bypassed_list,
                    "approach_path": approach_path,
                }

        # 4. Result to Goal (goal_finish)
        scorer_lbl = _fmt_jersey(scorer_id)
        top_mistake = mistakes[0] if mistakes else None
        spike_txt = (
            f"{top_mistake['title']} spiked the threat to {after_mistake_chance:.1f}%"
            if top_mistake
            else f"pressure dropped as play reached {after_mistake_chance:.1f}%"
        )
        bypass_txt = ""
        if bypassed_list:
            names = ", ".join(f"{b['player_id'].split('_')[0]} #{b['jersey']}" for b in bypassed_list[:2])
            bypass_txt = f" bypassing {names}"

        gk_note = (
            f" with GK {final_geom['goalkeeper_offset_m']:.1f}m off the shot line"
            if final_geom["goalkeeper_offset_m"] is not None
            else ""
        )
        if scorer_approach:
            sz = scorer_approach["start_zone"]
            fz = scorer_approach["finish_zone"]
            if sz == fz:
                move_phrase = f"found space in the {fz.replace('inside the ', '')}"
            elif fz.startswith("inside "):
                move_phrase = f"moved from the {sz} {fz}"
            else:
                move_phrase = f"moved from the {sz} into the {fz}"
        else:
            move_phrase = "moved into the box"

        approach_story = (
            f"Starting at {start_chance:.1f}% goal chance (calibrated xG), {spike_txt}. "
            f"{scorer_lbl} {move_phrase}{bypass_txt} at {goal_ts}, "
            f"finishing from {final_geom['shot_distance_m']:.1f}m with a {final_geom['open_goal_angle_deg']:.1f}° open angle "
            f"and {final_geom['nearest_blocker_dist_m']:.1f}m to the nearest blocker{gk_note} "
            f"(final chance: {final_geom['goal_chance_pct']:.1f}%)."
        )

        goal_finish = {
            "shot_distance_m": final_geom["shot_distance_m"],
            "open_goal_angle_deg": final_geom["open_goal_angle_deg"],
            "nearest_blocker_dist_m": final_geom["nearest_blocker_dist_m"],
            "goalkeeper_offset_m": final_geom["goalkeeper_offset_m"],
            "blockers_in_cone": final_geom["blockers_in_cone"],
            "final_goal_chance_pct": final_geom["goal_chance_pct"],
            "model_type": final_geom["model_type"],
            "is_calibrated_probability": final_geom["is_calibrated_probability"],
            "model_meta": xg_meta,
            "approach_to_goal_story": approach_story,
        }

        return chance_timeline, moment_chances, scorer_approach, goal_finish

    def _build_escape_breakdown(
        self,
        ordered_frames: List[Dict[str, Any]],
        timeline: List[Dict[str, Any]],
        goal_frame_obj: Dict[str, Any],
        assist_event: Optional[Dict[str, Any]],
        defending_team: str,
        attacking_team: str,
        resolved_goal_x: float,
        scorer_id: Optional[str],
        assister_id: Optional[str],
        gk_id: Optional[str],
        mistakes: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Computes Phase 3B 'How They Escaped' tactical breakdown:
        1. local_matchup (e.g., 4v2 inside danger zone)
        2. escape_mechanisms (real spatial failures only)
        3. plain-English tactical_story & 3 chronological timeline_steps with MM:SS.s labels
        """
        _, def_key, att_key = _team_keys(defending_team)
        goal_fnum = int(goal_frame_obj["frame"])
        goal_time_s = float(goal_frame_obj.get("time_s", 0.0))

        pre_frames = [f for f in ordered_frames if int(f["frame"]) <= goal_fnum]
        if not pre_frames:
            pre_frames = ordered_frames

        setup_frame_obj = pre_frames[0]
        if assist_event is not None:
            assist_fnum = int(assist_event["start_frame"])
            breakdown_frame_obj = min(pre_frames, key=lambda f: abs(int(f["frame"]) - assist_fnum))
        else:
            target_t = max(float(pre_frames[0].get("time_s", 0.0)), goal_time_s - 2.0)
            breakdown_frame_obj = min(pre_frames, key=lambda f: abs(float(f.get("time_s", 0.0)) - target_t))

        def _count_danger_zone(frame_obj: Dict[str, Any]) -> Tuple[int, int, List[Dict[str, Any]], List[Dict[str, Any]]]:
            outfield_defs = [p for p in frame_obj.get(def_key, []) if p.get("player_id") != gk_id]
            atts = list(frame_obj.get(att_key, []))
            ball = frame_obj.get("ball", {})
            bx, by = ball.get("x"), ball.get("y")
            final_third_min = 70.0 if resolved_goal_x > (PITCH_DIMS.length / 2.0) else 0.0
            final_third_max = PITCH_DIMS.length if resolved_goal_x > (PITCH_DIMS.length / 2.0) else 35.0

            def _filter_radius(radius_m: float) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
                def _in_zone(p: Dict[str, Any]) -> bool:
                    px, py = p.get("x"), p.get("y")
                    if px is None or py is None:
                        return False
                    in_final_third = final_third_min <= float(px) <= final_third_max
                    near_ball = (
                        bx is not None and by is not None
                        and np.hypot(float(px) - float(bx), float(py) - float(by)) <= radius_m
                    )
                    return in_final_third or near_ball

                return [p for p in outfield_defs if _in_zone(p)], [p for p in atts if _in_zone(p)]

            zone_defs, zone_atts = _filter_radius(18.0)
            # Phase 4 guard: never show "0v0" when ball/play sits slightly outside 18m / final third
            if (len(zone_defs) + len(zone_atts)) < 2:
                zone_defs, zone_atts = _filter_radius(25.0)
            if (len(zone_defs) + len(zone_atts)) < 2 and (outfield_defs or atts):
                zone_defs, zone_atts = outfield_defs, atts
            return len(zone_defs), len(zone_atts), zone_defs, zone_atts

        n_def, n_att, bf_defs, bf_atts = _count_danger_zone(breakdown_frame_obj)
        gf_def, gf_att, _, _ = _count_danger_zone(goal_frame_obj)

        diff = n_def - n_att
        if diff > 0:
            adv_label = f"{defending_team} +{diff}"
        elif diff < 0:
            adv_label = f"{attacking_team} +{abs(diff)}"
        else:
            adv_label = "Even"

        bf_time = round(float(breakdown_frame_obj.get("time_s", 0.0)), 2)
        bf_fnum = int(breakdown_frame_obj["frame"])

        local_matchup = {
            "frame": bf_fnum,
            "time_s": bf_time,
            "timestamp_label": format_timestamp(bf_time),
            "defenders_in_zone": n_def,
            "attackers_in_zone": n_att,
            "ratio_label": f"{n_def}v{n_att}",
            "numerical_advantage": adv_label,
            "goal_frame_defenders": gf_def,
            "goal_frame_attackers": gf_att,
            "goal_frame_ratio_label": f"{gf_def}v{gf_att}",
        }

        # Detect Escape Mechanisms from real tracking coordinates
        mechanisms: List[Dict[str, Any]] = []
        stride = max(1, len(pre_frames) // 20)
        check_frames = pre_frames[::stride]
        if breakdown_frame_obj not in check_frames:
            check_frames.append(breakdown_frame_obj)
        check_frames.sort(key=lambda f: int(f["frame"]))

        # Mechanism 1: BALL_MAGNET_DOUBLE_COMMIT
        best_double = None
        for f in check_frames:
            ball = f.get("ball", {})
            bx, by = ball.get("x"), ball.get("y")
            if bx is None or by is None:
                continue
            outfield = [p for p in f.get(def_key, []) if p.get("player_id") != gk_id]
            atts = list(f.get(att_key, []))
            if not outfield or len(atts) < 2:
                continue
            carrier = min(atts, key=lambda p: np.hypot(p["x"] - bx, p["y"] - by))
            close_defs = [
                d for d in outfield
                if np.hypot(d["x"] - carrier["x"], d["y"] - carrier["y"]) <= 4.5
            ]
            if len(close_defs) < 2:
                continue
            for a in atts:
                if a["player_id"] == carrier["player_id"]:
                    continue
                if np.hypot(a["x"] - bx, a["y"] - by) > 18.0:
                    continue
                nearest_d = min(float(np.hypot(d["x"] - a["x"], d["y"] - a["y"])) for d in outfield)
                if nearest_d >= 3.5:
                    if best_double is None or nearest_d > best_double["free_space_m"]:
                        ft = round(float(f.get("time_s", 0.0)), 2)
                        best_double = {
                            "mechanism_type": "BALL_MAGNET_DOUBLE_COMMIT",
                            "label": "Double-Commit to Ball",
                            "frame": int(f["frame"]),
                            "time_s": ft,
                            "timestamp_label": format_timestamp(ft),
                            "involved_defenders": [d["player_id"] for d in close_defs[:3]],
                            "involved_attackers": [carrier["player_id"], a["player_id"]],
                            "free_space_m": round(nearest_d, 1),
                            "evidence": {
                                "committers_count": len(close_defs),
                                "free_attacker_id": a["player_id"],
                                "free_space_m": round(nearest_d, 2),
                            },
                            "detail": (
                                f"{len(close_defs)} {defending_team} defenders ({', '.join(_fmt_jersey(d['player_id']) for d in close_defs[:2])}) "
                                f"converged within 4.5m of {_fmt_jersey(carrier['player_id'])}, leaving {_fmt_jersey(a['player_id'])} "
                                f"with {nearest_d:.1f}m of space at {format_timestamp(ft)}."
                            ),
                        }
        if best_double is not None:
            mechanisms.append(best_double)

        # Mechanism 2: SPLIT_SEAM_OPENED
        if len(check_frames) >= 2:
            early_f = check_frames[0]
            late_f = breakdown_frame_obj
            early_defs = {p["player_id"]: p for p in early_f.get(def_key, []) if p.get("player_id") != gk_id}
            late_defs_list = [p for p in late_f.get(def_key, []) if p.get("player_id") != gk_id]
            late_ball = late_f.get("ball", {})
            lbx, lby = late_ball.get("x"), late_ball.get("y")
            if lbx is not None and lby is not None and len(late_defs_list) >= 2:
                # Pick two outfield defenders nearest the ball at breakdown frame that also existed early
                common = [d for d in late_defs_list if d["player_id"] in early_defs]
                common.sort(key=lambda d: np.hypot(d["x"] - lbx, d["y"] - lby))
                if len(common) >= 2:
                    d1_late, d2_late = common[0], common[1]
                    d1_early, d2_early = early_defs[d1_late["player_id"]], early_defs[d2_late["player_id"]]
                    gap_early = float(np.hypot(d1_early["x"] - d2_early["x"], d1_early["y"] - d2_early["y"]))
                    gap_late = float(np.hypot(d1_late["x"] - d2_late["x"], d1_late["y"] - d2_late["y"]))
                    widening = gap_late - gap_early
                    mid_x = (d1_late["x"] + d2_late["x"]) / 2.0
                    mid_y = (d1_late["y"] + d2_late["y"]) / 2.0
                    ball_dist_seam = float(np.hypot(lbx - mid_x, lby - mid_y))
                    if widening >= 2.0 and gap_late >= 5.5 and ball_dist_seam <= 10.0:
                        mechanisms.append({
                            "mechanism_type": "SPLIT_SEAM_OPENED",
                            "label": "Split Seam Opened",
                            "frame": bf_fnum,
                            "time_s": bf_time,
                            "timestamp_label": format_timestamp(bf_time),
                            "involved_defenders": [d1_late["player_id"], d2_late["player_id"]],
                            "involved_attackers": [scorer_id] if scorer_id else [],
                            "evidence": {
                                "initial_gap_m": round(gap_early, 2),
                                "final_gap_m": round(gap_late, 2),
                                "gap_widening_m": round(widening, 2),
                            },
                            "detail": (
                                f"The seam between {_fmt_jersey(d1_late['player_id'])} and {_fmt_jersey(d2_late['player_id'])} "
                                f"widened from {gap_early:.1f}m to {gap_late:.1f}m (+{widening:.1f}m) by {format_timestamp(bf_time)}, "
                                f"opening a direct lane toward goal."
                            ),
                        })

        # Mechanism 3: OFF_BALL_DECOY_DRAG
        if scorer_id and len(check_frames) >= 2:
            early_f = check_frames[0]
            late_f = breakdown_frame_obj
            early_att = {p["player_id"]: p for p in early_f.get(att_key, [])}
            late_att = {p["player_id"]: p for p in late_f.get(att_key, [])}
            early_def = {p["player_id"]: p for p in early_f.get(def_key, []) if p.get("player_id") != gk_id}
            late_def = {p["player_id"]: p for p in late_f.get(def_key, []) if p.get("player_id") != gk_id}
            sc_early = early_att.get(scorer_id)
            sc_late = late_att.get(scorer_id)
            late_ball = late_f.get("ball", {})
            lbx, lby = late_ball.get("x"), late_ball.get("y")
            carrier_late = (
                min(late_att.values(), key=lambda p: np.hypot(p["x"] - lbx, p["y"] - lby))["player_id"]
                if (lbx is not None and lby is not None and late_att)
                else None
            )
            if sc_early and sc_late:
                best_drag = None
                for pid, a_late in late_att.items():
                    if pid in (scorer_id, carrier_late) or pid not in early_att:
                        continue
                    a_early = early_att[pid]
                    move_dist = float(np.hypot(a_late["x"] - a_early["x"], a_late["y"] - a_early["y"]))
                    if move_dist < 3.0:
                        continue
                    for did, d_late in late_def.items():
                        if did not in early_def:
                            continue
                        d_early = early_def[did]
                        if np.hypot(d_late["x"] - a_late["x"], d_late["y"] - a_late["y"]) <= 4.5:
                            dist_sc_early = float(np.hypot(d_early["x"] - sc_early["x"], d_early["y"] - sc_early["y"]))
                            dist_sc_late = float(np.hypot(d_late["x"] - sc_late["x"], d_late["y"] - sc_late["y"]))
                            gain = dist_sc_late - dist_sc_early
                            if gain >= 2.0:
                                if best_drag is None or gain > best_drag["evidence"]["scorer_space_gain_m"]:
                                    best_drag = {
                                        "mechanism_type": "OFF_BALL_DECOY_DRAG",
                                        "label": "Off-Ball Decoy Drag",
                                        "frame": bf_fnum,
                                        "time_s": bf_time,
                                        "timestamp_label": format_timestamp(bf_time),
                                        "involved_defenders": [did],
                                        "involved_attackers": [pid, scorer_id],
                                        "evidence": {
                                            "decoy_player_id": pid,
                                            "decoy_move_m": round(move_dist, 2),
                                            "scorer_space_gain_m": round(gain, 2),
                                        },
                                        "detail": (
                                            f"{_fmt_jersey(did)} tracked {_fmt_jersey(pid)}'s {move_dist:.1f}m off-ball run, "
                                            f"opening +{gain:.1f}m of separation from {_fmt_jersey(scorer_id)} by {format_timestamp(bf_time)}."
                                        ),
                                    }
                if best_drag is not None:
                    mechanisms.append(best_drag)

        # Mechanism 4: RECOVERY_OUTRUN_OR_LINE_BREAK
        broken_tl = next((t for t in timeline if t["frame"] <= goal_fnum and t["is_broken_line"] and t["broken_defender_id"] != gk_id), None)
        outrun_hit = None
        if scorer_id:
            for f in check_frames:
                sc = next((p for p in f.get(att_key, []) if p["player_id"] == scorer_id), None)
                if not sc:
                    continue
                gx_vec = resolved_goal_x - sc["x"]
                gy_vec = GOAL_CENTER_Y - sc["y"]
                gnorm = float(np.hypot(gx_vec, gy_vec))
                if gnorm < 1e-4:
                    continue
                sc_goal_spd = float(sc.get("vx", 0.0) * (gx_vec / gnorm) + sc.get("vy", 0.0) * (gy_vec / gnorm))
                outfield = [p for p in f.get(def_key, []) if p.get("player_id") != gk_id]
                max_def_spd = max(
                    [float(d.get("vx", 0.0) * (gx_vec / gnorm) + d.get("vy", 0.0) * (gy_vec / gnorm)) for d in outfield]
                    or [0.0]
                )
                if sc_goal_spd >= 4.5 and (sc_goal_spd - max_def_spd) >= 1.0:
                    ft = round(float(f.get("time_s", 0.0)), 2)
                    if outrun_hit is None or sc_goal_spd > outrun_hit["att_speed"]:
                        outrun_hit = {
                            "frame": int(f["frame"]),
                            "time_s": ft,
                            "att_speed": round(sc_goal_spd, 2),
                            "def_speed": round(max_def_spd, 2),
                        }
        if broken_tl is not None or outrun_hit is not None:
            if broken_tl is not None:
                mechanisms.append({
                    "mechanism_type": "RECOVERY_OUTRUN_OR_LINE_BREAK",
                    "label": "Defensive Line Break",
                    "frame": int(broken_tl["frame"]),
                    "time_s": float(broken_tl["time_s"]),
                    "timestamp_label": format_timestamp(broken_tl["time_s"]),
                    "involved_defenders": [broken_tl["broken_defender_id"]] if broken_tl["broken_defender_id"] else [],
                    "involved_attackers": [scorer_id] if scorer_id else [],
                    "evidence": {
                        "broken_depth_m": broken_tl["broken_depth_m"],
                        "outrun": outrun_hit,
                    },
                    "detail": (
                        f"{_fmt_jersey(broken_tl['broken_defender_id'])} dropped {broken_tl['broken_depth_m']:.1f}m deeper "
                        f"than the backline at {format_timestamp(broken_tl['time_s'])}, breaking offside alignment."
                    ),
                })
            elif outrun_hit is not None:
                mechanisms.append({
                    "mechanism_type": "RECOVERY_OUTRUN_OR_LINE_BREAK",
                    "label": "Recovery Outrun Toward Goal",
                    "frame": outrun_hit["frame"],
                    "time_s": outrun_hit["time_s"],
                    "timestamp_label": format_timestamp(outrun_hit["time_s"]),
                    "involved_defenders": [],
                    "involved_attackers": [scorer_id] if scorer_id else [],
                    "evidence": outrun_hit,
                    "detail": (
                        f"{_fmt_jersey(scorer_id)} accelerated toward goal at {outrun_hit['att_speed']:.1f} m/s "
                        f"(vs {outrun_hit['def_speed']:.1f} m/s best recovery pace) at {format_timestamp(outrun_hit['time_s'])}."
                    ),
                })

        # Build plain-English 2-3 sentence tactical_story
        setup_ts = format_timestamp(float(setup_frame_obj.get("time_s", 0.0)))
        bf_ts = format_timestamp(bf_time)
        goal_ts = format_timestamp(goal_time_s)
        scorer_lbl = _fmt_jersey(scorer_id)
        assist_lbl = _fmt_jersey(assister_id) if assister_id else None

        sentence_1 = (
            f"At {bf_ts}, {defending_team} held a {n_def}v{n_att} local matchup ({adv_label}) "
            f"inside the danger zone against {attacking_team}."
        )
        if mechanisms:
            sentence_2 = mechanisms[0]["detail"]
        elif mistakes:
            sentence_2 = mistakes[0]["tactical_explanation"]
        else:
            sentence_2 = f"{attacking_team} progressed into shooting space despite {defending_team}'s coverage."

        if assist_lbl and assist_lbl != scorer_lbl:
            sentence_3 = (
                f"This gave {assist_lbl} the lane to find {scorer_lbl} for the decisive moment at {goal_ts}."
            )
        else:
            sentence_3 = (
                f"{scorer_lbl} took advantage of that separation to reach the decisive shot moment at {goal_ts}."
            )

        tactical_story = f"{sentence_1} {sentence_2} {sentence_3}"

        # 3 chronological timeline steps
        timeline_steps = [
            {
                "step_number": 1,
                "phase": "1. Setup",
                "frame": int(setup_frame_obj["frame"]),
                "time_s": round(float(setup_frame_obj.get("time_s", 0.0)), 2),
                "timestamp_label": setup_ts,
                "headline": f"{defending_team} defending {n_def}v{n_att} near danger zone",
                "detail": (
                    f"{defending_team} had {n_def} outfield defender(s) against {n_att} {attacking_team} attacker(s) "
                    f"({adv_label}) protecting x={resolved_goal_x:.0f}m."
                ),
            },
            {
                "step_number": 2,
                "phase": "2. How They Escaped",
                "frame": bf_fnum,
                "time_s": bf_time,
                "timestamp_label": bf_ts,
                "headline": mechanisms[0]["label"] if mechanisms else (mistakes[0]["title"] if mistakes else "Space opened in build-up"),
                "detail": sentence_2,
            },
            {
                "step_number": 3,
                "phase": "3. Goal / Shot Moment",
                "frame": goal_fnum,
                "time_s": round(goal_time_s, 2),
                "timestamp_label": goal_ts,
                "headline": f"{scorer_lbl} reaches decisive shot ({gf_def}v{gf_att} in box)",
                "detail": sentence_3,
            },
        ]

        return {
            "local_matchup": local_matchup,
            "escape_mechanisms": mechanisms,
            "tactical_story": tactical_story,
            "timeline_steps": timeline_steps,
        }

    def _attach_ghost_fixes(
        self,
        mistakes: List[Dict[str, Any]],
        ordered_frames: List[Dict[str, Any]],
        timeline: List[Dict[str, Any]],
        defending_team: str,
        attacking_team: str,
        scorer_id: Optional[str],
        gk_id: Optional[str],
        max_fixes: int = 2,
    ) -> float:
        """
        Computes counterfactual 'ghost_fix' adjustments for up to `max_fixes` highest-severity
        mistakes by shifting ONLY the primary outfield culprit defender and re-evaluating
        PitchControlEngine.evaluate_location_control() at the target danger coordinate.
        """
        _, def_key, att_key = _team_keys(defending_team)
        tl_by_frame = {int(t["frame"]): t for t in timeline}
        max_reduction = 0.0
        fixes_added = 0

        for mistake in mistakes:
            if fixes_added >= max_fixes:
                break

            outfield_culprits = [
                pid for pid in mistake.get("involved_defenders", [])
                if pid and pid != gk_id
            ]
            if not outfield_culprits:
                continue

            key_frame_num = int(mistake["key_frame"])
            frame_obj = min(ordered_frames, key=lambda f: abs(int(f["frame"]) - key_frame_num))
            actual_frame_num = int(frame_obj["frame"])
            def_players = frame_obj.get(def_key, [])
            att_players = frame_obj.get(att_key, [])
            if not def_players or not att_players:
                continue

            culprit_id = next(
                (pid for pid in outfield_culprits if any(p["player_id"] == pid for p in def_players)),
                None,
            )
            if culprit_id is None:
                continue

            culprit = next(p for p in def_players if p["player_id"] == culprit_id)
            ax, ay = float(culprit["x"]), float(culprit["y"])
            mtype = mistake["mistake_type"]
            tl_entry = tl_by_frame.get(actual_frame_num)

            # Determine the danger/target zone coordinate to evaluate before vs after
            scorer = next((p for p in att_players if p["player_id"] == scorer_id), None)
            ball = frame_obj.get("ball", {})
            bx, by = ball.get("x"), ball.get("y")
            has_ball = bx is not None and by is not None

            target_x, target_y = None, None
            if mtype in ("UNPRESSURED_BALL_CARRIER",) and has_ball:
                target_x, target_y = float(bx), float(by)
            elif mtype in ("INSUFFICIENT_RECOVERY_PRESSURE", "LOST_MARKING_ASSIGNMENT", "EXPOSED_DANGEROUS_ZONE"):
                if scorer is not None:
                    target_x, target_y = float(scorer["x"]), float(scorer["y"])
                elif has_ball:
                    target_x, target_y = float(bx), float(by)
                elif tl_entry and tl_entry.get("top_vulnerability"):
                    cp = tl_entry["top_vulnerability"]["center_point"]
                    target_x, target_y = float(cp["x"]), float(cp["y"])
            elif mtype == "BROKEN_OFFSIDE_LINE":
                if scorer is not None:
                    target_x, target_y = float(scorer["x"]), float(scorer["y"])
                elif has_ball:
                    target_x, target_y = float(bx), float(by)

            if target_x is None or target_y is None:
                continue

            target_x = float(np.clip(target_x, 0.0, PITCH_DIMS.length))
            target_y = float(np.clip(target_y, 0.0, PITCH_DIMS.width))

            # Compute counterfactual ghost position
            shift_dist = 3.0  # realistic 2.5m-3.5m positioning correction
            if mtype == "BROKEN_OFFSIDE_LINE":
                line_x = (
                    float(tl_entry["defensive_line_height_m"])
                    if tl_entry and tl_entry.get("defensive_line_height_m") is not None
                    else float(np.median([p["x"] for p in def_players if p["player_id"] != gk_id]))
                )
                gx = float(np.clip(line_x, 0.0, PITCH_DIMS.length))
                gy = float(np.clip(ay, 0.0, PITCH_DIMS.width))
                recommendation = (
                    f"Hold {culprit_id} level with the outfield backline (x={gx:.1f}m) to eliminate the deep line break."
                )
            else:
                dx = target_x - ax
                dy = target_y - ay
                dist = float(np.hypot(dx, dy))
                if dist < 1e-4:
                    continue
                # Account for player velocity projection so shifting toward target never overshoots rx, ry
                vx = float(culprit.get("vx", 0.0))
                vy = float(culprit.get("vy", 0.0))
                rx_offset_x = target_x - (ax + vx * self.pc_engine.cfg.reaction_time)
                rx_offset_y = target_y - (ay + vy * self.pc_engine.cfg.reaction_time)
                rx_dist = float(np.hypot(rx_offset_x, rx_offset_y))
                if rx_dist > 1e-4:
                    step = min(shift_dist, rx_dist)
                    gx = ax + (rx_offset_x / rx_dist) * step
                    gy = ay + (rx_offset_y / rx_dist) * step
                else:
                    step = min(shift_dist, dist)
                    gx = ax + (dx / dist) * step
                    gy = ay + (dy / dist) * step
                gx = float(np.clip(gx, 0.0, PITCH_DIMS.length))
                gy = float(np.clip(gy, 0.0, PITCH_DIMS.width))

                if mtype in ("LOST_MARKING_ASSIGNMENT", "EXPOSED_DANGEROUS_ZONE"):
                    recommendation = (
                        f"Position {culprit_id} {step:.1f}m tighter toward {scorer_id or 'the target zone'} to compress attacking space."
                    )
                else:
                    dot = (dx * rx_offset_x + dy * rx_offset_y)
                    if dot < 0:
                        recommendation = (
                            f"Adjust {culprit_id}'s closing angle by {step:.1f}m (accounting for sprint momentum) to intercept {scorer_id or 'the carrier'} before shooting."
                        )
                    else:
                        recommendation = (
                            f"Start {culprit_id} {step:.1f}m closer along the closing line to reduce time and shooting/passing control."
                        )

            # Evaluate PitchControlEngine before vs after moving ONLY culprit_id
            ctrl_before = self.pc_engine.evaluate_location_control(
                target_x=target_x,
                target_y=target_y,
                attacking_players=att_players,
                defending_players=def_players,
            )
            modified_defs = [
                {**p, "x": gx, "y": gy} if p["player_id"] == culprit_id else p
                for p in def_players
            ]
            ctrl_after = self.pc_engine.evaluate_location_control(
                target_x=target_x,
                target_y=target_y,
                attacking_players=att_players,
                defending_players=modified_defs,
            )

            p_before = float(ctrl_before["attacking_prob"])
            p_after = float(ctrl_after["attacking_prob"])
            reduction_pct = max(0.0, round((p_before - p_after) * 100.0, 1))
            max_reduction = max(max_reduction, reduction_pct)

            mistake["ghost_fix"] = {
                "culprit_player_id": culprit_id,
                "frame": actual_frame_num,
                "actual_position": {"x": round(ax, 2), "y": round(ay, 2)},
                "ghost_position": {"x": round(gx, 2), "y": round(gy, 2)},
                "target_zone": {"x": round(target_x, 2), "y": round(target_y, 2)},
                "attacking_control_before": round(p_before, 3),
                "attacking_control_after": round(p_after, 3),
                "danger_reduction_pct": reduction_pct,
                "recommendation": recommendation,
            }
            fixes_added += 1

        return round(max_reduction, 1)

    def _detect_mistakes(
        self,
        timeline: List[Dict[str, Any]],
        pre_shot_end_frame: int,
        assist_event: Optional[Dict[str, Any]],
        shot_event: Optional[Dict[str, Any]],
        scorer_id: Optional[str],
        assister_id: Optional[str],
        scorer_dist_history: Dict[str, List[Tuple[int, float, float]]],
        nearest_outfield_to_scorer_series: List[Dict[str, Any]],
        defending_team: str,
        gk_id: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Derives ranked, threshold-backed defensive mistakes from timeline and matchup data."""
        mistakes: List[Dict[str, Any]] = []
        th = self.thresholds
        pre_tl = [t for t in timeline if t["frame"] <= pre_shot_end_frame]
        if not pre_tl:
            pre_tl = timeline

        assist_frame = int(assist_event["start_frame"]) if assist_event else None

        # 1. LOST_MARKING_ASSIGNMENT (primary marker drifting away OR scorer unmarked at assist/shot)
        if scorer_id and scorer_dist_history:
            best_drift = None
            for def_id, hist in scorer_dist_history.items():
                if len(hist) < 2:
                    continue
                # Find minimum distance early in build-up, then max distance before/at pass or shot
                early_cutoff = assist_frame if assist_frame else pre_shot_end_frame
                early = [h for h in hist if h[0] <= early_cutoff]
                if len(early) < 2:
                    early = hist
                min_f, min_d, _ = min(early, key=lambda h: h[1])
                later = [h for h in early if h[0] >= min_f]
                max_f, max_d, _ = max(later, key=lambda h: h[1])
                gain = max_d - min_d
                # Only count if this defender actually started as a plausible marker (<= 5.0m)
                if min_d <= 5.0 and gain >= th.marker_separation_gain_m and max_d >= 3.0:
                    if best_drift is None or gain > best_drift["gain_m"]:
                        best_drift = {
                            "defender_id": def_id,
                            "min_frame": min_f,
                            "min_dist_m": round(min_d, 2),
                            "max_frame": max_f,
                            "max_dist_m": round(max_d, 2),
                            "gain_m": round(gain, 2),
                        }

            # Check scorer nearest outfield defender at pass release (or shot frame)
            ref_frame = assist_frame if assist_frame is not None else pre_shot_end_frame
            ref_nearest = min(nearest_outfield_to_scorer_series, key=lambda x: abs(x["frame"] - ref_frame)) if nearest_outfield_to_scorer_series else None
            unmarked_at_ref = ref_nearest is not None and ref_nearest["distance_m"] >= th.unmarked_dist_m

            if best_drift is not None or unmarked_at_ref:
                involved = []
                if best_drift:
                    involved.append(best_drift["defender_id"])
                if ref_nearest and ref_nearest["defender_id"] not in involved:
                    involved.append(ref_nearest["defender_id"])

                drift_score = min(1.0, (best_drift["gain_m"] / 7.0)) if best_drift else 0.0
                unmarked_score = min(1.0, (ref_nearest["distance_m"] / 6.0)) if unmarked_at_ref else 0.0
                severity_score = round(min(1.0, max(drift_score, unmarked_score, 0.5 * drift_score + 0.5 * unmarked_score)), 2)

                key_f = ref_nearest["frame"] if unmarked_at_ref else best_drift["max_frame"]
                key_t = ref_nearest["time_s"] if unmarked_at_ref else next((t["time_s"] for t in pre_tl if t["frame"] == key_f), 0.0)

                parts = []
                if best_drift:
                    parts.append(
                        f"{best_drift['defender_id']} started {best_drift['min_dist_m']:.1f}m from {scorer_id} "
                        f"(frame {best_drift['min_frame']}) but separated to {best_drift['max_dist_m']:.1f}m "
                        f"(+{best_drift['gain_m']:.1f}m gap by frame {best_drift['max_frame']})."
                    )
                if unmarked_at_ref and ref_nearest:
                    phase_label = "decisive pass" if assist_frame is not None else "shot"
                    parts.append(
                        f"At the {phase_label} (frame {ref_nearest['frame']}), the nearest outfield defender "
                        f"({ref_nearest['defender_id']}) was {ref_nearest['distance_m']:.1f}m away from {scorer_id}."
                    )

                mistakes.append({
                    "mistake_type": "LOST_MARKING_ASSIGNMENT",
                    "title": f"Lost Marking on {scorer_id}",
                    "severity": _severity_label(severity_score),
                    "severity_score": severity_score,
                    "frame_range": {
                        "start": best_drift["min_frame"] if best_drift else ref_nearest["frame"],
                        "end": key_f,
                    },
                    "key_frame": key_f,
                    "time_s": key_t,
                    "involved_defenders": involved,
                    "involved_attackers": [scorer_id],
                    "measured_evidence": {
                        "marker_drift": best_drift,
                        "nearest_at_decisive_frame": ref_nearest,
                        "threshold_separation_gain_m": th.marker_separation_gain_m,
                        "threshold_unmarked_dist_m": th.unmarked_dist_m,
                    },
                    "tactical_explanation": " ".join(parts),
                    "coaching_correction": (
                        "Maintain body-oriented goal-side marking inside the penalty area and communicate "
                        "marker handovers explicitly when the ball shifts diagonally across the box."
                    ),
                    "evidence_note": "Observed directly from Euclidean player-to-player tracking distances (outfield defenders only).",
                })

        # 2. UNPRESSURED_BALL_CARRIER (sustained low pressure in attacking third prior to shot)
        low_press_frames = [
            t for t in pre_tl
            if t["has_ball"]
            and t["ball_dist_to_goal_m"] is not None
            and t["ball_dist_to_goal_m"] <= th.unpressured_zone_dist_m
            and t["pressure_score"] is not None
            and t["pressure_score"] < th.low_pressure_threshold
        ]
        if len(low_press_frames) >= 2:
            min_press_t = min(low_press_frames, key=lambda t: t["pressure_score"])
            avg_press = float(np.mean([t["pressure_score"] for t in low_press_frames]))
            min_ball_goal = min(t["ball_dist_to_goal_m"] for t in low_press_frames)
            severity_score = round(
                min(1.0, (1.0 - avg_press / max(th.low_pressure_threshold, 1e-6)) * 0.55
                    + min(1.0, len(low_press_frames) / 6.0) * 0.30
                    + (0.15 if min_ball_goal <= 18.0 else 0.0)),
                2
            )
            severity_score = max(0.35, severity_score)
            presser_ids = sorted({t["primary_presser_id"] for t in low_press_frames if t["primary_presser_id"] and t["primary_presser_id"] != gk_id})
            carrier_ids = sorted({t["ball_carrier_id"] for t in low_press_frames if t["ball_carrier_id"]})
            if assister_id and assister_id not in carrier_ids:
                carrier_ids.append(assister_id)

            mistakes.append({
                "mistake_type": "UNPRESSURED_BALL_CARRIER",
                "title": "Unpressured Ball Carrier in Final Third",
                "severity": _severity_label(severity_score),
                "severity_score": severity_score,
                "frame_range": {"start": low_press_frames[0]["frame"], "end": low_press_frames[-1]["frame"]},
                "key_frame": min_press_t["frame"],
                "time_s": min_press_t["time_s"],
                "involved_defenders": presser_ids,
                "involved_attackers": carrier_ids,
                "measured_evidence": {
                    "low_pressure_samples": len(low_press_frames),
                    "avg_pressure_score": round(avg_press, 3),
                    "min_pressure_score": min_press_t["pressure_score"],
                    "min_ball_dist_to_goal_m": round(min_ball_goal, 2),
                    "threshold_pressure_score": th.low_pressure_threshold,
                    "threshold_zone_dist_m": th.unpressured_zone_dist_m,
                },
                "tactical_explanation": (
                    f"Across {len(low_press_frames)} sampled frames within {th.unpressured_zone_dist_m:.0f}m of goal "
                    f"(closest {min_ball_goal:.1f}m), {defending_team} exerted an average pressure score of only "
                    f"{avg_press:.2f} (lowest {min_press_t['pressure_score']:.2f} at frame {min_press_t['frame']}), "
                    f"giving the ball carrier time to pick the decisive action."
                ),
                "coaching_correction": (
                    "Close down the ball carrier earlier once play enters the penalty-box approach zone "
                    "to reduce passing time and force play away from central cutback lanes."
                ),
                "evidence_note": "Model-derived dynamic pressure score from PressingIntelligenceAnalyzer (distance decay + closing velocity).",
            })

        # 3. BROKEN_OFFSIDE_LINE (strictly outfield defenders — GK excluded!)
        broken_frames = [
            t for t in pre_tl
            if t["is_broken_line"] and t["broken_defender_id"] and t["broken_defender_id"] != gk_id
        ]
        if broken_frames:
            worst_broken = max(broken_frames, key=lambda t: t["broken_depth_m"])
            severity_score = round(min(1.0, 0.40 + (worst_broken["broken_depth_m"] - th.broken_line_threshold_m) / 5.0 + min(0.25, 0.05 * len(broken_frames))), 2)
            offenders = sorted({t["broken_defender_id"] for t in broken_frames})
            mistakes.append({
                "mistake_type": "BROKEN_OFFSIDE_LINE",
                "title": "Broken Outfield Defensive Line",
                "severity": _severity_label(severity_score),
                "severity_score": severity_score,
                "frame_range": {"start": broken_frames[0]["frame"], "end": broken_frames[-1]["frame"]},
                "key_frame": worst_broken["frame"],
                "time_s": worst_broken["time_s"],
                "involved_defenders": offenders,
                "involved_attackers": [scorer_id] if scorer_id else [],
                "measured_evidence": {
                    "broken_line_samples": len(broken_frames),
                    "max_depth_behind_median_m": worst_broken["broken_depth_m"],
                    "backline_median_x_m": worst_broken["defensive_line_height_m"],
                    "threshold_broken_depth_m": th.broken_line_threshold_m,
                    "goalkeeper_excluded": gk_id,
                },
                "tactical_explanation": (
                    f"Outfield defender {worst_broken['broken_defender_id']} dropped {worst_broken['broken_depth_m']:.1f}m "
                    f"behind the backline median ({worst_broken['defensive_line_height_m']:.1f}m) at frame {worst_broken['frame']}, "
                    f"breaking defensive line alignment (GK {gk_id or 'N/A'} excluded)."
                ),
                "coaching_correction": (
                    "Synchronize backline stepping/dropping cues around the ball-side centre-back so no single "
                    "outfield defender sits deeper than the rest of the line."
                ),
                "evidence_note": "Observed longitudinal X-coordinates of outfield defenders only; persistent GK excluded.",
            })

        # 4. STRETCHED_INTERLINE_GAP
        gap_frames = [t for t in pre_tl if t["midfield_defense_gap_m"] >= th.interline_gap_threshold_m]
        if gap_frames:
            worst_gap = max(gap_frames, key=lambda t: t["midfield_defense_gap_m"])
            severity_score = round(min(1.0, 0.35 + (worst_gap["midfield_defense_gap_m"] - th.interline_gap_threshold_m) / 10.0), 2)
            mistakes.append({
                "mistake_type": "STRETCHED_INTERLINE_GAP",
                "title": "Stretched Defense-to-Midfield Gap",
                "severity": _severity_label(severity_score),
                "severity_score": severity_score,
                "frame_range": {"start": gap_frames[0]["frame"], "end": gap_frames[-1]["frame"]},
                "key_frame": worst_gap["frame"],
                "time_s": worst_gap["time_s"],
                "involved_defenders": [],
                "involved_attackers": [],
                "measured_evidence": {
                    "stretched_samples": len(gap_frames),
                    "max_interline_gap_m": worst_gap["midfield_defense_gap_m"],
                    "threshold_interline_gap_m": th.interline_gap_threshold_m,
                },
                "tactical_explanation": (
                    f"Distance between defensive and midfield lines expanded to {worst_gap['midfield_defense_gap_m']:.1f}m "
                    f"at frame {worst_gap['frame']} (threshold {th.interline_gap_threshold_m:.1f}m), opening central receiving space."
                ),
                "coaching_correction": (
                    "Compact vertical spacing between back four and midfield screen during opponent progression."
                ),
                "evidence_note": "Measured by DefensiveVulnerabilityDetector inter-line height calculation.",
            })

        # 5. EXPOSED_DANGEROUS_ZONE (attacking pitch control at scorer/ball OR high Zone14/half-space danger)
        control_frames = [
            t for t in pre_tl
            if (t["attacking_control_at_scorer"] is not None and t["attacking_control_at_scorer"] >= th.high_attacking_control_threshold)
            or (t["top_vulnerability"] is not None and t["top_vulnerability"]["danger_score"] >= th.high_danger_zone_threshold)
        ]
        if control_frames:
            def _ctrl_metric(t: Dict[str, Any]) -> float:
                sc_p = t["attacking_control_at_scorer"] or 0.0
                dv_s = t["top_vulnerability"]["danger_score"] if t["top_vulnerability"] else 0.0
                return max(sc_p, dv_s)

            worst_ctrl = max(control_frames, key=_ctrl_metric)
            peak_scorer_pc = worst_ctrl["attacking_control_at_scorer"]
            top_v = worst_ctrl["top_vulnerability"]
            peak_val = _ctrl_metric(worst_ctrl)
            severity_score = round(min(1.0, peak_val), 2)

            if peak_scorer_pc is not None and peak_scorer_pc >= th.high_attacking_control_threshold:
                explanation = (
                    f"At frame {worst_ctrl['frame']}, the attacking team held {peak_scorer_pc * 100:.1f}% "
                    f"Spearman pitch control at {scorer_id}'s receiving/shooting location."
                )
            else:
                explanation = top_v["explanation"]

            mistakes.append({
                "mistake_type": "EXPOSED_DANGEROUS_ZONE",
                "title": "Exposed High-Value Shooting / Receiving Zone",
                "severity": _severity_label(severity_score),
                "severity_score": severity_score,
                "frame_range": {"start": control_frames[0]["frame"], "end": control_frames[-1]["frame"]},
                "key_frame": worst_ctrl["frame"],
                "time_s": worst_ctrl["time_s"],
                "involved_defenders": [worst_ctrl["scorer_nearest_defender_id"]] if worst_ctrl["scorer_nearest_defender_id"] else [],
                "involved_attackers": [scorer_id] if scorer_id else [],
                "measured_evidence": {
                    "exposed_samples": len(control_frames),
                    "peak_attacking_control_at_scorer": peak_scorer_pc,
                    "peak_zone_vulnerability": top_v,
                    "threshold_control_prob": th.high_attacking_control_threshold,
                    "threshold_danger_score": th.high_danger_zone_threshold,
                },
                "tactical_explanation": explanation,
                "coaching_correction": (
                    "Prioritize central box occupation and protect the penalty-spot / far-post corridor "
                    "before stepping wide to double the ball carrier."
                ),
                "evidence_note": "Model-derived Spearman TTI pitch control and DefensiveVulnerabilityDetector danger score.",
            })

        # 6. INSUFFICIENT_RECOVERY_PRESSURE (defender sprinted late toward scorer and still arrived > final_dist_m away)
        if scorer_id and scorer_dist_history:
            goal_ref = int(shot_event["start_frame"]) if shot_event else pre_shot_end_frame
            late_rec = None
            for def_id, hist in scorer_dist_history.items():
                at_end = min(hist, key=lambda h: abs(h[0] - goal_ref))
                peak_spd = max(h[2] for h in hist)
                max_early_d = max(h[1] for h in hist if h[0] <= at_end[0])
                if (
                    max_early_d >= th.late_recovery_start_dist_m
                    and at_end[1] > th.late_recovery_final_dist_m
                    and peak_spd >= th.late_recovery_min_speed_mps
                    and at_end[1] <= 4.0
                ):
                    if late_rec is None or at_end[1] < late_rec["final_dist_m"]:
                        late_rec = {
                            "defender_id": def_id,
                            "start_dist_m": round(max_early_d, 2),
                            "final_dist_m": round(at_end[1], 2),
                            "closed_dist_m": round(max_early_d - at_end[1], 2),
                            "peak_speed_mps": round(peak_spd, 2),
                            "shot_frame": at_end[0],
                        }
            if late_rec is not None:
                severity_score = round(min(1.0, 0.35 + min(0.45, late_rec["final_dist_m"] / 5.0) + min(0.20, (late_rec["start_dist_m"] - 4.0) / 15.0)), 2)
                mistakes.append({
                    "mistake_type": "INSUFFICIENT_RECOVERY_PRESSURE",
                    "title": f"Late Recovery Close-Down ({late_rec['defender_id']})",
                    "severity": _severity_label(severity_score),
                    "severity_score": severity_score,
                    "frame_range": {"start": pre_tl[0]["frame"], "end": late_rec["shot_frame"]},
                    "key_frame": late_rec["shot_frame"],
                    "time_s": next((t["time_s"] for t in pre_tl if t["frame"] == late_rec["shot_frame"]), 0.0),
                    "involved_defenders": [late_rec["defender_id"]],
                    "involved_attackers": [scorer_id],
                    "measured_evidence": late_rec,
                    "tactical_explanation": (
                        f"{late_rec['defender_id']} sprinted at up to {late_rec['peak_speed_mps']:.1f} m/s closing "
                        f"from {late_rec['start_dist_m']:.1f}m down to {late_rec['final_dist_m']:.1f}m on {scorer_id} "
                        f"by frame {late_rec['shot_frame']}, still arriving too late to block the shot."
                    ),
                    "coaching_correction": (
                        "Improve starting recovery position inside the box so defenders do not have to cover "
                        "large recovery distances reactively after the final pass."
                    ),
                    "evidence_note": "Observed defender speed and closing distance; high effort does not indicate poor work-rate, but rather a late starting position.",
                })

        # 7. DEFENSIVE_SHAPE_COLLAPSE (large stretch index or rapid convex hull expansion)
        if len(pre_tl) >= 2:
            max_stretch = max(pre_tl, key=lambda t: t["stretch_index_m"])
            base_stretch = pre_tl[0]["stretch_index_m"]
            growth_pct = ((max_stretch["stretch_index_m"] - base_stretch) / base_stretch * 100.0) if base_stretch > 0 else 0.0
            if max_stretch["stretch_index_m"] >= th.high_stretch_index_m or growth_pct >= th.stretch_growth_pct_threshold:
                severity_score = round(min(1.0, 0.40 + max(0.0, growth_pct - 10.0) / 50.0 + max(0.0, max_stretch["stretch_index_m"] - 15.0) / 10.0), 2)
                mistakes.append({
                    "mistake_type": "DEFENSIVE_SHAPE_COLLAPSE",
                    "title": "Loss of Defensive Shape Compactness",
                    "severity": _severity_label(severity_score),
                    "severity_score": severity_score,
                    "frame_range": {"start": pre_tl[0]["frame"], "end": max_stretch["frame"]},
                    "key_frame": max_stretch["frame"],
                    "time_s": max_stretch["time_s"],
                    "involved_defenders": [],
                    "involved_attackers": [],
                    "measured_evidence": {
                        "initial_stretch_index_m": base_stretch,
                        "peak_stretch_index_m": max_stretch["stretch_index_m"],
                        "stretch_growth_pct": round(growth_pct, 1),
                        "peak_convex_hull_area_m2": max_stretch["convex_hull_area_m2"],
                    },
                    "tactical_explanation": (
                        f"Defensive stretch index peaked at {max_stretch['stretch_index_m']:.1f}m "
                        f"({growth_pct:+.1f}% vs sequence start {base_stretch:.1f}m) at frame {max_stretch['frame']}."
                    ),
                    "coaching_correction": (
                        "Maintain tighter collective compactness during transition rather than scattering into isolated duels."
                    ),
                    "evidence_note": "Computed via DefensiveVulnerabilityDetector stretch index and Shapely convex hull.",
                })

        return mistakes

    def _build_simple_summary(
        self,
        ordered_frames: List[Dict[str, Any]],
        goal_frame_obj: Dict[str, Any],
        defending_team: str,
        attacking_team: str,
        scorer_id: Optional[str],
        assister_id: Optional[str],
        mistakes: List[Dict[str, Any]],
        escape_breakdown: Dict[str, Any],
        moment_chances: Optional[Dict[str, Any]],
        scorer_approach: Optional[Dict[str, Any]],
        goal_finish: Optional[Dict[str, Any]],
        player_role_labels: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Plain-English 'Match of the Day' breakdown for casual football fans:
        zero jargon, zero raw IDs like 'Home_10' or 'f1235'.
        """
        lm = escape_breakdown["local_matchup"]
        mechs = escape_breakdown.get("escape_mechanisms") or []
        top_mistake = mistakes[0] if mistakes else None
        ghost_fix = next((m.get("ghost_fix") for m in mistakes if m.get("ghost_fix")), None)
        ghost_mistake = next((m for m in mistakes if m.get("ghost_fix")), top_mistake)

        scorer_name = _human_attacker_name(scorer_id, attacking_team)
        assist_name = _human_attacker_name(assister_id, attacking_team) if assister_id else None
        culprit_id = (
            (ghost_fix.get("culprit_player_id") if ghost_fix else None)
            or (top_mistake["involved_defenders"][0] if (top_mistake and top_mistake.get("involved_defenders")) else None)
        )
        culprit_name = _human_defender_name(culprit_id, defending_team)

        start_pct = float(moment_chances["chance_before_mistake_pct"]) if moment_chances else 10.0
        end_pct = float(moment_chances["chance_at_goal_pct"]) if moment_chances else (
            float(goal_finish["final_goal_chance_pct"]) if goal_finish else 35.0
        )
        threat_verdict = (
            f"{_chance_label(start_pct)} ({start_pct:.0f}%) → {_chance_label(end_pct)} ({end_pct:.0f}%)"
        )

        # Punchy 1-sentence headline answering "Why did the goal happen?"
        if not mistakes:
            headline = "Well-defended move — beaten by a high-quality finish"
        elif mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT":
            headline = f"Two {defending_team} defenders chased the ball, leaving the scorer open to shoot."
        elif top_mistake and top_mistake["mistake_type"] == "LOST_MARKING_ASSIGNMENT":
            headline = f"{culprit_name} lost track of {scorer_name}, giving them space to score."
        elif top_mistake and top_mistake["mistake_type"] == "UNPRESSURED_BALL_CARRIER":
            headline = f"{defending_team} gave the player on the ball too much time to pick out the goal."
        elif top_mistake and top_mistake["mistake_type"] == "BROKEN_OFFSIDE_LINE":
            headline = f"One {defending_team} defender dropped too deep, keeping the scorer onside."
        elif top_mistake and top_mistake["mistake_type"] == "INSUFFICIENT_RECOVERY_PRESSURE":
            headline = f"{defending_team} were caught out of position and arrived a split second too late to block the shot."
        elif top_mistake and top_mistake["mistake_type"] == "STRETCHED_INTERLINE_GAP":
            headline = f"A big gap opened between {defending_team}'s midfield and defence, letting {attacking_team} straight through."
        else:
            headline = f"{attacking_team} found open space inside the danger area before {defending_team} could close it down."

        setup_frame = ordered_frames[0]
        setup_time_s = float(setup_frame.get("time_s", 0.0))
        mistake_frame_num = int(top_mistake["key_frame"]) if top_mistake else int(lm["frame"])
        mistake_time_s = float(top_mistake["time_s"]) if top_mistake else float(lm["time_s"])
        goal_frame_num = int(goal_frame_obj["frame"])
        goal_time_s = float(goal_frame_obj.get("time_s", 0.0))
        escape_frame_num = int(lm["frame"])
        escape_time_s = float(lm["time_s"])

        start_zone = scorer_approach["start_zone"] if scorer_approach else "attacking half"
        finish_zone = scorer_approach["finish_zone"] if scorer_approach else "penalty box"
        clean_finish = finish_zone.replace("inside the ", "")
        if start_zone == finish_zone:
            zone_phrase = f"around the {clean_finish}"
        elif finish_zone.startswith("inside "):
            zone_phrase = f"from the {start_zone} {finish_zone}"
        else:
            zone_phrase = f"from the {start_zone} into the {finish_zone}"

        # Chapter 1: Before the Mistake
        ch1_body = (
            f"The move began with {defending_team} having {lm['defenders_in_zone']} defender"
            f"{'s' if lm['defenders_in_zone'] != 1 else ''} back against {lm['attackers_in_zone']} "
            f"{attacking_team} attacker{'s' if lm['attackers_in_zone'] != 1 else ''} near the danger area. "
            f"At this stage the chance of a goal was still only around {start_pct:.0f}%."
        )

        # Chapter 2: The Key Mistake
        if not mistakes:
            ch2_body = (
                f"{defending_team} maintained disciplined spacing and marking throughout the build-up. "
                f"No individual defender crossed the structural, marking, or pressing error threshold."
            )
        elif mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT":
            ch2_body = (
                f"Too many {defending_team} players got drawn toward the ball at the same time. "
                f"That left space wide open away from the ball for {scorer_name} to exploit."
            )
        elif top_mistake and top_mistake["mistake_type"] == "LOST_MARKING_ASSIGNMENT":
            drift = top_mistake.get("measured_evidence", {}).get("marker_drift")
            if drift:
                ch2_body = (
                    f"{culprit_name} drifted away from {scorer_name}, turning a {drift['min_dist_m']:.0f}m gap "
                    f"into almost {drift['max_dist_m']:.0f}m of free room. That gave {attacking_team} an easy target."
                )
            else:
                ch2_body = (
                    f"{culprit_name} lost sight of {scorer_name} at the key moment, leaving them free to receive the pass."
                )
        elif top_mistake and top_mistake["mistake_type"] == "UNPRESSURED_BALL_CARRIER":
            ch2_body = (
                f"Nobody closed down the player on the ball quickly enough. With no tight pressure on them, "
                f"{assist_name or attacking_team} had all the time needed to pick out the scoring pass."
            )
        elif top_mistake and top_mistake["mistake_type"] == "BROKEN_OFFSIDE_LINE":
            ch2_body = (
                f"{culprit_name} sat deeper than the rest of the back line, breaking the defensive shape "
                f"and keeping {scorer_name} onside for the pass."
            )
        elif top_mistake and top_mistake["mistake_type"] == "INSUFFICIENT_RECOVERY_PRESSURE":
            ch2_body = (
                f"{culprit_name} worked hard sprinting back to cover {scorer_name}, "
                f"but started too far away and could not get close enough in time to block the shot."
            )
        else:
            ch2_body = (
                f"{defending_team}'s defenders were slightly out of position as the ball moved forward, "
                f"opening up a clear pocket of space in front of goal."
            )

        # Chapter 3: How the Scorer Got Free
        dist_txt = f"from about {goal_finish['shot_distance_m']:.0f} metres out" if goal_finish else "from close range"
        jump_pts = max(0.0, end_pct - start_pct)
        ch3_body = (
            f"{scorer_name} timed their movement {zone_phrase} and got away cleanly to shoot {dist_txt}. "
            + (
                f"The goal chance jumped by {jump_pts:.0f}% to {end_pct:.0f}% by the time the shot came in."
                if jump_pts >= 3.0
                else f"That left a {end_pct:.0f}% scoring chance when the shot was struck."
            )
        )

        # Chapter 4: How Home Could Have Stopped It
        if ghost_fix and ghost_fix.get("danger_reduction_pct", 0.0) > 0:
            shift_dist = float(np.hypot(
                ghost_fix["ghost_position"]["x"] - ghost_fix["actual_position"]["x"],
                ghost_fix["ghost_position"]["y"] - ghost_fix["actual_position"]["y"],
            ))
            ch4_body = (
                f"If {culprit_name} had started about {max(1.0, shift_dist):.0f} metres closer to the danger spot "
                f"instead of reacting late, the shooting lane would have closed and cut the danger by "
                f"{ghost_fix['danger_reduction_pct']:.0f}%."
            )
        elif not mistakes:
            ch4_body = (
                f"Because {defending_team}'s shape stayed compact, limiting shots like this relies on "
                f"continuing to step out early on long-range efforts and contesting the strike line."
            )
        else:
            ch4_body = (
                f"Holding a tighter shape and keeping {culprit_name} goal-side of {scorer_name} a second earlier "
                f"would have forced {attacking_team} away from goal or blocked the passing lane."
            )

        story_chapters = [
            {
                "step": 1,
                "time_label": format_mm_ss(setup_time_s),
                "time_s": round(setup_time_s, 2),
                "frame": int(setup_frame["frame"]),
                "title": "1. Before the Mistake",
                "body": ch1_body,
                "highlight_mistake_type": None,
                "highlight_player_id": None,
            },
            {
                "step": 2,
                "time_label": format_mm_ss(
                    mechs[0]["time_s"]
                    if (mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT")
                    else mistake_time_s
                ),
                "time_s": round(
                    float(mechs[0]["time_s"])
                    if (mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT")
                    else mistake_time_s,
                    2,
                ),
                "frame": (
                    int(mechs[0]["frame"])
                    if (mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT")
                    else mistake_frame_num
                ),
                "title": "2. The Key Mistake",
                "body": ch2_body,
                "highlight_mistake_type": top_mistake["mistake_type"] if top_mistake else None,
                "highlight_player_id": culprit_id,
            },
            {
                "step": 3,
                "time_label": format_mm_ss(goal_time_s),
                "time_s": round(goal_time_s, 2),
                "frame": goal_frame_num,
                "title": "3. How the Scorer Got Free",
                "body": ch3_body,
                "highlight_mistake_type": None,
                "highlight_player_id": scorer_id,
            },
            {
                "step": 4,
                "time_label": format_mm_ss(ghost_fix["frame"] / 25.0 if False else (ghost_mistake["time_s"] if ghost_mistake else goal_time_s)),
                "time_s": round(float(ghost_mistake["time_s"]) if ghost_mistake else goal_time_s, 2),
                "frame": int(ghost_fix["frame"]) if ghost_fix else goal_frame_num,
                "title": f"4. How {defending_team} Could Have Stopped It",
                "body": ch4_body,
                "highlight_mistake_type": ghost_mistake["mistake_type"] if ghost_mistake else None,
                "highlight_player_id": culprit_id,
            },
        ]

        key_takeaways = [
            {
                "label": "Defensive Assessment" if not mistakes else "Biggest Error",
                "text": (
                    f"{culprit_name} — {top_mistake['title'].split('(')[0].strip().lower()}."
                    if top_mistake
                    else f"No major defensive error crossed the alert threshold for {defending_team}."
                ),
            },
            {
                "label": "Turning Point",
                "text": f"Danger rose from {_chance_label(start_pct).lower()} ({start_pct:.0f}%) to {_chance_label(end_pct).lower()} ({end_pct:.0f}%) at {format_mm_ss(goal_time_s)}.",
            },
            {
                "label": "Next Step" if not mistakes else "Simple Fix",
                "text": (
                    f"Keep {culprit_name} closer to the middle earlier to cut danger by {ghost_fix['danger_reduction_pct']:.0f}%."
                    if (ghost_fix and ghost_fix.get("danger_reduction_pct", 0.0) > 0)
                    else (
                        f"Maintain compact discipline and step out early to block low-xG efforts."
                        if not mistakes
                        else f"Keep defenders closer together and stay goal-side of {scorer_name}."
                    )
                ),
            },
        ]

        # Phase 15: Everyday Plain-English "1 Main Mistake" Breakdown (zero jargon/codes)
        _role_code_map = {
            "GK": "Goalkeeper",
            "RB": "Right-Back",
            "LB": "Left-Back",
            "CB": "Centre-Back",
            "LCB": "Left Centre-Back",
            "RCB": "Right Centre-Back",
            "DM": "Defensive Midfielder",
            "CDM": "Defensive Midfielder",
            "CM": "Central Midfielder",
            "AM": "Attacking Midfielder",
            "CAM": "Attacking Midfielder",
            "LM": "Left Midfielder",
            "RM": "Right Midfielder",
            "LW": "Left Winger",
            "RW": "Right Winger",
            "ST": "Striker",
            "CF": "Centre-Forward",
        }

        def _plain_role(pid: Optional[str], fallback: str) -> str:
            if pid and player_role_labels and pid in player_role_labels:
                info = player_role_labels[pid]
                code = str(info.get("short_code", "")).upper().rstrip("0123456789")
                role_txt = _role_code_map.get(code) or str(info.get("role", "")).replace("Center-", "Centre-")
                if role_txt:
                    return f"Your {role_txt}" if fallback == "defender" else f"the opponent's {role_txt}"
            return "Your defender" if fallback == "defender" else "the opponent's striker"

        def _steps_phrase(dist_m: float) -> str:
            steps = max(1, int(round(max(0.75, dist_m) / 0.75)))
            return f"about {steps} step{'s' if steps != 1 else ''}"

        who_plain = _plain_role(culprit_id, "defender") if culprit_id else "Your back line"
        opp_scorer_plain = _plain_role(scorer_id, "attacker")
        first_live_time_s = float(ordered_frames[0].get("time_s", 0.0))
        raw_key_ts = float(top_mistake["time_s"]) if top_mistake else goal_time_s
        key_ts_plain = round(max(first_live_time_s, raw_key_ts), 2)
        shift_m = 3.0
        if ghost_fix and ghost_fix.get("ghost_position") and ghost_fix.get("actual_position"):
            shift_m = float(np.hypot(
                ghost_fix["ghost_position"]["x"] - ghost_fix["actual_position"]["x"],
                ghost_fix["ghost_position"]["y"] - ghost_fix["actual_position"]["y"],
            ))
        steps_txt = _steps_phrase(shift_m)

        if not mistakes:
            pl_title = "Good defending — the opponent scored from a difficult shot"
            pl_one_line = "Good defending — the opponent scored from a difficult shot."
            pl_what = "Your defenders stayed organised and kept the opponent tightly marked."
            pl_why = f"Even with good positioning, {opp_scorer_plain} took a tough chance cleanly and scored."
            pl_fix = "Keep holding this compact shape and step out quickly to contest long shots."
            who_plain = "Your back line"
        elif mechs and mechs[0]["mechanism_type"] == "BALL_MAGNET_DOUBLE_COMMIT":
            pl_title = "Two defenders chased the same player"
            pl_one_line = f"Two defenders chased the ball, leaving {opp_scorer_plain} open to score."
            pl_what = f"{who_plain} and a teammate both ran toward the player on the ball at the same time."
            pl_why = f"That left nobody watching {opp_scorer_plain}, who got a clear shot in front of goal."
            pl_fix = f"{who_plain} should stay back {steps_txt} toward the middle and guard the danger spot."
        elif top_mistake and top_mistake["mistake_type"] == "LOST_MARKING_ASSIGNMENT":
            pl_title = "Defender left the scorer unmarked"
            pl_one_line = f"{who_plain} left {opp_scorer_plain} unmarked, giving them an easy chance to score."
            pl_what = f"{who_plain} drifted away from {opp_scorer_plain} right before the pass arrived."
            pl_why = f"Being free inside the danger area gave {opp_scorer_plain} time to pick a spot and score."
            pl_fix = f"{who_plain} should stay {steps_txt} closer to {opp_scorer_plain} on the goal side."
        elif top_mistake and top_mistake["mistake_type"] == "UNPRESSURED_BALL_CARRIER":
            pl_title = "Too much time on the ball"
            pl_one_line = f"{who_plain} gave the passer too much time to set up the goal."
            pl_what = f"Nobody closed down the opponent on the ball quickly enough near your box."
            pl_why = f"With no defender in their face, the passer picked out {opp_scorer_plain} cleanly."
            pl_fix = f"{who_plain} should step {steps_txt} closer earlier to rush the opponent's pass."
        elif top_mistake and top_mistake["mistake_type"] == "BROKEN_OFFSIDE_LINE":
            pl_title = "One defender stayed too deep"
            pl_one_line = f"{who_plain} dropped too deep, keeping {opp_scorer_plain} onside to score."
            pl_what = f"{who_plain} sat behind the rest of your defensive line instead of stepping up together."
            pl_why = f"That extra room kept {opp_scorer_plain} onside and opened a straight path to goal."
            pl_fix = f"{who_plain} should push up {steps_txt} to stay level with the nearest centre-back."
        elif top_mistake and top_mistake["mistake_type"] == "INSUFFICIENT_RECOVERY_PRESSURE":
            pl_title = "Defender was too slow getting back"
            pl_one_line = f"{who_plain} arrived too late to stop {opp_scorer_plain} from shooting."
            pl_what = f"{who_plain} was caught up the pitch and had to sprint back from far away."
            pl_why = f"{opp_scorer_plain} got the shot off cleanly before anyone could close the door."
            pl_fix = f"{who_plain} should start {steps_txt} deeper so they can block the shot in time."
        elif top_mistake and top_mistake["mistake_type"] == "STRETCHED_INTERLINE_GAP":
            pl_title = "Big gap opened in front of goal"
            pl_one_line = f"A big gap opened between midfield and defence, letting {opp_scorer_plain} score."
            pl_what = "Your midfield pushed forward while the back line stayed deep, leaving open grass between them."
            pl_why = f"The opponent walked straight into that gap and turned a safe moment into a big scoring chance."
            pl_fix = f"Keep your midfield and defence about {steps_txt} closer together to shut the middle."
        else:
            pl_title = "Big gap opened in front of goal"
            pl_one_line = f"Space opened in front of your goal, letting {opp_scorer_plain} get a clean shot."
            pl_what = f"{who_plain} left too much room in the most dangerous area near your goal."
            pl_why = f"That open space turned a safe moment into a big scoring chance for {opp_scorer_plain}."
            pl_fix = f"{who_plain} should tuck in {steps_txt} closer to protect the middle of the box."

        plain_language_breakdown = {
            "one_line_story": pl_one_line,
            "primary_mistake": {
                "who_plain": who_plain,
                "mistake_title_plain": pl_title,
                "what_went_wrong": pl_what,
                "why_opponent_scored": pl_why,
                "simple_fix": pl_fix,
                "key_timestamp_s": key_ts_plain,
            },
            "other_factors_count": max(0, len(mistakes) - 1),
        }

        return {
            "headline": headline,
            "threat_verdict": threat_verdict,
            "story_chapters": story_chapters,
            "key_takeaways": key_takeaways,
            "plain_language_breakdown": plain_language_breakdown,
        }

    def _build_accountability(
        self,
        scorer_dist_history: Dict[str, List[Tuple[int, float, float]]],
        mistakes: List[Dict[str, Any]],
        assist_frame: Optional[int],
        shot_frame: int,
        gk_id: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Builds factual per-defender metrics linked to detected mistakes."""
        mistake_map: Dict[str, List[str]] = {}
        for m in mistakes:
            for d_id in m.get("involved_defenders", []):
                mistake_map.setdefault(d_id, []).append(m["mistake_type"])

        rows = []
        for def_id, hist in scorer_dist_history.items():
            if def_id == gk_id:
                continue
            dists = [h[1] for h in hist]
            speeds = [h[2] for h in hist]
            dist_at_assist = None
            if assist_frame is not None:
                dist_at_assist = round(min(hist, key=lambda h: abs(h[0] - assist_frame))[1], 2)
            dist_at_shot = round(min(hist, key=lambda h: abs(h[0] - shot_frame))[1], 2)

            rows.append({
                "defender_id": def_id,
                "min_dist_to_scorer_m": round(min(dists), 2),
                "max_dist_to_scorer_m": round(max(dists), 2),
                "dist_to_scorer_at_pass_m": dist_at_assist,
                "dist_to_scorer_at_shot_m": dist_at_shot,
                "peak_speed_mps": round(max(speeds), 2),
                "linked_mistakes": sorted(set(mistake_map.get(def_id, []))),
            })

        # Sort by linked mistake count descending, then closeness to scorer at shot
        rows.sort(key=lambda r: (-len(r["linked_mistakes"]), r["min_dist_to_scorer_m"]))
        return rows

    def _build_summary(
        self,
        defending_team: str,
        attacking_team: str,
        goal_frame: int,
        goal_time_s: float,
        scorer_id: Optional[str],
        assister_id: Optional[str],
        mistakes: List[Dict[str, Any]],
        resolved_goal_x: float,
        goal_x_inferred: bool,
    ) -> str:
        dir_note = f"{defending_team} defending x={resolved_goal_x:.0f}m" + (" (inferred)" if goal_x_inferred else "")
        scorer_txt = scorer_id or f"{attacking_team} shot-taker"
        assist_txt = f" (assisted by {assister_id})" if assister_id else ""
        if not mistakes:
            return (
                f"Goal sequence at frame {goal_frame} ({goal_time_s:.1f}s, {dir_note}) — {scorer_txt}{assist_txt}: "
                f"No defensive threshold violations were detected in the available tracking data."
            )
        top = mistakes[0]
        return (
            f"Goal conceded by {defending_team} at frame {goal_frame} ({goal_time_s:.1f}s, {dir_note}) to "
            f"{scorer_txt}{assist_txt}. Primary detected factor ({top['severity']}): {top['title']} — "
            f"{top['tactical_explanation']} ({len(mistakes)} total contributing factors flagged.)"
        )
