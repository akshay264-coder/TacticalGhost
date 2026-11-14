export type VideoProcessingStage =
  | 'UPLOADED'
  | 'VALIDATING'
  | 'PREPROCESSING'
  | 'DETECTING'
  | 'TRACKING'
  | 'CALIBRATING'
  | 'ANALYZING'
  | 'COMPLETED'
  | 'FAILED';

export type CameraType = 'tactical' | 'broadcast' | 'auto';

export type ShotViewType =
  | 'FULL_PITCH_VIEW'
  | 'PARTIAL_PITCH_VIEW'
  | 'CLOSE_UP'
  | 'REPLAY'
  | 'UNCERTAIN_VIEW';

export interface VideoMetadata {
  video_id: string;
  filename: string;
  duration_s: number;
  fps: number;
  width: number;
  height: number;
  total_frames: number;
  codec: string;
  file_size_bytes: number;
  has_audio: boolean;
  is_variable_fps: boolean;
}

export interface BoundingBox {
  x_min: number;
  y_min: number;
  x_max: number;
  y_max: number;
  confidence: number;
}

export interface UnifiedTrackingRecord {
  match_id: string;
  video_id: string;
  frame_id: number;
  timestamp: number;
  track_id: string;
  team_id: string;
  object_type: string;
  x_pixel: number;
  y_pixel: number;
  x_pitch: number | null;
  y_pitch: number | null;
  vx: number;
  vy: number;
  speed: number;
  acceleration: number;
  detection_confidence: number;
  tracking_confidence: number;
  calibration_confidence: number;
  observation_type: string;
  camera_shot_id: string | null;
  data_source: string;
}

export interface BroadcastShotMetadata {
  shot_id: string;
  start_frame: number;
  end_frame: number;
  start_time_s: number;
  end_time_s: number;
  view_type: ShotViewType;
  visible_player_count: number;
  estimated_pitch_coverage_pct: number;
  calibration_quality: number;
  is_calibrated: boolean;
}

export interface PitchCalibrationData {
  is_valid: boolean;
  homography_matrix: number[][] | null;
  reprojection_error_m: number;
  detected_landmarks_count: number;
  is_manual_override: boolean;
  quality_score: number;
}

export interface TrackQualitySummary {
  total_tracks: number;
  average_track_duration_frames: number;
  missing_frame_ratio: number;
  id_switches: number;
  fragmentation_score: number;
  average_detection_confidence: number;
  team_classification_confidence: number;
}

export interface VideoJobStatus {
  job_id: string;
  filename: string;
  status: VideoProcessingStage;
  progress_pct: number;
  current_stage_description: string;
  processed_frames: number;
  total_frames: number;
  processing_fps: number;
  camera_type: CameraType;
  metadata?: VideoMetadata;
  error_message?: string;
  calibration?: PitchCalibrationData;
  quality?: TrackQualitySummary;
  shot_count: number;
  shots: BroadcastShotMetadata[];
}

export interface VideoProcessRequest {
  camera_type: CameraType;
  sampling_fps?: number;
  home_team_color?: string;
  away_team_color?: string;
  enable_ball_tracking: boolean;
  manual_calibration_points?: Array<{ x: number; y: number }>;
}

export interface VideoLinkedTacticalInsight {
  insight_id: string;
  title: string;
  tactical_theme: string;
  start_time_s: number;
  end_time_s: number;
  start_frame: number;
  end_frame: number;
  supporting_shot_id?: string;
  relevant_player_ids: string[];
  description: string;
  evidence_tier: string;
  key_metrics: Record<string, any>;
}
