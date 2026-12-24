import { GoalMistakeAnalysis, SequenceMeta, TrackingFrame } from './tactical';

export type YoloModelOption = 'yolov8n.pt' | 'yolov8s.pt';

export interface VideoTrackingQuality {
  pan_zoom_frames_stabilized: number;
  max_cumulative_shift_px: number;
  zoom_range: [number, number];
  ball_detected_frames: number;
  ball_roi_recovered_frames: number;
  ball_kalman_bridged_frames: number;
  ball_coverage_pct: number;
  calibration_warning?: string | null;
  tracks_stitched_count?: number;
  officials_filtered_count?: number;
}

export type VideoUploadStatus =
  | 'uploaded'
  | 'queued'
  | 'processing'
  | 'tracking'
  | 'projecting'
  | 'analyzing_mistakes'
  | 'ready'
  | 'failed';

export interface VideoUploadMeta {
  width: number;
  height: number;
  fps: number;
  sampled_fps?: number;
  total_frames: number;
  processed_frames?: number;
  duration_s: number;
  preview_frame_index?: number;
  preview_detections_count?: number;
  first_pitch_timestamp_s?: number | null;
}

export interface ClusterSampleBox {
  box_px: [number, number, number, number];
  box_norm: [number, number, number, number];
}

export interface JerseyCluster {
  cluster_id: 0 | 1 | number;
  hex_color: string;
  rgb: [number, number, number];
  lab_center: [number, number, number];
  sample_count: number;
  sample_boxes: ClusterSampleBox[];
}

export interface VideoCalibrationInfo {
  is_valid: boolean;
  is_fallback: boolean;
  homography_matrix: number[][] | null;
  reprojection_error_m: number | null;
  image_points: number[][];
  pitch_points: number[][];
  pitch_dimensions: { length: number; width: number };
}

export interface MultiGoalEntry {
  goal_number: number;
  label: string;
  child_job_id: string;
  sequence_id: string;
  clip_start_s: number;
  clip_end_s: number;
  goal_timestamp_s: number;
  home_defending_side?: 'left' | 'right' | null;
  status: VideoUploadStatus;
  one_line_story?: string | null;
  who_plain?: string | null;
  mistake_title_plain?: string | null;
  what_went_wrong?: string | null;
  why_opponent_scored?: string | null;
  simple_fix?: string | null;
  error?: string | null;
}

export interface MultiGoalItemPayload {
  label?: string;
  clip_start_s: number;
  clip_end_s: number;
  goal_timestamp_s: number;
  home_defending_side?: 'left' | 'right';
}

export interface AnalyzeMultiGoalsPayload {
  home_cluster_id: 0 | 1 | number;
  use_yolo?: boolean;
  yolo_model?: YoloModelOption;
  manual_corners?: CalibrationPointsPayload | null;
  goals: MultiGoalItemPayload[];
}

export interface VideoUploadJob {
  job_id: string;
  status: VideoUploadStatus;
  progress_pct: number;
  progress_message?: string | null;
  error: string | null;
  sequence_id: string;
  original_filename: string;
  title: string;
  video_meta: VideoUploadMeta | null;
  clusters: JerseyCluster[];
  home_cluster_id: number | null;
  home_lab_center?: [number, number, number] | null;
  away_lab_center?: [number, number, number] | null;
  analysis_run_id?: string | null;
  defending_team: 'Home' | 'Away';
  home_defending_side?: 'left' | 'right' | null;
  goal_timestamp_s?: number | null;
  clip_window?: { start_time_s: number; end_time_s: number } | null;
  calibration: VideoCalibrationInfo | null;
  manual_corners?: CalibrationPointsPayload | null;
  multi_goal_jobs?: MultiGoalEntry[] | null;
  is_multi_goal_child?: boolean;
  parent_job_id?: string | null;
  detector_backend: string | null;
  yolo_model?: YoloModelOption | string | null;
  tracking_quality?: VideoTrackingQuality | null;
  created_at: string;
  updated_at: string;
}

export interface CalibrationPointsPayload {
  image_points: number[][];
  pitch_points?: number[][];
}

export interface PreviewWindowPayload {
  start_time_s: number;
  end_time_s: number;
  preview_time_s?: number | null;
  use_yolo?: boolean;
  yolo_model?: YoloModelOption;
}

export interface ScanMomentsPayload {
  home_cluster_id: 0 | 1 | number;
  use_yolo?: boolean;
  yolo_model?: YoloModelOption;
}

export interface CandidateMoment {
  moment_id: string;
  start_time_s: number;
  end_time_s: number;
  suggested_goal_time_s: number;
  timestamp_range_label: string;
  inferred_home_defending_side: 'left' | 'right';
  pressure_score: number;
  label: string;
}

export interface ScanMomentsResponse {
  job_id: string;
  home_cluster_id: number;
  home_lab_center: [number, number, number];
  away_lab_center: [number, number, number];
  moments: CandidateMoment[];
  replay_filter_fallback?: boolean;
}

export interface AnalyzeVideoPayload {
  home_cluster_id: 0 | 1 | number;
  defending_team?: 'Home' | 'Away';
  home_defending_side?: 'left' | 'right';
  goal_timestamp_s?: number | null;
  start_time_s?: number | null;
  end_time_s?: number | null;
  calibration_points?: CalibrationPointsPayload | null;
  clear_manual_calibration?: boolean;
  sample_fps?: number;
  use_yolo?: boolean;
  yolo_model?: YoloModelOption;
  title?: string;
}

export interface VideoTrackingResult {
  sequence: SequenceMeta;
  tracking: {
    start_frame: number;
    end_frame: number;
    total_frames: number;
    fps: number;
    frames: TrackingFrame[];
  };
}

export interface VideoMistakesResult {
  sequence_id: string;
  match_id: string | null;
  title: string | null;
  analysis: GoalMistakeAnalysis;
}
