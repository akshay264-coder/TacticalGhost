"""
Central Video Intelligence Pipeline Orchestrator.
Coordinates video ingestion, player detection, multi-object tracking, team classification,
ball localization, pitch calibration, coordinate mapping, and tactical analysis.
"""

import json
import threading
import time
from pathlib import Path
from typing import Dict, List, Any, Optional

from app.modules.video_intelligence.video_config import VIDEO_CONFIG
from app.modules.video_intelligence.video_schemas import (
    VideoJobStatus,
    VideoProcessingStage,
    VideoMetadata,
    VideoProcessRequest,
    UnifiedTrackingRecord,
    TrackQualitySummary,
    PitchCalibrationData,
    CameraType,
    EvidenceLevel,
)
from app.modules.video_intelligence.ingestion.job_manager import JOB_MANAGER
from app.modules.video_intelligence.ingestion.video_metadata import extract_video_metadata
from app.modules.video_intelligence.ingestion.video_validator import validate_video_file
from app.modules.video_intelligence.ingestion.frame_sampler import FrameSampler
from app.modules.video_intelligence.detection.player_detector import PlayerDetector
from app.modules.video_intelligence.tracking.multi_object_tracker import MultiObjectTracker
from app.modules.video_intelligence.team_classification.team_classifier import TeamClassifier
from app.modules.video_intelligence.ball_tracking.ball_tracker import BallTracker
from app.modules.video_intelligence.camera_analysis.shot_detector import BroadcastShotDetector
from app.modules.video_intelligence.pitch_calibration.homography_calibrator import HomographyCalibrator
from app.modules.video_intelligence.coordinate_mapping.pitch_projector import PitchProjector
from app.modules.video_intelligence.tracking_export.tracking_adapter import VideoTrackingAdapter
from app.modules.video_intelligence.video_tactical_linker import VideoTacticalLinker


