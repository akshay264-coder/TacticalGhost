"""
Phase 14 Hardening & Cloud Stability Tests:
1. recover_interrupted_jobs() marks stuck queued/processing/tracking jobs failed while leaving ready untouched.
2. Corrupt/non-video uploads return HTTP 400 with zero leftover files; oversized uploads return HTTP 413.
3. Invalid / path-traversal job_id and report_id values return HTTP 400.
4. TG_DISABLE_YOLO=1 surfaces yolo_enabled=False in /api/health and forces chromatic fallback.
"""

import io
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.modules.video_ingestion.video_store import VideoUploadStore


client = TestClient(app)


def test_recover_interrupted_jobs(tmp_path):
    store = VideoUploadStore(base_dir=tmp_path / "uploads")
    j_queued = store.create_job("a.mp4")["job_id"]
    j_track = store.create_job("b.mp4")["job_id"]
    j_ready = store.create_job("c.mp4")["job_id"]

    store.update_status(j_queued, status="queued")
    store.update_status(j_track, status="tracking")
    store.update_status(j_ready, status="ready")

    recovered = store.recover_interrupted_jobs()
    assert recovered == 2

    s_q = store.get_status(j_queued)
    s_t = store.get_status(j_track)
    s_r = store.get_status(j_ready)
    assert s_q["status"] == "failed" and "server restart" in s_q["error"]
    assert s_t["status"] == "failed" and "server restart" in s_t["error"]
    assert s_r["status"] == "ready"


def test_corrupt_and_oversized_upload_guards(tmp_path):
    from app.api import routes_video_ingestion as rvi

    store = VideoUploadStore(base_dir=tmp_path / "uploads")
    with patch.object(rvi, "default_video_store", store):
        # 1. Corrupt non-video bytes disguised as .mp4 -> HTTP 400 & zero orphaned dirs
        res_bad = client.post(
            "/api/video-uploads/upload",
            files={"file": ("corrupt.mp4", io.BytesIO(b"not a real video file"), "video/mp4")},
        )
        assert res_bad.status_code == 400
        assert store.list_jobs() == []

        # 2. Oversized stream beyond MAX_UPLOAD_BYTES -> HTTP 413 & zero orphaned dirs
        with patch.object(rvi, "MAX_UPLOAD_BYTES", 32):
            res_big = client.post(
                "/api/video-uploads/upload",
                files={"file": ("big.mp4", io.BytesIO(b"x" * 128), "video/mp4")},
            )
            assert res_big.status_code == 413
            assert store.list_jobs() == []


def test_invalid_job_and_report_ids_rejected():
    for bad_id in ("bad.id", "evil$name", "..%2Fetc"):
        assert client.get(f"/api/video-uploads/jobs/{bad_id}").status_code in (400, 404)
    # Explicit direct check for invalid characters reaching route handler
    assert client.get("/api/video-uploads/jobs/bad.id").status_code == 400
    assert client.delete("/api/video-uploads/jobs/bad.id").status_code == 400
    assert client.get("/api/reports/bad.id").status_code == 400
    assert client.delete("/api/reports/bad.id").status_code == 400


def test_tg_disable_yolo_env_guard(monkeypatch):
    monkeypatch.setenv("TG_DISABLE_YOLO", "1")
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["yolo_enabled"] is False

    from app.api import routes_video_ingestion as rvi
    assert rvi._effective_use_yolo(True) is False
    assert rvi._effective_use_yolo(False) is False
