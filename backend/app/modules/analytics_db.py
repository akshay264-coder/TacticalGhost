"""
Phase 5: SQLite Analytics Store & Cross-Goal Intelligence Engine.

Uses Python stdlib `sqlite3` (zero external dependencies) to persist analyzed
conceded-goal records (both curated Metrica goal sequences and uploaded `vid_*` clips)
and execute real SQL CTE + window-function aggregations for cross-goal intelligence.
"""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "tactical_analytics.db"

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_csv_cell(value: Any) -> Any:
    """Prevents spreadsheet formula injection on string CSV cells."""
    if value is None:
        return ""
    if isinstance(value, str) and value and value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


class AnalyticsDB:
    """Thread-safe SQLite store for cross-goal defensive mistake intelligence."""

    def __init__(self, db_path: Optional[str | Path] = None):
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS goal_analyses (
                    analysis_key TEXT PRIMARY KEY,
                    sequence_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL CHECK (source_type IN ('metrica', 'video')),
                    defending_team TEXT NOT NULL CHECK (defending_team IN ('Home', 'Away')),
                    attacking_team TEXT NOT NULL CHECK (attacking_team IN ('Home', 'Away')),
                    goal_time_s REAL,
                    goal_timestamp_label TEXT,
                    total_mistakes INTEGER NOT NULL DEFAULT 0,
                    start_chance_pct REAL,
                    peak_chance_pct REAL,
                    shot_chance_pct REAL,
                    max_ghost_reduction_pct REAL NOT NULL DEFAULT 0.0,
                    approach_pattern TEXT,
                    headline TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mistake_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_key TEXT NOT NULL,
                    mistake_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    severity_score REAL NOT NULL,
                    culprit_player_id TEXT,
                    time_s REAL,
                    timestamp_label TEXT,
                    chance_delta_pct REAL NOT NULL DEFAULT 0.0,
                    has_ghost_fix INTEGER NOT NULL DEFAULT 0,
                    ghost_reduction_pct REAL NOT NULL DEFAULT 0.0,
                    FOREIGN KEY (analysis_key) REFERENCES goal_analyses(analysis_key) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS escape_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_key TEXT NOT NULL,
                    mechanism_type TEXT NOT NULL,
                    local_ratio_label TEXT,
                    timestamp_label TEXT,
                    FOREIGN KEY (analysis_key) REFERENCES goal_analyses(analysis_key) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_goal_analyses_filters
                    ON goal_analyses (source_type, defending_team, updated_at);
                CREATE INDEX IF NOT EXISTS idx_mistake_records_key
                    ON mistake_records (analysis_key);
                CREATE INDEX IF NOT EXISTS idx_mistake_records_type
                    ON mistake_records (mistake_type);
                CREATE INDEX IF NOT EXISTS idx_escape_records_key
                    ON escape_records (analysis_key);
                CREATE INDEX IF NOT EXISTS idx_escape_records_type
                    ON escape_records (mechanism_type);
                """
            )
            conn.commit()

    def count_analyses(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM goal_analyses").fetchone()
            return int(row["cnt"]) if row else 0

    def delete_by_sequence(self, sequence_id: str) -> int:
        """
        Deletes all `goal_analyses` rows matching `sequence_id` (foreign-key cascade
        removes child `mistake_records` and `escape_records`). Returns rows deleted.
        """
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM goal_analyses WHERE sequence_id = ?",
                (str(sequence_id),),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def upsert_goal_analysis(
        self,
        sequence_meta: Dict[str, Any],
        analysis_payload: Dict[str, Any],
    ) -> str:
        """
        Idempotently persists a GoalConcededMistakeAnalyzer payload and replaces
        its child `mistake_records` and `escape_records` inside a single transaction.
        """
        sequence_id = str(sequence_meta["sequence_id"])
        defending_team = str(analysis_payload.get("defending_team") or sequence_meta.get("defending_team") or "Home")
        attacking_team = str(analysis_payload.get("attacking_team") or ("Away" if defending_team == "Home" else "Home"))
        analysis_key = f"{sequence_id}::{defending_team}"
        source_type = (
            "video"
            if sequence_id.startswith("vid_") or sequence_meta.get("source") == "video_upload"
            else "metrica"
        )
        title = str(sequence_meta.get("title") or sequence_id)

        mistakes = analysis_payload.get("mistakes") or []
        mc = analysis_payload.get("moment_chances") or {}
        sa = analysis_payload.get("scorer_approach") or {}
        gf = analysis_payload.get("goal_finish") or {}
        ss = analysis_payload.get("simple_summary") or {}
        eb = analysis_payload.get("escape_breakdown") or {}
        lm = eb.get("local_matchup") or {}
        mechanisms = eb.get("escape_mechanisms") or []

        start_chance = mc.get("chance_before_mistake_pct")
        peak_chance = mc.get("chance_after_mistake_pct")
        shot_chance = mc.get("chance_at_goal_pct")
        if shot_chance is None:
            shot_chance = gf.get("final_goal_chance_pct")

        updated_at = _utc_now_iso()

        with self._lock, self._connect() as conn:
            # For uploaded video clips, remove any opposite-team rows from earlier configs
            # so switching Home <-> Away never leaves stale duplicate analyses behind.
            if sequence_id.startswith("vid_"):
                conn.execute(
                    "DELETE FROM goal_analyses WHERE sequence_id = ? AND analysis_key != ?",
                    (sequence_id, analysis_key),
                )

            conn.execute(
                """
                INSERT INTO goal_analyses (
                    analysis_key, sequence_id, title, source_type,
                    defending_team, attacking_team, goal_time_s, goal_timestamp_label,
                    total_mistakes, start_chance_pct, peak_chance_pct, shot_chance_pct,
                    max_ghost_reduction_pct, approach_pattern, headline, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(analysis_key) DO UPDATE SET
                    sequence_id = excluded.sequence_id,
                    title = excluded.title,
                    source_type = excluded.source_type,
                    defending_team = excluded.defending_team,
                    attacking_team = excluded.attacking_team,
                    goal_time_s = excluded.goal_time_s,
                    goal_timestamp_label = excluded.goal_timestamp_label,
                    total_mistakes = excluded.total_mistakes,
                    start_chance_pct = excluded.start_chance_pct,
                    peak_chance_pct = excluded.peak_chance_pct,
                    shot_chance_pct = excluded.shot_chance_pct,
                    max_ghost_reduction_pct = excluded.max_ghost_reduction_pct,
                    approach_pattern = excluded.approach_pattern,
                    headline = excluded.headline,
                    updated_at = excluded.updated_at
                """,
                (
                    analysis_key,
                    sequence_id,
                    title,
                    source_type,
                    defending_team,
                    attacking_team,
                    analysis_payload.get("goal_time_s"),
                    analysis_payload.get("goal_timestamp_label"),
                    len(mistakes),
                    float(start_chance) if start_chance is not None else None,
                    float(peak_chance) if peak_chance is not None else None,
                    float(shot_chance) if shot_chance is not None else None,
                    float(analysis_payload.get("max_counterfactual_reduction_pct") or 0.0),
                    sa.get("approach_pattern"),
                    ss.get("headline") or analysis_payload.get("summary"),
                    updated_at,
                ),
            )

            # Replace child rows idempotently within the same transaction
            conn.execute("DELETE FROM mistake_records WHERE analysis_key = ?", (analysis_key,))
            conn.execute("DELETE FROM escape_records WHERE analysis_key = ?", (analysis_key,))

            for m in mistakes:
                gfix = m.get("ghost_fix") or None
                culprit = (
                    gfix.get("culprit_player_id")
                    if gfix
                    else (m["involved_defenders"][0] if m.get("involved_defenders") else None)
                )
                conn.execute(
                    """
                    INSERT INTO mistake_records (
                        analysis_key, mistake_type, severity, severity_score,
                        culprit_player_id, time_s, timestamp_label, chance_delta_pct,
                        has_ghost_fix, ghost_reduction_pct
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_key,
                        str(m["mistake_type"]),
                        str(m["severity"]),
                        float(m.get("severity_score") or 0.0),
                        culprit,
                        m.get("time_s"),
                        m.get("timestamp_label"),
                        float(m.get("chance_delta_pct") or 0.0),
                        1 if gfix else 0,
                        float(gfix.get("danger_reduction_pct") or 0.0) if gfix else 0.0,
                    ),
                )

            for mech in mechanisms:
                conn.execute(
                    """
                    INSERT INTO escape_records (
                        analysis_key, mechanism_type, local_ratio_label, timestamp_label
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        analysis_key,
                        str(mech["mechanism_type"]),
                        lm.get("ratio_label"),
                        mech.get("timestamp_label"),
                    ),
                )

            conn.commit()
        return analysis_key

    @staticmethod
    def _build_where(source_type: str, defending_team: str) -> Tuple[str, List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if source_type in ("metrica", "video"):
            clauses.append("g.source_type = ?")
            params.append(source_type)
        if defending_team in ("Home", "Away"):
            clauses.append("g.defending_team = ?")
            params.append(defending_team)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def get_cross_goal_summary(
        self,
        source_type: str = "all",
        defending_team: str = "all",
    ) -> Dict[str, Any]:
        """Executes CTE + window-function SQL aggregations across persisted goal analyses."""
        where_sql, params = self._build_where(source_type, defending_team)

        with self._lock, self._connect() as conn:
            # 1. KPI rollup
            kpi_row = conn.execute(
                f"""
                WITH filtered_goals AS (
                    SELECT g.* FROM goal_analyses g {where_sql}
                ),
                filtered_mistakes AS (
                    SELECT m.* FROM mistake_records m
                    INNER JOIN filtered_goals g ON g.analysis_key = m.analysis_key
                )
                SELECT
                    (SELECT COUNT(*) FROM filtered_goals) AS total_goals_analyzed,
                    (SELECT COUNT(*) FROM filtered_mistakes) AS total_mistakes_logged,
                    (SELECT ROUND(AVG(chance_delta_pct), 2) FROM filtered_mistakes) AS avg_chance_spike_pct,
                    (SELECT ROUND(AVG(ghost_reduction_pct), 2) FROM filtered_mistakes WHERE has_ghost_fix = 1) AS avg_ghost_reduction_pct
                """,
                params,
            ).fetchone()

            # 2. Mistake Impact Ranking (CTE + RANK() OVER window function)
            mistake_rows = conn.execute(
                f"""
                WITH filtered_mistakes AS (
                    SELECT m.*
                    FROM mistake_records m
                    INNER JOIN goal_analyses g ON g.analysis_key = m.analysis_key
                    {where_sql}
                ),
                totals AS (
                    SELECT COUNT(*) AS total_cnt FROM filtered_mistakes
                ),
                grouped AS (
                    SELECT
                        mistake_type,
                        COUNT(*) AS occurrences,
                        ROUND(AVG(severity_score), 2) AS avg_severity_score,
                        ROUND(AVG(chance_delta_pct), 2) AS avg_chance_delta_pct,
                        ROUND(AVG(CASE WHEN has_ghost_fix = 1 THEN ghost_reduction_pct END), 2) AS avg_ghost_reduction_pct
                    FROM filtered_mistakes
                    GROUP BY mistake_type
                )
                SELECT
                    gr.mistake_type,
                    gr.occurrences,
                    ROUND(100.0 * gr.occurrences / NULLIF(t.total_cnt, 0), 1) AS share_pct,
                    gr.avg_severity_score,
                    COALESCE(gr.avg_chance_delta_pct, 0.0) AS avg_chance_delta_pct,
                    COALESCE(gr.avg_ghost_reduction_pct, 0.0) AS avg_ghost_reduction_pct,
                    RANK() OVER (
                        ORDER BY gr.occurrences DESC, gr.avg_chance_delta_pct DESC, gr.avg_severity_score DESC
                    ) AS impact_rank
                FROM grouped gr
                CROSS JOIN totals t
                ORDER BY impact_rank ASC, gr.mistake_type ASC
                """,
                params,
            ).fetchall()

            # 3. Escape Mechanism Ranking
            escape_rows = conn.execute(
                f"""
                WITH filtered_escapes AS (
                    SELECT e.*
                    FROM escape_records e
                    INNER JOIN goal_analyses g ON g.analysis_key = e.analysis_key
                    {where_sql}
                ),
                totals AS (
                    SELECT COUNT(*) AS total_cnt FROM filtered_escapes
                )
                SELECT
                    e.mechanism_type,
                    COUNT(*) AS occurrences,
                    ROUND(100.0 * COUNT(*) / NULLIF(t.total_cnt, 0), 1) AS share_pct
                FROM filtered_escapes e
                CROSS JOIN totals t
                GROUP BY e.mechanism_type
                ORDER BY occurrences DESC, e.mechanism_type ASC
                """,
                params,
            ).fetchall()

            # 4. Approach Pattern Breakdown
            approach_rows = conn.execute(
                f"""
                SELECT
                    g.approach_pattern,
                    COUNT(*) AS occurrences,
                    ROUND(AVG(g.shot_chance_pct), 1) AS avg_shot_chance_pct
                FROM goal_analyses g
                {where_sql}
                {"AND" if where_sql else "WHERE"} g.approach_pattern IS NOT NULL
                GROUP BY g.approach_pattern
                ORDER BY occurrences DESC, avg_shot_chance_pct DESC
                """,
                params,
            ).fetchall()

            # 5. Goals Ledger
            ledger_rows = conn.execute(
                f"""
                SELECT
                    g.analysis_key,
                    g.sequence_id,
                    g.title,
                    g.source_type,
                    g.defending_team,
                    g.attacking_team,
                    g.goal_time_s,
                    g.goal_timestamp_label,
                    g.total_mistakes,
                    g.start_chance_pct,
                    g.peak_chance_pct,
                    g.shot_chance_pct,
                    g.max_ghost_reduction_pct,
                    g.approach_pattern,
                    g.headline,
                    g.updated_at
                FROM goal_analyses g
                {where_sql}
                ORDER BY g.updated_at DESC, g.sequence_id ASC
                """,
                params,
            ).fetchall()

        mistake_breakdown = [dict(r) for r in mistake_rows]
        top_mistake_type = mistake_breakdown[0]["mistake_type"] if mistake_breakdown else None

        return {
            "filters": {
                "source_type": source_type,
                "defending_team": defending_team,
            },
            "kpis": {
                "total_goals_analyzed": int(kpi_row["total_goals_analyzed"] or 0),
                "total_mistakes_logged": int(kpi_row["total_mistakes_logged"] or 0),
                "top_mistake_type": top_mistake_type,
                "avg_chance_spike_pct": float(kpi_row["avg_chance_spike_pct"] or 0.0),
                "avg_ghost_reduction_pct": float(kpi_row["avg_ghost_reduction_pct"] or 0.0),
            },
            "mistake_breakdown": mistake_breakdown,
            "escape_breakdown": [dict(r) for r in escape_rows],
            "approach_breakdown": [dict(r) for r in approach_rows],
            "goals_ledger": [dict(r) for r in ledger_rows],
        }

    def generate_csv_export(
        self,
        source_type: str = "all",
        defending_team: str = "all",
    ) -> str:
        """Generates a formula-safe CSV joining `goal_analyses` and `mistake_records`."""
        where_sql, params = self._build_where(source_type, defending_team)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    g.analysis_key,
                    g.sequence_id,
                    g.title,
                    g.source_type,
                    g.defending_team,
                    g.attacking_team,
                    g.goal_timestamp_label,
                    g.start_chance_pct,
                    g.peak_chance_pct,
                    g.shot_chance_pct,
                    g.max_ghost_reduction_pct,
                    g.approach_pattern,
                    m.mistake_type,
                    m.severity,
                    m.severity_score,
                    m.culprit_player_id,
                    m.timestamp_label AS mistake_timestamp_label,
                    m.chance_delta_pct,
                    m.has_ghost_fix,
                    m.ghost_reduction_pct,
                    g.updated_at
                FROM goal_analyses g
                LEFT JOIN mistake_records m ON m.analysis_key = g.analysis_key
                {where_sql}
                ORDER BY g.updated_at DESC, m.severity_score DESC
                """,
                params,
            ).fetchall()

        headers = [
            "analysis_key",
            "sequence_id",
            "title",
            "source_type",
            "defending_team",
            "attacking_team",
            "goal_timestamp_label",
            "start_chance_pct",
            "peak_chance_pct",
            "shot_chance_pct",
            "max_ghost_reduction_pct",
            "approach_pattern",
            "mistake_type",
            "severity",
            "severity_score",
            "culprit_player_id",
            "mistake_timestamp_label",
            "chance_delta_pct",
            "has_ghost_fix",
            "ghost_reduction_pct",
            "updated_at",
        ]

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([_sanitize_csv_cell(row[col]) for col in headers])
        return buf.getvalue()


default_analytics_db = AnalyticsDB()


def _is_goal_sequence(seq: Dict[str, Any]) -> bool:
    sid = str(seq.get("sequence_id", "")).lower()
    title = str(seq.get("title", "")).lower()
    events = " ".join(str(e) for e in (seq.get("key_events") or [])).lower()
    return (
        sid.startswith("vid_")
        or "goal" in sid
        or "goal" in title
        or "goal" in events
    )


def sync_all_goals(
    db: Optional[AnalyticsDB] = None,
) -> int:
    """
    Indexes all curated Metrica goal sequences + ready `vid_*` uploaded clips
    into the SQLite analytics store. Returns count of goals synced.
    """
    from app.api.routes_sequences import list_sequences, get_sequence_and_manager
    from app.modules.goal_mistake_analyzer import GoalConcededMistakeAnalyzer

    target_db = db or default_analytics_db
    analyzer = GoalConcededMistakeAnalyzer()
    all_seqs = list_sequences()
    synced = 0

    for seq in all_seqs:
        if not _is_goal_sequence(seq):
            continue
        try:
            seq_meta, mgr = get_sequence_and_manager(seq["sequence_id"])
            tracking = mgr.get_sequence_tracking(
                start_frame=seq_meta["start_frame"],
                end_frame=seq_meta["end_frame"],
            )
            frames = tracking.get("frames", [])
            if not frames:
                continue

            def_team = seq_meta.get("defending_team") or "Home"
            resolved_goal_x = None
            resolved_goal_frame = None
            if seq_meta["sequence_id"].startswith("vid_"):
                home_side = seq_meta.get("home_defending_side")
                if home_side in ("left", "right"):
                    home_gx = 0.0 if home_side == "left" else 105.0
                    resolved_goal_x = home_gx if def_team == "Home" else (105.0 - home_gx)
                goal_ts = seq_meta.get("goal_timestamp_s")
                if goal_ts is not None:
                    closest_f = min(frames, key=lambda f: abs(float(f["time_s"]) - float(goal_ts)))
                    resolved_goal_frame = int(closest_f["frame"])

            analysis = analyzer.analyze_conceded_goal(
                frames=frames,
                defending_team=def_team,
                goal_frame=resolved_goal_frame,
                defending_goal_x=resolved_goal_x,
                events=tracking.get("events", []),
            )
            target_db.upsert_goal_analysis(seq_meta, analysis)
            synced += 1
        except Exception as exc:
            logger.warning("Failed to sync goal sequence %s: %s", seq.get("sequence_id"), exc)

    return synced