class VideoIntelligencePipeline:
    """
    Executes the complete video-to-tactical intelligence workflow.
    Operates asynchronously to keep API responsiveness intact.
    """

    def __init__(self, job_manager=JOB_MANAGER):
        self.job_manager = job_manager

    def start_processing(
        self,
        job_id: str,
        video_path: Path,
        request: VideoProcessRequest
    ) -> bool:
        """Launches video processing in an asynchronous background daemon thread."""
        job = self.job_manager.get_job(job_id)
        if not job:
            return False

        worker = threading.Thread(
            target=self._run_pipeline,
            args=(job_id, video_path, request),
            daemon=True
        )
        worker.start()
        return True

    def _run_pipeline(
        self,
        job_id: str,
        video_path: Path,
        request: VideoProcessRequest
    ):
        start_wall_time = time.time()
        try:
            # 1. VALIDATING STAGE
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.VALIDATING,
                description="Validating video container integrity and format...",
                progress_pct=5.0
            )
            is_valid, err_msg = validate_video_file(video_path)
            if not is_valid:
                self.job_manager.update_job_stage(
                    job_id,
                    stage=VideoProcessingStage.FAILED,
                    description="Validation failed.",
                    error_message=err_msg
                )
                return

            metadata = extract_video_metadata(video_path, job_id)
            self.job_manager.attach_metadata(job_id, metadata)

            # 2. PREPROCESSING STAGE
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.PREPROCESSING,
                description=f"Configuring frame sampler at {request.sampling_fps or 10.0} FPS...",
                progress_pct=15.0
            )
            sampler = FrameSampler(video_path, metadata, target_fps=request.sampling_fps)

            # 3. INITIALIZE VISION MODULES
            detector = PlayerDetector()
            tracker = MultiObjectTracker()
            team_classifier = TeamClassifier(
                home_color_hex=request.home_team_color or "#DC2626",
                away_color_hex=request.away_team_color or "#2563EB"
            )
            ball_tracker = BallTracker()
            shot_detector = BroadcastShotDetector()
            calibrator = HomographyCalibrator()
            calibration_data = calibrator.calibrate_tactical_view_default(metadata.width, metadata.height)
            projector = PitchProjector(calibration_data.homography_matrix)

            # 4. DETECTING & TRACKING LOOP
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.DETECTING,
                description="Executing computer vision detection and multi-object tracking...",
                progress_pct=25.0
            )

            all_tracking_records: List[UnifiedTrackingRecord] = []
            sampled_frames_count = 0
            # Estimate total sampled frames
            estimated_sampled_frames = max(1, int(metadata.total_frames / max(1, sampler.step)))

            frame_generator = sampler.sample_frames()

            for f_idx, t_s, frame_bgr in frame_generator:
                sampled_frames_count += 1

                # Player Detections
                detections = detector.detect_frame(frame_bgr, f_idx, t_s)

                # Shot Boundary Analysis
                shot_detector.analyze_frame(frame_bgr, f_idx, t_s, len(detections))

                # Multi-Object Tracking Association
                track_outputs = tracker.update_frame(detections, f_idx, t_s, dt=1.0 / (request.sampling_fps or 10.0))

                # Team Classification & Coordinate Mapping per player
                for trk, det, obs_type in track_outputs:
                    torso_color = None
                    if det is not None:
                        torso_color = team_classifier.extract_torso_color(
                            frame_bgr,
                            det.bbox.x_min, det.bbox.y_min,
                            det.bbox.x_max, det.bbox.y_max
                        )

                    team_id, team_conf = team_classifier.classify_track(
                        trk.track_id,
                        trk.class_name,
                        torso_color
                    )

                    curr_foot_x = det.foot_x_pixel if det else trk.last_foot_x
                    curr_foot_y = det.foot_y_pixel if det else trk.last_foot_y
                    det_conf = det.detection_confidence if det else 0.50

                    # Map foot-point to pitch plane
                    x_pitch, y_pitch, cal_conf = projector.project_point(curr_foot_x, curr_foot_y)

                    rec = UnifiedTrackingRecord(
                        match_id=job_id,
                        video_id=job_id,
                        frame_id=f_idx,
                        timestamp=t_s,
                        track_id=trk.track_id,
                        team_id=team_id,
                        object_type=trk.class_name,
                        x_pixel=round(curr_foot_x, 1),
                        y_pixel=round(curr_foot_y, 1),
                        x_pitch=x_pitch,
                        y_pitch=y_pitch,
                        detection_confidence=det_conf,
                        tracking_confidence=round(team_conf, 2),
                        calibration_confidence=cal_conf,
                        observation_type=obs_type,
                        camera_shot_id="shot_01",
                        data_source="video_derived"
                    )
                    all_tracking_records.append(rec)

                # Ball Detection & Localization
                if request.enable_ball_tracking:
                    ball_res = ball_tracker.process_frame(frame_bgr, f_idx, t_s)
                    if ball_res is not None:
                        bx_pitch, by_pitch, b_cal_conf = projector.project_point(ball_res["x_pixel"], ball_res["y_pixel"])
                        all_tracking_records.append(UnifiedTrackingRecord(
                            match_id=job_id,
                            video_id=job_id,
                            frame_id=f_idx,
                            timestamp=t_s,
                            track_id="Ball",
                            team_id="Ball",
                            object_type="ball",
                            x_pixel=ball_res["x_pixel"],
                            y_pixel=ball_res["y_pixel"],
                            x_pitch=bx_pitch,
                            y_pitch=by_pitch,
                            detection_confidence=ball_res["confidence"],
                            tracking_confidence=0.85,
                            calibration_confidence=b_cal_conf,
                            observation_type=ball_res["observation_type"],
                            camera_shot_id="shot_01",
                            data_source="video_derived"
                        ))

                # Periodic progress update
                if sampled_frames_count % 15 == 0:
                    pct = 25.0 + (min(1.0, sampled_frames_count / float(estimated_sampled_frames)) * 45.0)
                    elapsed = max(0.1, time.time() - start_wall_time)
                    proc_fps = round(sampled_frames_count / elapsed, 1)
                    self.job_manager.update_job_stage(
                        job_id,
                        stage=VideoProcessingStage.TRACKING,
                        description=f"Tracking players ({sampled_frames_count}/{estimated_sampled_frames} frames)...",
                        progress_pct=round(pct, 1),
                        processed_frames=sampled_frames_count,
                        total_frames=estimated_sampled_frames,
                        processing_fps=proc_fps
                    )

            # Finalize any trailing broadcast shot
            shot_detector.analyze_frame(frame_bgr, f_idx, t_s, 0, is_last_frame=True)

            # 5. CALIBRATION & QUALITY CONTROL STAGE
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.CALIBRATING,
                description="Validating pitch calibration and track quality metrics...",
                progress_pct=75.0
            )
            quality_raw = tracker.get_quality_summary()
            quality_summary = TrackQualitySummary(**quality_raw)

            # 6. ANALYZING STAGE (TACTICAL ENGINES INTEGRATION)
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.ANALYZING,
                description="Feeding video tracking into TacticalGhost pitch control & space creation...",
                progress_pct=85.0
            )

            # Adapt unified records to TacticalGhost TrackingFrames
            tracking_frames = VideoTrackingAdapter.records_to_tracking_frames(
                all_tracking_records,
                target_fps=request.sampling_fps or 10.0
            )

            # Extract video-linked tactical insights
            tactical_insights = VideoTacticalLinker.extract_insights(
                tracking_frames,
                video_id=job_id,
                shot_metadata=shot_detector.shots
            )

            # 7. PERSIST ARTIFACTS
            self._save_job_artifacts(job_id, all_tracking_records, tracking_frames, tactical_insights)

            # Update job record with completed status and summaries
            job = self.job_manager.get_job(job_id)
            if job:
                job.status = VideoProcessingStage.COMPLETED
                job.current_stage_description = "Video intelligence processing complete."
                job.progress_pct = 100.0
                job.processed_frames = sampled_frames_count
                job.total_frames = sampled_frames_count
                elapsed = max(0.1, time.time() - start_wall_time)
                job.processing_fps = round(sampled_frames_count / elapsed, 1)
                job.calibration = calibration_data
                job.quality = quality_summary
                job.shot_count = len(shot_detector.shots)
                job.shots = shot_detector.shots
                self.job_manager._save_job_to_disk(job)

        except Exception as e:
            import traceback
            traceback.print_exc()
            self.job_manager.update_job_stage(
                job_id,
                stage=VideoProcessingStage.FAILED,
                description="Processing encountered a fatal error.",
                error_message=str(e)
            )

    def _save_job_artifacts(
        self,
        job_id: str,
        records: List[UnifiedTrackingRecord],
        frames: List[Dict[str, Any]],
        insights: List[Any]
    ):
        """Saves tracking and analytics artifacts for the job."""
        jobs_dir = self.job_manager.jobs_dir
        
        # 1. Save unified tracking records
        tracks_file = jobs_dir / f"{job_id}_tracks.json"
        with open(tracks_file, "w", encoding="utf-8") as f:
            json.dump([r.model_dump() for r in records], f)

        # 2. Save adapted TacticalGhost frames
        frames_file = jobs_dir / f"{job_id}_frames.json"
        with open(frames_file, "w", encoding="utf-8") as f:
            json.dump(frames, f)

        # 3. Save tactical insights
        insights_file = jobs_dir / f"{job_id}_insights.json"
        with open(insights_file, "w", encoding="utf-8") as f:
            json.dump([i.model_dump() for i in insights], f, indent=2)


# Global Pipeline Singleton
VIDEO_PIPELINE = VideoIntelligencePipeline()
