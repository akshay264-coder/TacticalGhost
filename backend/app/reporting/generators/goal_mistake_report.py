"""
Goal Mistake Dossier Report Generator (Phase 6 - Type H).
Produces a standalone, publication-grade HTML/PDF/JSON tactical dossier for any
analyzed conceded-goal sequence (Metrica curated goals and uploaded `vid_*` clips).
"""

import html
import math
from typing import Dict, List, Optional, Any

from app.reporting.report_schema import (
    StandardTacticalReport,
    ReportSection,
    ReportClaim,
    ReportVisualization,
    ReportRecommendation,
    ReportType,
    EvidenceCategory,
)
from app.reporting.report_metadata import build_report_metadata
from app.reporting.report_context import ReportingContext


def _finite(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _format_jersey(player_id: str) -> str:
    if not player_id:
        return "Unknown"
    parts = str(player_id).split("_")
    return f"{parts[0]} #{parts[-1]}" if len(parts) >= 2 else str(player_id)


def _format_label(code: str) -> str:
    if not code:
        return "Unavailable"
    return " ".join(w.capitalize() for w in str(code).lower().split("_"))


def _render_goal_mistake_pitch_svg(
    analysis: Dict[str, Any],
    defending_team: str,
    title: str = "Scorer Approach & Counterfactual Ghost Fix",
    use_roles: bool = False,
) -> str:
    """Renders a self-contained 105m x 68m SVG pitch diagram for the goal dossier."""
    w, h = 700, 450
    pad_x, pad_y = 28, 28
    pw = w - 2 * pad_x
    ph = h - 2 * pad_y

    def sx(x: float) -> float:
        return pad_x + (max(0.0, min(105.0, float(x))) / 105.0) * pw

    def sy(y: float) -> float:
        return pad_y + ((68.0 - max(0.0, min(68.0, float(y)))) / 68.0) * ph

    def_goal_x = _finite(analysis.get("defending_goal_x"), 0.0)
    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'style="background:#0f172a;border-radius:8px;max-width:100%;height:auto;">',
        f'<defs><marker id="gmGhostArrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="#F28C28"/></marker>'
        f'<marker id="gmRunArrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="#38bdf8"/></marker></defs>',
        # Turf background & outer markings
        f'<rect x="{pad_x}" y="{pad_y}" width="{pw}" height="{ph}" fill="#143222" stroke="#e2e8f0" stroke-width="1.5"/>',
        f'<line x1="{sx(52.5)}" y1="{sy(0)}" x2="{sx(52.5)}" y2="{sy(68)}" stroke="#94a3b8" stroke-width="1" opacity="0.65"/>',
        f'<circle cx="{sx(52.5)}" cy="{sy(34)}" r="{(9.15 / 105.0) * pw:.1f}" fill="none" stroke="#94a3b8" stroke-width="1" opacity="0.65"/>',
        # Left & right penalty boxes
        f'<rect x="{sx(0)}" y="{sy(54.16)}" width="{sx(16.5) - sx(0):.1f}" height="{sy(13.84) - sy(54.16):.1f}" fill="none" stroke="#e2e8f0" stroke-width="1.2" opacity="0.75"/>',
        f'<rect x="{sx(88.5)}" y="{sy(54.16)}" width="{sx(105) - sx(88.5):.1f}" height="{sy(13.84) - sy(54.16):.1f}" fill="none" stroke="#e2e8f0" stroke-width="1.2" opacity="0.75"/>',
        # Defending goal line highlight
        f'<line x1="{sx(def_goal_x)}" y1="{sy(30.34)}" x2="{sx(def_goal_x)}" y2="{sy(37.66)}" stroke="#F28C28" stroke-width="4"/>',
        f'<text x="{w / 2}" y="18" fill="#f8fafc" font-size="12" font-weight="bold" font-family="sans-serif" text-anchor="middle">{html.escape(title)}</text>',
    ]

    # Scorer approach path & shot cone
    approach = analysis.get("scorer_approach") or {}
    path = approach.get("approach_path") or []
    if len(path) >= 2:
        pts = " ".join(f"{sx(p['x']):.1f},{sy(p['y']):.1f}" for p in path if "x" in p and "y" in p)
        last = path[-1]
        if "x" in last and "y" in last:
            parts.append(
                f'<polygon points="{sx(last["x"]):.1f},{sy(last["y"]):.1f} {sx(def_goal_x):.1f},{sy(30.34):.1f} '
                f'{sx(def_goal_x):.1f},{sy(37.66):.1f}" fill="rgba(242,140,40,0.18)" stroke="rgba(242,140,40,0.45)" stroke-width="1"/>'
            )
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="#38bdf8" stroke-width="2.5" '
            f'stroke-dasharray="6,4" marker-end="url(#gmRunArrow)"/>'
        )
        first = path[0]
        if "x" in first and "y" in first:
            parts.append(f'<circle cx="{sx(first["x"]):.1f}" cy="{sy(first["y"]):.1f}" r="5" fill="#38bdf8" stroke="#ffffff" stroke-width="1.2"/>')
        if "x" in last and "y" in last:
            parts.append(f'<circle cx="{sx(last["x"]):.1f}" cy="{sy(last["y"]):.1f}" r="6.5" fill="#ef4444" stroke="#ffffff" stroke-width="1.5"/>')
            parts.append(
                f'<text x="{sx(last["x"]):.1f}" y="{sy(last["y"]) - 10:.1f}" fill="#f8fafc" font-size="10" '
                f'font-weight="bold" font-family="sans-serif" text-anchor="middle">Scorer</text>'
            )

    # Top Ghost Fix overlay
    top_ghost = None
    for m in analysis.get("mistakes") or []:
        if m.get("ghost_fix"):
            top_ghost = m["ghost_fix"]
            break

    if top_ghost:
        ap = top_ghost.get("actual_position") or {}
        gp = top_ghost.get("ghost_position") or {}
        if "x" in ap and "y" in ap and "x" in gp and "y" in gp:
            ax, ay = sx(ap["x"]), sy(ap["y"])
            gx, gy = sx(gp["x"]), sy(gp["y"])
            red_pct = _finite(top_ghost.get("danger_reduction_pct"), 0.0)
            cpid = str(top_ghost.get("culprit_player_id", ""))
            role_labels = analysis.get("player_role_labels") or {}
            culprit_lbl = (
                top_ghost.get("display_label")
                or (role_labels.get(cpid, {}).get("full_label") if use_roles else None)
                or _format_jersey(cpid)
            )
            parts.append(
                f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{gx:.1f}" y2="{gy:.1f}" '
                f'stroke="#F28C28" stroke-width="2.2" stroke-dasharray="5,3" marker-end="url(#gmGhostArrow)"/>'
            )
            parts.append(f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="9" fill="rgba(239,68,68,0.22)" stroke="#ef4444" stroke-width="2"/>')
            parts.append(f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="4.5" fill="#ef4444"/>')
            parts.append(
                f'<text x="{ax:.1f}" y="{ay + 19:.1f}" fill="#fca5a5" font-size="9.5" font-weight="bold" '
                f'font-family="sans-serif" text-anchor="middle">{html.escape(culprit_lbl)} (Actual)</text>'
            )
            parts.append(
                f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="8" fill="rgba(242,140,40,0.24)" stroke="#F28C28" stroke-width="2" stroke-dasharray="3,2"/>'
            )
            parts.append(
                f'<text x="{gx:.1f}" y="{gy - 12:.1f}" fill="#FCD8B3" font-size="9.5" font-weight="bold" '
                f'font-family="sans-serif" text-anchor="middle">Ghost Fix (-{red_pct:.1f}%)</text>'
            )

    # Legend bar
    parts.append(
        f'<text x="{pad_x}" y="{h - 9}" fill="#cbd5e1" font-size="9.5" font-family="monospace">'
        f'Defending: {html.escape(defending_team)} (x={def_goal_x:.0f}m) | Blue dashed: Scorer run | Orange dashed: Counterfactual Ghost Fix</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


class GoalMistakeReportGenerator:
    """
    Generates an evidence-backed Goal Mistake Dossier for any curated Metrica goal
    or uploaded `vid_*` sequence.
    """

    def __init__(self, context: Optional[ReportingContext] = None):
        self.ctx = context or ReportingContext()

    def generate(
        self,
        sequence_id: Optional[str] = None,
        defending_team: Optional[str] = None,
        match_id: Optional[str] = None,
        custom_title: Optional[str] = None,
    ) -> StandardTacticalReport:
        from app.api.routes_sequences import get_sequence_and_manager
        from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer
        from app.modules.analytics_db import default_analytics_db

        target_seq_id = sequence_id or "seq_g2_goal_away"
        match_seq, manager = get_sequence_and_manager(target_seq_id)
        tracking = manager.get_sequence_tracking(
            start_frame=match_seq["start_frame"],
            end_frame=match_seq["end_frame"],
        )
        frames = tracking.get("frames", [])
        events = tracking.get("events", [])

        def_team = defending_team if defending_team in ("Home", "Away") else match_seq.get("defending_team", "Home")
        att_team = "Away" if def_team == "Home" else "Home"
        resolved_match_id = match_seq.get("match_id") or match_id or ("video_upload" if target_seq_id.startswith("vid_") else "metrica_game_2")

        resolved_goal_x = None
        resolved_goal_frame = None
        if target_seq_id.startswith("vid_"):
            home_side = match_seq.get("home_defending_side")
            if home_side in ("left", "right"):
                home_gx = 0.0 if home_side == "left" else 105.0
                resolved_goal_x = home_gx if def_team == "Home" else (105.0 - home_gx)
            goal_ts = match_seq.get("goal_timestamp_s")
            if goal_ts is not None and frames:
                closest_f = min(frames, key=lambda f: abs(float(f["time_s"]) - float(goal_ts)))
                resolved_goal_frame = int(closest_f["frame"])

        use_roles = target_seq_id.startswith("vid_")
        analyzer = GoalConcededMistakeAnalyzer()
        analysis = analyzer.analyze_conceded_goal(
            frames=frames,
            defending_team=def_team,
            goal_frame=resolved_goal_frame,
            defending_goal_x=resolved_goal_x,
            events=events,
            use_tactical_roles=use_roles,
        )
        role_labels = analysis.get("player_role_labels") or {}

        def _fmt_player(pid: str) -> str:
            if use_roles and pid in role_labels:
                return role_labels[pid]["full_label"]
            return _format_jersey(pid)

        simple = analysis.get("simple_summary") or {}
        headline = simple.get("headline") or f"Defensive breakdown analysis for {def_team} in {target_seq_id}."
        threat_verdict = simple.get("threat_verdict") or "Threat progression unavailable"
        key_takeaways = simple.get("key_takeaways") or []
        story_chapters = simple.get("story_chapters") or []
        mistakes = analysis.get("mistakes") or []
        approach = analysis.get("scorer_approach") or {}
        goal_finish = analysis.get("goal_finish") or {}
        max_red_pct = _finite(analysis.get("max_counterfactual_reduction_pct"), 0.0)
        goal_ts_label = analysis.get("goal_timestamp_label") or "--:--.-"
        data_quality = analysis.get("data_quality") or {}

        title = custom_title or f"Goal Mistake Dossier: {match_seq.get('title', target_seq_id)}"
        subtitle = f"{def_team} Defending Analysis vs {att_team} | Sequence: {target_seq_id} | Goal Time: {goal_ts_label}"

        meta = build_report_metadata(
            report_type=ReportType.GOAL_MISTAKE_DOSSIER,
            title=title,
            subtitle=subtitle,
            source_matches=[str(resolved_match_id)],
            target_match_id=str(resolved_match_id),
            target_team=def_team,
        )

        # Build embedded pitch diagram
        pitch_svg = _render_goal_mistake_pitch_svg(
            analysis=analysis,
            defending_team=def_team,
            title=f"{def_team} Conceded Goal — Approach Path & Ghost Fix ({goal_ts_label})",
            use_roles=use_roles,
        )
        viz_pitch = ReportVisualization(
            viz_id="viz_goal_mistake_pitch",
            title="Scorer Approach & Counterfactual Ghost Fix",
            viz_type="pitch_movement",
            svg_content=pitch_svg,
            metric_definition="Projected 105m x 68m trajectory of the scorer and Spearman TTI counterfactual defender shift",
            units="meters [x, y]",
            source_reference=f"{resolved_match_id} / {target_seq_id}",
            interpretation=f"Illustrates the scorer's approach lane and highest-impact defender positioning adjustment (up to -{max_red_pct:.1f}% attacking control).",
        )

        # Section 1: Executive Match-of-the-Day Summary
        takeaway_lines = "\n".join(
            f"- **{tk.get('label', 'Note')}:** {tk.get('text', '')}"
            for tk in key_takeaways
        ) or "- No additional takeaways recorded for this window."

        sec1 = ReportSection(
            section_id="sec_gm_summary",
            section_number=1,
            title="Executive Match-of-the-Day Summary",
            subtitle=f"{def_team} Defensive Breakdown ({goal_ts_label})",
            content_markdown=(
                f"### {headline}\n\n"
                f"**Threat Verdict:** {threat_verdict}\n\n"
                f"### Key Takeaways\n\n"
                f"{takeaway_lines}"
            ),
            claims=[
                ReportClaim(
                    claim_id="clm_gm_headline",
                    claim_text=headline,
                    claim_type="OBSERVATION",
                    evidence_category=EvidenceCategory.TACTICAL_INTERPRETATION,
                    source_match_id=str(resolved_match_id),
                    sequence_ids=[target_seq_id],
                    supporting_metrics={
                        "mistakes_detected": len(mistakes),
                        "max_ghost_reduction_pct": round(max_red_pct, 2),
                    },
                    assumptions=["Heuristic geometric threat model summarizes spatial danger."],
                    limitations=["Not a calibrated historical xG model."],
                )
            ],
            key_metrics={
                "mistakes_detected": len(mistakes),
                "max_ghost_reduction_pct": round(max_red_pct, 2),
                "ball_coverage_pct": round(_finite(data_quality.get("ball_coverage_pct"), 0.0), 1),
            },
        )

        # Section 2: 4-Chapter Play-by-Play Timeline (MM:SS timestamps, zero raw frame jargon)
        if story_chapters:
            chapter_md = "\n\n".join(
                f"### {ch.get('title', 'Chapter')} ({ch.get('time_label', '--:--')})\n\n{ch.get('body', '')}"
                for ch in story_chapters
            )
        else:
            chapter_md = "Play-by-play story chapters were unavailable for this sequence window."

        sec2 = ReportSection(
            section_id="sec_gm_timeline",
            section_number=2,
            title="4-Chapter Play-by-Play Timeline",
            subtitle="Plain-English chronological breakdown using MM:SS match timestamps",
            content_markdown=chapter_md,
        )

        # Section 3: Detected Defensive Mistakes & Counterfactual Ghost Fixes
        table_lines = [
            "| Mistake | Time | Culprit(s) | Severity | +Chance | -Ghost Fix | Coaching Fix |",
            "| :--- | :---: | :--- | :---: | :---: | :---: | :--- |",
        ]
        if mistakes:
            for m in mistakes:
                m_name = _format_label(str(m.get("mistake_type", "UNKNOWN")))
                m_time = str(m.get("timestamp_label") or "--:--.-")
                culprits = ", ".join(_fmt_player(pid) for pid in (m.get("involved_defenders") or [])) or "None"
                sev = f"{m.get('severity', 'LOW')} ({_finite(m.get('severity_score'), 0.0):.2f})"
                chance_delta = f"+{_finite(m.get('chance_delta_pct'), 0.0):.1f}%"
                gf = m.get("ghost_fix")
                if gf:
                    ghost_pct = f"-{_finite(gf.get('danger_reduction_pct'), 0.0):.1f}%"
                    fix_text = str(gf.get("recommendation", "Adjust recovery angle.")).replace("|", "/")
                else:
                    ghost_pct = "N/A"
                    fix_text = "Maintain compact defensive spacing and track runner."
                table_lines.append(
                    f"| {m_name} | {m_time} | {culprits} | {sev} | {chance_delta} | {ghost_pct} | {fix_text} |"
                )
        else:
            table_lines.append("| No threshold violations | --:--.- | None | LOW (0.00) | 0.0% | N/A | No defensive alert triggered for this sequence. |")

        if mistakes:
            sec3_body = (
                "The table below summarizes each detected defensive error alongside its spatial threat delta "
                "and counterfactual Ghost Fix (when computed for high-priority mistakes).\n\n"
                + "\n".join(table_lines)
            )
        else:
            sec3_body = (
                "> **No Critical Defensive Error Detected**\n>\n"
                "> Defensive structure, marking, and pressing stayed within acceptable thresholds throughout "
                "this sequence; the goal was not attributed to a single threshold-breaking defensive error.\n\n"
                + "\n".join(table_lines)
            )

        sec3 = ReportSection(
            section_id="sec_gm_mistakes",
            section_number=3,
            title="Detected Defensive Mistakes & Counterfactual Ghost Fixes",
            subtitle="Spearman TTI pitch control evaluation holding all other players constant",
            content_markdown=sec3_body,
            visualizations=[viz_pitch],
            claims=[
                ReportClaim(
                    claim_id=f"clm_gm_m_{idx}",
                    claim_text=str(m.get("tactical_explanation") or m.get("title") or "Defensive error"),
                    claim_type="VULNERABILITY",
                    evidence_category=EvidenceCategory.DETERMINISTIC_MODEL_ESTIMATE,
                    source_match_id=str(resolved_match_id),
                    sequence_ids=[target_seq_id],
                    supporting_metrics={
                        "severity_score": round(_finite(m.get("severity_score"), 0.0), 3),
                        "chance_delta_pct": round(_finite(m.get("chance_delta_pct"), 0.0), 2),
                    },
                    assumptions=["Ghost fixes shift only the primary culprit defender 2.5m-3.5m or align to median line."],
                    limitations=["Teammate reactions to the counterfactual movement are not dynamically simulated."],
                )
                for idx, m in enumerate(mistakes[:3])
            ],
            key_metrics={
                "total_mistakes": len(mistakes),
                "max_ghost_reduction_pct": round(max_red_pct, 2),
            },
        )

        # Section 4: Scorer Approach & Goal Finish Geometry
        bypassed = approach.get("defenders_bypassed") or []
        bypassed_md = (
            "\n".join(
                f"- **{_fmt_player(b.get('player_id', ''))}:** {_format_label(b.get('how_bypassed', ''))} "
                f"at {b.get('timestamp_label', '--:--.-')} (gap grew {_finite(b.get('min_gap_m')):.1f}m to {_finite(b.get('final_gap_m')):.1f}m)"
                for b in bypassed
            )
            if bypassed
            else "- No defending outfielders met the close-range bypass threshold (<= 10.0m)."
        )

        gk_offset = goal_finish.get("goalkeeper_offset_m")
        gk_offset_str = f"{_finite(gk_offset):.1f} m" if gk_offset is not None else "Unavailable"

        sec4 = ReportSection(
            section_id="sec_gm_finish",
            section_number=4,
            title="Scorer Approach & Goal Finish Geometry",
            subtitle="Trajectory classification, shot angle, and bypassed defenders",
            content_markdown=(
                f"### Approach Summary\n\n"
                f"- **Approach Pattern:** {_format_label(approach.get('approach_pattern', 'Unavailable'))}\n"
                f"- **Run Distance:** {_finite(approach.get('run_distance_m')):.1f} m\n"
                f"- **Peak Speed:** {_finite(approach.get('peak_speed_mps')):.1f} m/s\n"
                f"- **Acceleration Burst:** {approach.get('acceleration_burst_time', 'Unavailable')}\n\n"
                f"### Goal Finish Geometry\n\n"
                f"- **Shot Distance:** {_finite(goal_finish.get('shot_distance_m')):.1f} m\n"
                f"- **Open Goal Angle:** {_finite(goal_finish.get('open_goal_angle_deg')):.1f} deg\n"
                f"- **Nearest Blocker Distance:** {_finite(goal_finish.get('nearest_blocker_dist_m')):.1f} m\n"
                f"- **Goalkeeper Off-Line Offset:** {gk_offset_str}\n\n"
                f"### Defenders Bypassed\n\n"
                f"{bypassed_md}\n\n"
                f"### Result-to-Goal Narrative\n\n"
                f"{goal_finish.get('approach_to_goal_story', 'Shot geometry narrative unavailable.')}"
            ),
            key_metrics={
                "run_distance_m": round(_finite(approach.get("run_distance_m")), 2),
                "peak_speed_mps": round(_finite(approach.get("peak_speed_mps")), 2),
                "shot_distance_m": round(_finite(goal_finish.get("shot_distance_m")), 2),
                "open_goal_angle_deg": round(_finite(goal_finish.get("open_goal_angle_deg")), 2),
            },
        )

        # Section 5: Cross-Goal Context & Epistemic Limitations
        cross_goal_md = "Cross-goal SQLite warehouse summary is currently unavailable."
        cross_goal_metrics: Dict[str, Any] = {}
        try:
            summary = default_analytics_db.get_cross_goal_summary(source_type="all", defending_team="all")
            kpis = summary.get("kpis") or {}
            total_goals = int(kpis.get("total_goals_analyzed", 0))
            if total_goals > 0:
                ledger = summary.get("goals_ledger") or []
                analysis_key = f"{target_seq_id}::{def_team}"
                matched_row = next((r for r in ledger if r.get("analysis_key") == analysis_key), None)
                match_note = (
                    f"This sequence ({analysis_key}) is indexed in the SQLite warehouse."
                    if matched_row
                    else f"This specific analysis ({analysis_key}) is not yet indexed in the SQLite warehouse."
                )
                cross_goal_md = (
                    f"### Cross-Goal Warehouse Benchmark ({total_goals} Goals Indexed)\n\n"
                    f"- **Total Goals Analyzed:** {total_goals}\n"
                    f"- **Total Mistakes Logged:** {int(kpis.get('total_mistakes_logged', 0))}\n"
                    f"- **Most Frequent Mistake:** {_format_label(str(kpis.get('top_mistake_type') or 'None'))}\n"
                    f"- **Average Chance Spike:** +{_finite(kpis.get('avg_chance_spike_pct')):.1f}%\n"
                    f"- **Average Ghost Fix Reduction:** -{_finite(kpis.get('avg_ghost_reduction_pct')):.1f}%\n\n"
                    f"{match_note}"
                )
                cross_goal_metrics = {
                    "warehouse_goals_analyzed": total_goals,
                    "warehouse_avg_ghost_reduction_pct": round(_finite(kpis.get("avg_ghost_reduction_pct")), 2),
                }
            else:
                cross_goal_md = "The SQLite cross-goal warehouse currently has 0 indexed goals. Run Sync All Clips in Cross-Goal Analytics to populate benchmarks."
        except Exception:
            cross_goal_md = "Cross-goal SQLite warehouse query could not be completed for this export."

        goal_finish = analysis.get("goal_finish") or {}
        moment_chances = analysis.get("moment_chances") or {}
        gf_model_type = str(goal_finish.get("model_type") or "")
        mc_model_type = str(moment_chances.get("model_type") or "")
        meta_block = analysis.get("model_meta") or goal_finish.get("model_meta") or moment_chances.get("model_meta") or {}
        resolved_model_type = gf_model_type or mc_model_type or str(meta_block.get("model_type") or "geometric_threat_heuristic")
        is_cal_prob = bool(
            goal_finish.get("is_calibrated_probability")
            or moment_chances.get("is_calibrated_probability")
            or meta_block.get("is_calibrated_probability")
        )
        if resolved_model_type == "calibrated_logistic_xg" and is_cal_prob:
            roc_auc = meta_block.get("roc_auc")
            brier = meta_block.get("brier_score")
            metrics_bits = []
            if roc_auc is not None:
                metrics_bits.append(f"ROC-AUC {_finite(roc_auc):.3f}")
            if brier is not None:
                metrics_bits.append(f"Brier Score {_finite(brier):.3f}")
            metrics_suffix = f" ({', '.join(metrics_bits)})" if metrics_bits else ""
            xg_limitation = (
                f"Goal Chance % is produced by a calibrated scikit-learn logistic regression model "
                f"(calibrated_logistic_xg){metrics_suffix} trained on Metrica Sports open-data shot events "
                f"combined with physics-calibrated geometric priors — NOT proprietary multi-season event feeds."
            )
        else:
            xg_limitation = (
                "Goal Chance % uses a deterministic geometric threat heuristic (open angle, distance, blockers, "
                "and pitch control), NOT a calibrated historical Expected Goals (xG) model."
            )

        limitations = [
            xg_limitation,
            (
                "Player labels reflect deterministic spatial tactical roles inferred from median pitch positions rather than real-world player names."
                if use_roles
                else "Player identities use anonymous tracking IDs (e.g., Home_10, Away_24) rather than real-world player names."
            ),
            "Counterfactual Ghost Fixes evaluate Spearman (2018) pitch control while holding all other teammates and opponents fixed.",
        ]
        if target_seq_id.startswith("vid_"):
            limitations.append(
                "Uploaded video tracking relies on 2D homography projection; when auto-calibration is used, coordinates map to the selected defending half (x in [0, 58] or [47, 105]) and carry higher spatial uncertainty than optical broadcast tracking."
            )

        sec5 = ReportSection(
            section_id="sec_gm_context",
            section_number=5,
            title="Cross-Goal Context & Epistemic Limitations",
            subtitle="Historical warehouse comparison and scientific boundary conditions",
            content_markdown=(
                f"{cross_goal_md}\n\n"
                f"### Methodological Limitations\n\n"
                + "\n".join(f"- {lim}" for lim in limitations)
            ),
            key_metrics=cross_goal_metrics,
        )

        # Actionable Coaching Recommendations derived from real Ghost Fixes
        recommendations: List[ReportRecommendation] = []
        for idx, m in enumerate(mistakes):
            gf = m.get("ghost_fix")
            if not gf:
                continue
            red_pct = _finite(gf.get("danger_reduction_pct"), 0.0)
            recommendations.append(
                ReportRecommendation(
                    recommendation_id=f"rec_gm_{idx + 1}",
                    headline=f"Correct {_fmt_player(str(gf.get('culprit_player_id', '')))} Positioning (-{red_pct:.1f}% danger)",
                    details=str(gf.get("recommendation", "Recover toward the active scoring lane earlier.")),
                    priority="HIGH" if m.get("severity") == "HIGH" else "MEDIUM",
                    target_team=def_team,
                    evidence_category=EvidenceCategory.HYPOTHETICAL_COACHING_ASSUMPTION,
                    supporting_sequences=[target_seq_id],
                    counter_risks=["Shifting closer to the danger lane may leave secondary wide cutback options briefly exposed."],
                    expected_outcomes=[f"Modeled reduction of {red_pct:.1f}% in attacking pitch control at the target scoring zone."],
                )
            )
        if not recommendations:
            recommendations.append(
                ReportRecommendation(
                    recommendation_id="rec_gm_fallback",
                    headline="Preserve Rest-Defense Compactness",
                    details=f"No single outfield Ghost Fix crossed trigger thresholds for {def_team}; review video footage for ball-side screening and late box entries.",
                    priority="LOW",
                    target_team=def_team,
                    evidence_category=EvidenceCategory.TACTICAL_INTERPRETATION,
                    supporting_sequences=[target_seq_id],
                    counter_risks=["Over-compacting centrally can concede cross-field switch angles."],
                    expected_outcomes=["Maintains central shot-lane density during final-third defending."],
                )
            )

        return StandardTacticalReport(
            metadata=meta,
            executive_summary=f"{headline} ({threat_verdict}; max modeled Ghost Fix reduction: -{max_red_pct:.1f}%).",
            sections=[sec1, sec2, sec3, sec4, sec5],
            visualizations=[viz_pitch],
            recommendations=recommendations,
            supporting_sequences=[target_seq_id],
            evidence_classifications={
                "OBSERVED_TRACKING_TELEMETRY": 1,
                "DETERMINISTIC_MODEL_ESTIMATE": max(1, len(mistakes)),
                "TACTICAL_INTERPRETATION": 1,
                "HYPOTHETICAL_COACHING_ASSUMPTION": len(recommendations),
            },
            limitations=limitations,
        )
