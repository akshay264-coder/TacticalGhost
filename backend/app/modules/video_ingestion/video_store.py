"""
Persistent Job & Sequence Store for uploaded match videos (Phase 2A).

Directory layout per job under `backend/data/video_uploads/{job_id}/`:
- source.mp4      : original uploaded video clip
- preview.jpg     : representative frame for team selection & calibration
- status.json     : job state, progress, metadata, clusters, calibration, error
- tracking.json   : MatchDataManager-compatible tracking payload + pixel_boxes
- mistakes.json   : GoalConcededMistakeAnalyzer output
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.pitch import PITCH_DIMS

BACKEND_DIR = Path(__file__).resolve().parents[3]
VIDEO_UPLOADS_DIR = str(BACKEND_DIR / "data" / "video_uploads")

VALID_STATUSES = (
    "uploaded",
    "queued",
    "processing",
    "tracking",
    "projecting",
    "analyzing_mistakes",
    "ready",
    "failed",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    os.replace(tmp_path, path)


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class UploadedVideoSequenceManager:
    """
    Duck-typed adapter matching MatchDataManager's interface so routes_sequences.py
    and routes_analytics.py treat ready `vid_{job_id}` uploads as first-class sequences.
    """

    def __init__(self, store: "VideoUploadStore", job_id: str):
        self.store = store
        self.job_id = job_id
        self.match_id = f"video_{job_id}"
        self.sequence_id = f"vid_{job_id}"

    def get_curated_sequences(self) -> List[Dict[str, Any]]:
        status = self.store.get_status(self.job_id)
        if not status or status.get("status") != "ready":
            return []
        tracking = self.store.get_tracking(self.job_id)
        if not tracking:
            return []

        frames = tracking.get("frames", [])
        start_frame = int(tracking.get("start_frame", frames[0]["frame"] if frames else 0))
        end_frame = int(tracking.get("end_frame", frames[-1]["frame"] if frames else 0))
        start_time_s = float(frames[0]["time_s"]) if frames else 0.0
        end_time_s = float(frames[-1]["time_s"]) if frames else 0.0
        duration_s = round(max(0.0, end_time_s - start_time_s), 2)

        defending_team = status.get("defending_team") or "Home"
        attacking_team = "Away" if defending_team == "Home" else "Home"
        mistakes = self.store.get_mistakes(self.job_id) or {}
        decision_frames = []
        if mistakes.get("goal_frame") is not None:
            decision_frames.append(int(mistakes["goal_frame"]))
        for m in (mistakes.get("mistakes") or [])[:2]:
            kf = m.get("key_frame")
            if kf is not None and int(kf) not in decision_frames:
                decision_frames.append(int(kf))
        if not decision_frames and frames:
            decision_frames.append(int(frames[len(frames) // 2]["frame"]))

        return [
            {
                "sequence_id": self.sequence_id,
                "title": status.get("title") or f"Uploaded Clip — {status.get('original_filename') or self.job_id}",
                "match_id": self.match_id,
                "period": 1,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "start_time_s": round(start_time_s, 2),
                "end_time_s": round(end_time_s, 2),
                "duration_s": duration_s,
                "attacking_team": attacking_team,
                "defending_team": defending_team,
                "key_events": ["VIDEO_UPLOAD", "GOAL_ANALYSIS"],
                "tactical_theme": "User-uploaded football clip analyzed via video-to-tracking pipeline",
                "decision_frames": decision_frames,
                "source": "video_upload",
                "job_id": self.job_id,
                "home_cluster_id": status.get("home_cluster_id"),
                "home_defending_side": status.get("home_defending_side"),
                "goal_timestamp_s": status.get("goal_timestamp_s"),
                "analysis_run_id": status.get("analysis_run_id"),
                "video_meta": status.get("video_meta"),
            }
        ]

    def get_sequence_tracking(
        self,
        start_frame: Optional[int] = None,
        end_frame: Optional[int] = None,
        fps: Optional[float] = None,
    ) -> Dict[str, Any]:
        tracking = self.store.get_tracking(self.job_id)
        if not tracking:
            raise FileNotFoundError(f"Tracking data not found for video job {self.job_id}")

        frames = tracking.get("frames", [])
        if start_frame is not None or end_frame is not None:
            lo = start_frame if start_frame is not None else -10**12
            hi = end_frame if end_frame is not None else 10**12
            frames = [f for f in frames if lo <= int(f["frame"]) <= hi]

        return {
            "start_frame": int(frames[0]["frame"]) if frames else int(tracking.get("start_frame", 0)),
            "end_frame": int(frames[-1]["frame"]) if frames else int(tracking.get("end_frame", 0)),
            "total_frames": len(frames),
            "fps": float(fps) if fps is not None else float(tracking.get("fps", 25.0)),
            "pitch_dimensions": tracking.get(
                "pitch_dimensions",
                {"length": PITCH_DIMS.length, "width": PITCH_DIMS.width},
            ),
            "events": tracking.get("events", []),
            "frames": frames,
        }

    def get_mistakes(self) -> Optional[Dict[str, Any]]:
        return self.store.get_mistakes(self.job_id)


class VideoUploadStore:
    """Thread-safe filesystem store for uploaded football video jobs."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = Path(base_dir or VIDEO_UPLOADS_DIR)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _validate_job_id(self, job_id: str) -> str:
        safe = "".join(ch for ch in job_id if ch.isalnum() or ch in ("_", "-"))
        if not safe or safe != job_id:
            raise ValueError(f"Invalid job_id: {job_id!r}")
        return safe

    def job_dir(self, job_id: str) -> Path:
        return self.base_dir / self._validate_job_id(job_id)

    def source_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "source.mp4"

    def preview_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "preview.jpg"

    def status_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "status.json"

    def tracking_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "tracking.json"

    def mistakes_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "mistakes.json"

    def create_job(
        self,
        original_filename: str,
        title: Optional[str] = None,
        job_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        jid = self._validate_job_id(job_id) if job_id else uuid.uuid4().hex[:12]
        jdir = self.job_dir(jid)
        now = _utc_now_iso()
        status = {
            "job_id": jid,
            "status": "uploaded",
            "progress_pct": 0.0,
            "error": None,
            "sequence_id": f"vid_{jid}",
            "original_filename": original_filename,
            "title": title or f"Uploaded Clip — {original_filename}",
            "video_meta": None,
            "clusters": [],
            "home_cluster_id": None,
            "home_lab_center": None,
            "away_lab_center": None,
            "analysis_run_id": None,
            "defending_team": "Home",
            "calibration": None,
            "manual_corners": None,
            "detector_backend": None,
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            jdir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(self.status_path(jid), status)
        return status

    def get_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            path = self.status_path(job_id)
        except ValueError:
            return None
        with self._lock:
            return _read_json(path)

    def update_status(self, job_id: str, **updates: Any) -> Dict[str, Any]:
        if "status" in updates and updates["status"] not in VALID_STATUSES:
            raise ValueError(f"Invalid job status {updates['status']!r}; expected one of {VALID_STATUSES}")
        with self._lock:
            current = _read_json(self.status_path(job_id))
            if current is None:
                raise FileNotFoundError(f"Job {job_id} does not exist")
            current.update(updates)
            current["updated_at"] = _utc_now_iso()
            _atomic_write_json(self.status_path(job_id), current)
            return current

    def save_tracking(self, job_id: str, tracking: Dict[str, Any]) -> None:
        with self._lock:
            _atomic_write_json(self.tracking_path(job_id), tracking)

    def get_tracking(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return _read_json(self.tracking_path(job_id))

    def save_mistakes(self, job_id: str, mistakes: Dict[str, Any]) -> None:
        with self._lock:
            _atomic_write_json(self.mistakes_path(job_id), mistakes)

    def get_mistakes(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return _read_json(self.mistakes_path(job_id))

    def clear_analysis_artifacts(self, job_id: str) -> None:
        """Removes stale tracking.json and mistakes.json before a new analysis run."""
        with self._lock:
            for path in (self.tracking_path(job_id), self.mistakes_path(job_id)):
                if path.exists():
                    try:
                        path.unlink()
                    except OSError:
                        pass

    def recover_interrupted_jobs(self) -> int:
        """
        Marks any leftover in-flight jobs (`queued`, `processing`, `tracking`,
        `projecting`, `analyzing_mistakes`) as `failed` after a server restart.
        Returns count of recovered jobs.
        """
        interrupted_states = {"queued", "processing", "tracking", "projecting", "analyzing_mistakes"}
        recovered = 0
        if not self.base_dir.exists():
            return 0
        with self._lock:
            for child in self.base_dir.iterdir():
                if not child.is_dir():
                    continue
                status_file = child / "status.json"
                current = _read_json(status_file)
                if not current:
                    continue
                if str(current.get("status", "")) in interrupted_states:
                    current["status"] = "failed"
                    current["error"] = "Interrupted by server restart — click Reconfigure to retry"
                    current["updated_at"] = _utc_now_iso()
                    _atomic_write_json(status_file, current)
                    recovered += 1
        return recovered

    def list_jobs(self, include_children: bool = False) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        if not self.base_dir.exists():
            return jobs
        for child in sorted(self.base_dir.iterdir()):
            if not child.is_dir():
                continue
            status = _read_json(child / "status.json")
            if not status:
                continue
            if not include_children and status.get("is_multi_goal_child"):
                continue
            jobs.append(status)
        jobs.sort(key=lambda j: j.get("created_at", ""), reverse=True)
        return jobs

    def delete_job(self, job_id: str) -> bool:
        jdir = self.job_dir(job_id)
        with self._lock:
            if not jdir.exists():
                return False
            shutil.rmtree(jdir)
            return True

    def list_ready_sequences(self) -> List[Dict[str, Any]]:
        """Returns sequence metadata dicts for all ready uploaded video jobs (including child goals)."""
        sequences: List[Dict[str, Any]] = []
        for job in self.list_jobs(include_children=True):
            if job.get("status") != "ready":
                continue
            # Skip multi-goal parent shell if child goal jobs carry the real tracking
            if job.get("multi_goal_jobs"):
                continue
            mgr = UploadedVideoSequenceManager(self, job["job_id"])
            sequences.extend(mgr.get_curated_sequences())
        return sequences

    def get_sequence_and_manager(
        self, sequence_id: str
    ) -> Optional[Tuple[Dict[str, Any], UploadedVideoSequenceManager]]:
        """Resolves a `vid_{job_id}` sequence ID to (sequence_meta, manager) if ready."""
        if not sequence_id.startswith("vid_"):
            return None
        job_id = sequence_id[4:]
        status = self.get_status(job_id)
        if not status or status.get("status") != "ready":
            return None
        mgr = UploadedVideoSequenceManager(self, job_id)
        seqs = mgr.get_curated_sequences()
        if not seqs:
            return None
        return seqs[0], mgr


default_video_store = VideoUploadStore()
