"""
Phase 11 Regression & Ship-Readiness Tests:
- GET /api/health schema and status == "ok"
- SQLite delete_by_sequence on DELETE /api/video-uploads/jobs/{job_id}
- SQLite reconfigure cleanup (switching Home <-> Away leaves zero stale rows)
- ReportLab XML escaping (&, <, >) and .tmp.html cleanup
- Narrow / portrait aspect auto-calibration warning
"""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.modules.analytics_db import AnalyticsDB
from app.modules.video_ingestion.homography import PitchHomographyCalibrator
from app.reporting.exporters.pdf_exporter import PdfReportExporter
from app.reporting.report_schema import (
    EvidenceCategory,
    ReportMetadata,
    ReportRecommendation,
    ReportSection,
    ReportType,
    StandardTacticalReport,
)


client = TestClient(app)


def test_health_endpoint_readiness():
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["version"] == "2.0.0"
    assert isinstance(body["xg_model_ready"], bool)
    assert isinstance(body["analytics_db_ready"], bool)
    assert isinstance(body["metrica_data_available"], bool)
    assert body["xg_model_ready"] is True
    assert body["metrica_data_available"] is True


def test_analytics_db_reconfigure_and_delete_by_sequence(tmp_path):
    db = AnalyticsDB(db_path=tmp_path / "test_phase11.db")
    seq_meta = {"sequence_id": "vid_abc123", "title": "Test Clip", "source": "video_upload"}

    payload_away = {
        "defending_team": "Away",
        "attacking_team": "Home",
        "goal_time_s": 8.0,
        "goal_timestamp_label": "00:08.0",
        "mistakes": [
            {
                "mistake_type": "BROKEN_OFFSIDE_LINE",
                "severity": "HIGH",
                "severity_score": 0.82,
                "involved_defenders": ["Away_4"],
                "time_s": 6.5,
                "timestamp_label": "00:06.5",
                "chance_delta_pct": 18.0,
            }
        ],
        "escape_breakdown": {"local_matchup": {"ratio_label": "3v2"}, "escape_mechanisms": []},
    }
    db.upsert_goal_analysis(seq_meta, payload_away)
    summary_1 = db.get_cross_goal_summary()
    assert summary_1["kpis"]["total_goals_analyzed"] == 1
    assert summary_1["goals_ledger"][0]["analysis_key"] == "vid_abc123::Away"

    # Reconfigure same uploaded clip to defending_team="Home" -> old ::Away row must be gone
    payload_home = {
        **payload_away,
        "defending_team": "Home",
        "attacking_team": "Away",
    }
    db.upsert_goal_analysis(seq_meta, payload_home)
    summary_2 = db.get_cross_goal_summary()
    assert summary_2["kpis"]["total_goals_analyzed"] == 1
    assert [r["analysis_key"] for r in summary_2["goals_ledger"]] == ["vid_abc123::Home"]

    deleted = db.delete_by_sequence("vid_abc123")
    assert deleted == 1
    summary_3 = db.get_cross_goal_summary()
    assert summary_3["kpis"]["total_goals_analyzed"] == 0
    assert summary_3["kpis"]["total_mistakes_logged"] == 0


def test_delete_video_job_cleans_analytics_db(tmp_path):
    from app.api import routes_video_ingestion as rvi
    from app.modules.video_ingestion.video_store import VideoUploadStore

    temp_store = VideoUploadStore(base_dir=tmp_path / "uploads")
    temp_db = AnalyticsDB(db_path=tmp_path / "analytics.db")
    job_id = temp_store.create_job("clip.mp4", title="Delete Cleanup Test")["job_id"]
    seq_id = f"vid_{job_id}"
    temp_db.upsert_goal_analysis(
        {"sequence_id": seq_id, "title": "Delete Cleanup Test", "source": "video_upload"},
        {
            "defending_team": "Home",
            "attacking_team": "Away",
            "mistakes": [],
            "escape_breakdown": {"local_matchup": {"ratio_label": "4v2"}, "escape_mechanisms": []},
        },
    )
    assert temp_db.count_analyses() == 1

    with patch.object(rvi, "default_video_store", temp_store), patch(
        "app.modules.analytics_db.default_analytics_db", temp_db
    ):
        res = client.delete(f"/api/video-uploads/jobs/{job_id}")
        assert res.status_code == 200
        assert res.json()["deleted"] is True

    assert temp_db.count_analyses() == 0


def test_pdf_exporter_escapes_xml_and_cleans_tmp_html(tmp_path):
    report = StandardTacticalReport(
        metadata=ReportMetadata(
            report_id="rep_xml_test",
            report_type=ReportType.GOAL_MISTAKE_DOSSIER,
            title="Press & Cover <Test> Dossier",
            subtitle="Angle > 25 deg & x < 16.5m",
            generated_at="2026-12-24T00:00:00+00:00",
            source_matches=["seq_g2_goal_away"],
        ),
        executive_summary="Summary with & < > characters.",
        sections=[
            ReportSection(
                section_id="sec_1",
                section_number=1,
                title="Chances & Space <16m>",
                subtitle="Observed vs Model",
                content_markdown="Defenders left **huge** space where gap > 3.5m & angle < 40 deg.",
            )
        ],
        recommendations=[
            ReportRecommendation(
                recommendation_id="rec_1",
                priority="HIGH",
                target_team="Home",
                evidence_category=EvidenceCategory.HYPOTHETICAL_COACHING_ASSUMPTION,
                headline="Hold line & screen <Zone 14>",
                details="Shift 2.5m inward when ball_x > 25m & carrier unpressured.",
                counter_risks=["Weak-side switch > 30m & overlap"],
            )
        ],
        limitations=["Requires x < 105m & y > 0m.", "Not proprietary multi-season feed."],
    )

    out_pdf = tmp_path / "xml_escape_test.pdf"
    ok_rl = PdfReportExporter._export_reportlab_fallback(report, str(out_pdf))
    assert ok_rl is True
    assert out_pdf.exists() and out_pdf.stat().st_size > 500

    # Simulate Chrome failure and verify .tmp.html is cleaned up
    out_pdf_2 = tmp_path / "chrome_fail_test.pdf"
    tmp_html = Path(str(out_pdf_2).replace(".pdf", ".tmp.html"))
    with patch("app.reporting.exporters.pdf_exporter.subprocess.run", side_effect=RuntimeError("chrome crash")):
        ok_fb = PdfReportExporter.export_pdf(report, str(out_pdf_2))
        assert ok_fb is True
    assert not tmp_html.exists()


def test_narrow_aspect_homography_emits_calibration_warning():
    cal_portrait = PitchHomographyCalibrator()
    res_p = cal_portrait.fit_defending_half_trapezoid(width=720, height=1280, defending_side="left")
    assert res_p["is_valid"] is True
    assert res_p["calibration_warning"] is not None
    assert "Portrait/narrow" in res_p["calibration_warning"]

    cal_wide = PitchHomographyCalibrator()
    res_w = cal_wide.fit_defending_half_trapezoid(width=1280, height=720, defending_side="left")
    assert res_w["is_valid"] is True
    assert res_w["calibration_warning"] is None
