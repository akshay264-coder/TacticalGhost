"""
Tracking Adapter: Video Intelligence to TacticalGhost Analytics Engine.
Converts unified video-derived tracking datasets into the exact frame format
consumed by TacticalGhost pitch control, space creation, pressing, and decision modules.
"""

from typing import Dict, List, Any, Optional
import numpy as np
import pandas as pd

from app.core.pitch import compute_kinematics, PITCH_DIMS
from app.modules.video_intelligence.video_schemas import UnifiedTrackingRecord, EvidenceLevel


class VideoTrackingAdapter:
    """
    Transforms video-derived tracking records into TacticalGhost TrackingFrames.
    Preserves provenance metadata and computes smoothed kinematics.
    """

    @staticmethod
    def records_to_tracking_frames(
        records: List[UnifiedTrackingRecord],
        target_fps: float = 10.0
    ) -> List[Dict[str, Any]]:
        """
        Converts a flat list of UnifiedTrackingRecords into sequential TrackingFrames.
        """
        if not records:
            return []

        # Group records by frame_id / timestamp
        frame_dict: Dict[int, List[UnifiedTrackingRecord]] = {}
        for r in records:
            if r.frame_id not in frame_dict:
                frame_dict[r.frame_id] = []
            frame_dict[r.frame_id].append(r)

        sorted_frame_ids = sorted(frame_dict.keys())

        # Cumulative distance tracking
        last_positions: Dict[str, Tuple[float, float]] = {}
        cumulative_dist: Dict[str, float] = {}

        # First pass: build trajectory arrays per track_id to compute smoothed kinematics
        track_trajectories: Dict[str, List[Tuple[int, float, float]]] = {}
        for fid in sorted_frame_ids:
            for r in frame_dict[fid]:
                if r.x_pitch is not None and r.y_pitch is not None:
                    if r.track_id not in track_trajectories:
                        track_trajectories[r.track_id] = []
                    track_trajectories[r.track_id].append((fid, r.x_pitch, r.y_pitch))

        # Compute kinematics per track
        track_kinematics: Dict[str, Dict[int, Dict[str, float]]] = {}
        for trk_id, traj in track_trajectories.items():
            if len(traj) >= 2:
                xs = np.array([pt[1] for pt in traj], dtype=np.float64)
                ys = np.array([pt[2] for pt in traj], dtype=np.float64)
                vx, vy, spd, ax, ay, acc = compute_kinematics(xs, ys, fps=target_fps)
                track_kinematics[trk_id] = {}
                for idx, (f_num, _, _) in enumerate(traj):
                    track_kinematics[trk_id][f_num] = {
                        "vx": round(float(vx[idx]), 2),
                        "vy": round(float(vy[idx]), 2),
                        "speed": round(float(spd[idx]), 2),
                        "accel": round(float(acc[idx]), 2)
                    }

        # Second pass: Assemble TacticalGhost TrackingFrame objects
        tracking_frames = []

        for fid in sorted_frame_ids:
            f_records = frame_dict[fid]
            time_s = f_records[0].timestamp

            # Ball state
            ball_record = next((r for r in f_records if r.object_type == "ball"), None)
            ball_data = {
                "x": ball_record.x_pitch if ball_record and ball_record.x_pitch is not None else 52.5,
                "y": ball_record.y_pitch if ball_record and ball_record.y_pitch is not None else 34.0,
                "vx": 0.0,
                "vy": 0.0,
                "observation_type": ball_record.observation_type if ball_record else "MISSING"
            }

            home_players = []
            away_players = []

            for r in f_records:
                if r.object_type == "ball":
                    continue
                if r.x_pitch is None or r.y_pitch is None:
                    continue

                # Update cumulative distance
                pos = (r.x_pitch, r.y_pitch)
                if r.track_id in last_positions:
                    step_d = float(np.hypot(r.x_pitch - last_positions[r.track_id][0], r.y_pitch - last_positions[r.track_id][1]))
                    if step_d < 2.0:  # Filter impossible jumps
                        cumulative_dist[r.track_id] = cumulative_dist.get(r.track_id, 0.0) + step_d
                else:
                    cumulative_dist[r.track_id] = 0.0
                last_positions[r.track_id] = pos

                # Kinematics lookup
                kin = track_kinematics.get(r.track_id, {}).get(fid, {"vx": 0.0, "vy": 0.0, "speed": 0.0, "accel": 0.0})

                player_obj = {
                    "player_id": r.track_id,
                    "jersey_number": r.track_id.replace("T_", "").lstrip("0") or "1",
                    "team": r.team_id if r.team_id in ("Home", "Away") else "Home",
                    "x": r.x_pitch,
                    "y": r.y_pitch,
                    "vx": kin["vx"],
                    "vy": kin["vy"],
                    "speed": kin["speed"],
                    "acceleration": kin["accel"],
                    "cumulative_distance_m": round(cumulative_dist[r.track_id], 1),
                    "provenance": r.observation_type,
                    "calibration_confidence": r.calibration_confidence
                }

                if r.team_id == "Away":
                    away_players.append(player_obj)
                else:
                    home_players.append(player_obj)

            tracking_frames.append({
                "frame": fid,
                "time_s": time_s,
                "ball": ball_data,
                "home_players": home_players,
                "away_players": away_players,
                "data_source": "video_derived"
            })

        return tracking_frames
