import {
  AnalyzeMultiGoalsPayload,
  AnalyzeVideoPayload,
  PreviewWindowPayload,
  ScanMomentsPayload,
  ScanMomentsResponse,
  VideoUploadJob,
  YoloModelOption,
} from '../types/videoUploads';

import { apiUrl } from './apiBase';

const BASE_URL = apiUrl('/api/video-uploads');

export function getVideoPreviewUrl(jobId: string): string {
  return `${BASE_URL}/jobs/${encodeURIComponent(jobId)}/preview`;
}

export function getVideoSourceUrl(jobId: string): string {
  return `${BASE_URL}/jobs/${encodeURIComponent(jobId)}/source`;
}

export async function uploadVideoClip(
  file: File,
  options?: { title?: string; useYolo?: boolean; yoloModel?: YoloModelOption }
): Promise<VideoUploadJob> {
  const form = new FormData();
  form.append('file', file);
  if (options?.title) {
    form.append('title', options.title);
  }
  if (options?.useYolo !== undefined) {
    form.append('use_yolo', String(options.useYolo));
  }
  if (options?.yoloModel) {
    form.append('yolo_model', options.yoloModel);
  }

  const res = await fetch(`${BASE_URL}/upload`, {
    method: 'POST',
    body: form,
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Upload failed');
    let msg = `Failed to upload video (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function listVideoJobs(): Promise<VideoUploadJob[]> {
  const res = await fetch(`${BASE_URL}/jobs`);
  if (!res.ok) throw new Error('Failed to load uploaded video jobs');
  return res.json();
}

export async function getVideoJob(jobId: string): Promise<VideoUploadJob> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}`);
  if (!res.ok) throw new Error(`Failed to fetch video job ${jobId}`);
  return res.json();
}

export async function refreshPreviewWindow(
  jobId: string,
  payload: PreviewWindowPayload
): Promise<VideoUploadJob> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}/preview-window`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Preview refresh failed');
    let msg = `Failed to detect teams on selected window (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function scanVideoMoments(
  jobId: string,
  payload: ScanMomentsPayload
): Promise<ScanMomentsResponse> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}/scan-moments`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Moment scan failed');
    let msg = `Failed to scan moments (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function analyzeVideoJob(
  jobId: string,
  payload: AnalyzeVideoPayload
): Promise<VideoUploadJob> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}/analyze`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Analyze request failed');
    let msg = `Failed to start analysis (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function analyzeMultiGoals(
  jobId: string,
  payload: AnalyzeMultiGoalsPayload
): Promise<VideoUploadJob> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}/analyze-multi-goals`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Multi-goal analysis request failed');
    let msg = `Failed to start multi-goal analysis (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function deleteVideoJob(jobId: string): Promise<{ deleted: boolean; job_id: string }> {
  const res = await fetch(`${BASE_URL}/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error(`Failed to delete video job ${jobId}`);
  return res.json();
}

export async function loadDemoClip(): Promise<VideoUploadJob> {
  const res = await fetch(`${BASE_URL}/demo-clip`, { method: 'POST' });
  if (!res.ok) {
    const errText = await res.text().catch(() => 'Demo clip failed');
    let msg = `Failed to load built-in demo clip (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed?.detail) msg = parsed.detail;
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return res.json();
}
