import {
  VideoJobStatus,
  VideoProcessRequest,
  PitchCalibrationData,
  BroadcastShotMetadata,
  VideoLinkedTacticalInsight,
  TrackQualitySummary
} from '../types/video';

import { apiUrl } from './apiBase';

const API_BASE = apiUrl('/api/video-intelligence');

export async function uploadVideoFile(file: File): Promise<VideoJobStatus> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await fetch(`${API_BASE}/upload`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(errorData.detail || `Upload failed (${response.status})`);
  }

  return response.json();
}

export async function fetchVideoJobs(): Promise<VideoJobStatus[]> {
  const response = await fetch(`${API_BASE}/jobs`);
  if (!response.ok) {
    throw new Error(`Failed to fetch video jobs (${response.status})`);
  }
  return response.json();
}

export async function fetchJobDetails(jobId: string): Promise<VideoJobStatus> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch job details (${response.status})`);
  }
  return response.json();
}

export async function fetchJobStatus(jobId: string): Promise<{
  job_id: string;
  status: string;
  progress_pct: number;
  stage_description: string;
  processed_frames: number;
  total_frames: number;
  processing_fps: number;
  error_message?: string;
}> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/status`);
  if (!response.ok) {
    throw new Error(`Failed to fetch job status (${response.status})`);
  }
  return response.json();
}

export async function startVideoProcessing(
  jobId: string,
  request: VideoProcessRequest
): Promise<VideoJobStatus> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/process`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(errorData.detail || `Processing start failed (${response.status})`);
  }

  return response.json();
}

export async function fetchJobShots(jobId: string): Promise<BroadcastShotMetadata[]> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/shots`);
  if (!response.ok) {
    throw new Error(`Failed to fetch shots (${response.status})`);
  }
  return response.json();
}

export async function fetchJobTracks(
  jobId: string,
  format: 'frames' | 'records' = 'frames'
): Promise<any[]> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/tracks?format=${format}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch tracks (${response.status})`);
  }
  return response.json();
}

export async function fetchJobQuality(jobId: string): Promise<TrackQualitySummary | null> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/quality`);
  if (!response.ok) {
    throw new Error(`Failed to fetch quality summary (${response.status})`);
  }
  return response.json();
}

export async function fetchJobAnalytics(jobId: string): Promise<VideoLinkedTacticalInsight[]> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/analytics`);
  if (!response.ok) {
    throw new Error(`Failed to fetch analytics (${response.status})`);
  }
  return response.json();
}

export async function calibratePitchPoints(
  jobId: string,
  pixelPoints: Array<[number, number]>,
  pitchPointsM: Array<[number, number]>
): Promise<PitchCalibrationData> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}/calibrate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      pixel_points: pixelPoints,
      pitch_points_m: pitchPointsM,
    }),
  });

  if (!response.ok) {
    throw new Error(`Calibration failed (${response.status})`);
  }
  return response.json();
}

export async function deleteVideoJob(jobId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/jobs/${jobId}`, {
    method: 'DELETE',
  });
  if (!response.ok) {
    throw new Error(`Failed to delete job (${response.status})`);
  }
}
