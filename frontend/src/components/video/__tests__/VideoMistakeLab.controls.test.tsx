import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { VideoMistakeLab } from '../VideoMistakeLab';

const mockDeleteVideoJob = vi.fn().mockResolvedValue({ deleted: true, job_id: 'job_abc' });

const readyJob = {
  job_id: 'job_abc',
  status: 'ready' as const,
  progress_pct: 100,
  error: null,
  sequence_id: 'vid_job_abc',
  original_filename: 'clip.mp4',
  title: 'Test Defensive Clip',
  video_meta: {
    width: 1280,
    height: 720,
    fps: 25,
    sampled_fps: 10,
    total_frames: 250,
    processed_frames: 100,
    duration_s: 10,
  },
  clusters: [
    {
      cluster_id: 0,
      hex_color: '#3b82f6',
      rgb: [59, 130, 246] as [number, number, number],
      lab_center: [140, 125, 90] as [number, number, number],
      sample_count: 5,
      sample_boxes: [],
    },
  ],
  home_cluster_id: 0,
  analysis_run_id: 'run_1',
  defending_team: 'Home' as const,
  home_defending_side: 'left' as const,
  goal_timestamp_s: 8,
  clip_window: { start_time_s: 0, end_time_s: 10 },
  calibration: null,
  detector_backend: 'opencv_chromatic',
  created_at: '2026-12-24T00:00:00Z',
  updated_at: '2026-12-24T00:00:00Z',
};

const uploadedJob = {
  ...readyJob,
  status: 'uploaded' as const,
  progress_pct: 0,
};

const mockTracking = {
  sequence: {
    sequence_id: 'vid_job_abc',
    title: 'Test Defensive Clip',
    match_id: 'video_job_abc',
    period: 1,
    start_frame: 0,
    end_frame: 20,
    start_time_s: 0,
    end_time_s: 2,
    duration_s: 2,
    attacking_team: 'Away' as const,
    defending_team: 'Home' as const,
    key_events: [],
    tactical_theme: 'Test',
    decision_frames: [10],
  },
  tracking: {
    start_frame: 0,
    end_frame: 20,
    total_frames: 3,
    fps: 10,
    frames: [
      { frame: 0, time_s: 0.0, ball: { x: 20, y: 34, vx: 0, vy: 0 }, home_players: [], away_players: [] },
      { frame: 10, time_s: 1.0, ball: { x: 18, y: 34, vx: 0, vy: 0 }, home_players: [], away_players: [] },
      { frame: 20, time_s: 2.0, ball: { x: 14, y: 34, vx: 0, vy: 0 }, home_players: [], away_players: [] },
    ],
  },
};

const mockAnalysis = {
  defending_team: 'Home' as const,
  attacking_team: 'Away' as const,
  defending_goal_x: 0,
  goal_x_inferred: false,
  goal_frame: 20,
  goal_time_s: 2.0,
  goal_timestamp_label: '00:02.0',
  shot_event: null,
  assist_event: null,
  scorer_id: null,
  assister_id: null,
  goalkeeper_id: null,
  frame_range: { start: 0, end: 20 },
  total_frames: 3,
  frames_analyzed: 3,
  data_quality: { ball_coverage_pct: 100, min_defenders: 4, max_defenders: 4, status: 'OK' },
  mistakes: [],
  primary_mistake: null,
  max_counterfactual_reduction_pct: 0,
  simple_summary: {
    headline: 'Well-defended move — beaten by a high-quality finish',
    threat_verdict: 'Low Chance (10%) → Good Chance (25%)',
    story_chapters: [
      { step: 1, time_label: '00:00', time_s: 0.0, frame: 0, title: '1. Before the Mistake', body: 'Compact block.', highlight_mistake_type: null, highlight_player_id: null },
      { step: 2, time_label: '00:01', time_s: 1.0, frame: 10, title: '2. The Key Mistake', body: 'No threshold error.', highlight_mistake_type: null, highlight_player_id: null },
    ],
    key_takeaways: [{ label: 'Defensive Assessment', text: 'No major defensive error.' }],
  },
  defensive_accountability: [],
  timeline: [],
  summary: 'Summary',
  limitations: [],
};

const mockListVideoJobs = vi.fn();
const mockGetVideoJob = vi.fn();
const mockFetchTracking = vi.fn();
const mockFetchMistakes = vi.fn();

