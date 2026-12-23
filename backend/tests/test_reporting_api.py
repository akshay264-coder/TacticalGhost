"""
API Integration Tests for Reporting System Endpoints.
Verifies /api/reports/ routes, request/response validation, error handling, and history.
"""

import os
import pytest
from app.api.routes_reporting import (
    get_reporting_status,
    get_report_types,
    get_report_templates,
    get_report_history,
    generate_report,
    preview_report,
    get_report_by_id,
    get_report_html,
    get_report_pdf,
    get_report_json,
    delete_report
)
from app.reporting.report_schema import ExportFormat, ReportGenerationRequest, ReportType
from fastapi import HTTPException


def test_api_reporting_status_and_metadata():
    status = get_reporting_status()
    assert status["status"] == "OPERATIONAL"
    assert status["engine_version"] == "2.0.0"
    assert len(status["supported_report_types"]) == 8
    assert "goal_mistake_dossier" in status["supported_report_types"]

    types = get_report_types()
    assert len(types) == 8
    assert any(t["type"] == "MATCH_INTELLIGENCE" for t in types)
    assert any(t["type"] == "goal_mistake_dossier" for t in types)

    templates = get_report_templates()
    assert len(templates) >= 6
    assert any(tpl["template_id"] == "tpl_exec_brief" for tpl in templates)


def test_api_generate_and_retrieve_and_delete_report():
    req = ReportGenerationRequest(
        report_type=ReportType.EXECUTIVE_SUMMARY,
        match_id="metrica_game_1",
        custom_title="API Integration Test Executive Brief"
    )
    res = generate_report(req)
    assert res.status == "COMPLETED"
    report_id = res.report_id
    assert report_id.startswith("tg_")

    # Retrieve report by ID
    fetched = get_report_by_id(report_id)
    assert fetched.metadata.report_id == report_id
    assert fetched.metadata.title == "API Integration Test Executive Brief"

    # HTML
    html_resp = get_report_html(report_id)
    assert "<!DOCTYPE html>" in html_resp.body.decode("utf-8")

    # JSON
    json_resp = get_report_json(report_id)
    assert json_resp.status_code == 200

    # History
    hist = get_report_history()
    assert any(h["report_id"] == report_id for h in hist)

    # Delete
    del_res = delete_report(report_id)
    assert del_res["status"] == "DELETED"

    # Verify 404 after deletion
    with pytest.raises(HTTPException) as exc_info:
        get_report_by_id(report_id)
    assert exc_info.value.status_code == 404


def test_api_preview_report():
    req = ReportGenerationRequest(
        report_type=ReportType.TACTICAL_ANALYSIS,
        match_id="metrica_game_1"
    )
    prev = preview_report(req)
    assert prev.metadata.report_type == ReportType.TACTICAL_ANALYSIS
    assert len(prev.sections) >= 3


def test_api_error_handling_not_found():
    with pytest.raises(HTTPException) as exc_info:
        get_report_by_id("non_existent_report_id_12345")
    assert exc_info.value.status_code == 404


def test_api_generate_goal_mistake_dossier_pdf_and_html():
    req = ReportGenerationRequest(
        report_type=ReportType.GOAL_MISTAKE_DOSSIER,
        sequence_id="seq_g2_goal_away",
        defending_team="Home",
        export_formats=[ExportFormat.PDF, ExportFormat.HTML],
    )
    res = generate_report(req)
    report_id = res.report_id
    try:
        assert res.status == "COMPLETED"
        assert res.report_type == ReportType.GOAL_MISTAKE_DOSSIER
        assert "pdf" in res.export_links
        assert "html" in res.export_links

        rep = res.report_data
        assert rep is not None
        assert len(rep.sections) == 5
        assert "seq_g2_goal_away" in rep.supporting_sequences

        # Verify HTML artifact contains table and embedded pitch SVG
        html_resp = get_report_html(report_id)
        html_body = html_resp.body.decode("utf-8")
        assert "<!DOCTYPE html>" in html_body
        assert '<table class="report-table">' in html_body
        assert "<svg" in html_body
        assert "Executive Match-of-the-Day Summary" in html_body

        # Verify PDF artifact exists and starts with %PDF header
        pdf_resp = get_report_pdf(report_id)
        assert os.path.exists(pdf_resp.path)
        assert os.path.getsize(pdf_resp.path) > 1000
        with open(pdf_resp.path, "rb") as f:
            assert f.read(4) == b"%PDF"
    finally:
        delete_report(report_id)