vi.mock('../../../services/videoUploadsApi', () => ({
  listVideoJobs: () => mockListVideoJobs(),
  deleteVideoJob: (jobId: string) => mockDeleteVideoJob(jobId),
  getVideoJob: (jobId: string) => mockGetVideoJob(jobId),
  getVideoPreviewUrl: (jobId: string) => `/api/video-uploads/jobs/${jobId}/preview`,
  getVideoSourceUrl: (jobId: string) => `/api/video-uploads/jobs/${jobId}/source`,
  uploadVideoClip: vi.fn(),
  loadDemoClip: vi.fn(),
  refreshPreviewWindow: vi.fn(),
  scanVideoMoments: vi.fn(),
  analyzeVideoJob: vi.fn(),
}));

vi.mock('../../../services/api', () => ({
  fetchSequenceTracking: (...args: unknown[]) => mockFetchTracking(...args),
  fetchGoalMistakes: (...args: unknown[]) => mockFetchMistakes(...args),
}));

vi.mock('../../../services/reportingApi', () => ({
  generateTacticalReport: vi.fn(),
  getReportPdfUrl: (id: string) => `/api/reports/${id}/pdf`,
}));

describe('VideoMistakeLab analyst controls & delete confirmation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetVideoJob.mockResolvedValue(readyJob);
    mockFetchTracking.mockResolvedValue(mockTracking);
    mockFetchMistakes.mockResolvedValue({
      sequence_id: 'vid_job_abc',
      match_id: 'video_job_abc',
      title: 'Test Defensive Clip',
      analysis: mockAnalysis,
    });
    HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
    HTMLMediaElement.prototype.pause = vi.fn();
  });

  it('requires inline Confirm click before deleting a saved clip', async () => {
    mockListVideoJobs.mockResolvedValue([uploadedJob]);
    render(<VideoMistakeLab onOpenInMatchIntelligence={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('Test Defensive Clip')).toBeInTheDocument();
    });

    const delBtn = screen.getByTitle('Delete clip');
    fireEvent.click(delBtn);

    // First click MUST NOT call deleteVideoJob
    expect(mockDeleteVideoJob).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /Confirm/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Cancel/i })).toBeInTheDocument();

    // Cancel aborts deletion cleanly
    fireEvent.click(screen.getByRole('button', { name: /Cancel/i }));
    expect(mockDeleteVideoJob).not.toHaveBeenCalled();

    // Clicking trash again then Confirm executes deletion
    fireEvent.click(screen.getByTitle('Delete clip'));
    fireEvent.click(screen.getByRole('button', { name: /Confirm/i }));

    await waitFor(() => {
      expect(mockDeleteVideoJob).toHaveBeenCalledWith('job_abc');
    });
  });

  it('updates video playbackRate on speed pills and handles keyboard shortcuts outside inputs', async () => {
    mockListVideoJobs.mockResolvedValue([readyJob]);
    const { container } = render(<VideoMistakeLab onOpenInMatchIntelligence={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('Test Defensive Clip')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Load/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: '0.25x' })).toBeInTheDocument();
    });

    const videoEl = container.querySelector('video') as HTMLVideoElement;
    expect(videoEl).toBeTruthy();
    Object.defineProperty(videoEl, 'paused', { configurable: true, get: () => true });
    Object.defineProperty(videoEl, 'duration', { configurable: true, get: () => 10 });

    // Speed pills update playbackRate
    fireEvent.click(screen.getByRole('button', { name: '0.25x' }));
    expect(videoEl.playbackRate).toBe(0.25);

    fireEvent.click(screen.getByRole('button', { name: '0.5x' }));
    expect(videoEl.playbackRate).toBe(0.5);

    fireEvent.click(screen.getByRole('button', { name: '1x' }));
    expect(videoEl.playbackRate).toBe(1);

    // Space triggers play when focus is NOT in an input
    fireEvent.keyDown(window, { code: 'Space' });
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);

    // ArrowRight pauses and steps forward
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();

    // Key '1' jumps to chapter 01
    fireEvent.keyDown(window, { key: '1' });
    expect(screen.getByText('Setup')).toBeInTheDocument();

    // Shortcut inside an input element must be ignored
    const tempInput = document.createElement('input');
    document.body.appendChild(tempInput);
    try {
      (HTMLMediaElement.prototype.play as ReturnType<typeof vi.fn>).mockClear();
      fireEvent.keyDown(tempInput, { code: 'Space' });
      expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    } finally {
      tempInput.remove();
    }
  });
});
