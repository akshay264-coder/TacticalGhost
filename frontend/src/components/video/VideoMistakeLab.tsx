import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import {
  UploadCloud,
  Video,
  Trash2,
  Loader2,
  AlertCircle,
  CheckCircle2,
  Crosshair,
  RotateCcw,
  ArrowRight,
  Flag,
  Play,
  SlidersHorizontal,
  FileDown,
  Search,
  ChevronDown,
  Plus,
  Sparkles,
} from 'lucide-react';
import {
  GoalMistakeAnalysis,
  GoalMistakeItem,
  TrackingFrame,
  VisualizationLayersConfig,
} from '../../types/tactical';
import { CandidateMoment, VideoUploadJob, VideoUploadStatus, YoloModelOption } from '../../types/videoUploads';
import {
  analyzeMultiGoals,
  analyzeVideoJob,
  deleteVideoJob,
  getVideoJob,
  getVideoPreviewUrl,
  getVideoSourceUrl,
  listVideoJobs,
  loadDemoClip,
  refreshPreviewWindow,
  scanVideoMoments,
  uploadVideoClip,
} from '../../services/videoUploadsApi';
import { fetchGoalMistakes, fetchSequenceTracking } from '../../services/api';
import { generateTacticalReport, getReportPdfUrl } from '../../services/reportingApi';
import { TacticalPitch } from '../pitch/TacticalPitch';
import { GoalMistakesPanel, formatMatchTime } from '../modules/GoalMistakesPanel';
import { ActionToast, ToastNotice } from '../common/ActionToast';

interface VideoMistakeLabProps {
  onOpenInMatchIntelligence: (sequenceId: string) => void;
  onAnalyticsMutated?: () => void;
  yoloEnabled?: boolean;
}

const PROCESSING_STATUSES: VideoUploadStatus[] = [
  'queued',
  'processing',
  'tracking',
  'projecting',
  'analyzing_mistakes',
];

const PIPELINE_STAGES: Array<{ key: VideoUploadStatus; label: string }> = [
  { key: 'queued', label: 'Queued' },
  { key: 'tracking', label: 'Tracking Players' },
  { key: 'projecting', label: 'Pitch Projection' },
  { key: 'analyzing_mistakes', label: 'Mistake Analysis' },
  { key: 'ready', label: 'Ready' },
];

const PITCH_PRESETS: Record<string, { label: string; points: number[][] }> = {
  full_pitch: {
    label: 'Full Pitch (105 × 68m)',
    points: [
      [0, 68],
      [105, 68],
      [105, 0],
      [0, 0],
    ],
  },
  left_half: {
    label: 'Left Half (0–52.5m)',
    points: [
      [0, 68],
      [52.5, 68],
      [52.5, 0],
      [0, 0],
    ],
  },
  right_half: {
    label: 'Right Half (52.5–105m)',
    points: [
      [52.5, 68],
      [105, 68],
      [105, 0],
      [52.5, 0],
    ],
  },
  left_box: {
    label: 'Left Penalty Box',
    points: [
      [0, 54.16],
      [16.5, 54.16],
      [16.5, 13.84],
      [0, 13.84],
    ],
  },
  right_box: {
    label: 'Right Penalty Box',
    points: [
      [88.5, 54.16],
      [105, 54.16],
      [105, 13.84],
      [88.5, 13.84],
    ],
  },
};

const labPitchConfig: VisualizationLayersConfig = {
  showPitchControl: false,
  pitchControlOpacity: 0.5,
  pitchControlMode: 'dual',
  showPlayerTrails: false,
  trailLength: 8,
  trailTarget: 'selected',
  showVelocityArrows: false,
  showAccelerationBadges: false,
  showPassingLanes: false,
  passingLaneFilter: 'all',
  showDefensiveBlock: false,
  defendingTeam: 'Home',
  showDefensiveLineHeight: false,
  showInterLineGaps: false,
  showCoverShadows: false,
  showPressingVectors: false,
  showTimeThresholds: false,
  showRuns: false,
  showVacatedSpace: false,
  showDecisions: false,
  showTacticalZones: false,
};

function statusBadgeStyle(status: VideoUploadStatus): string {
  if (status === 'ready') return 'bg-emerald-50 text-emerald-700 border-emerald-200';
  if (status === 'failed') return 'bg-red-50 text-red-700 border-red-200';
  if (PROCESSING_STATUSES.includes(status)) return 'bg-[#FEF3E8] text-[#C8640C] border-[#FCD8B3]';
  return 'bg-[#FAF7F2] text-[#525252] border-[#E5E0D8]';
}

function findNearestFrameIndex(frames: TrackingFrame[], timeS: number): number {
  if (!frames.length) return 0;
  let bestIdx = 0;
  let bestDiff = Math.abs(frames[0].time_s - timeS);
  for (let i = 1; i < frames.length; i++) {
    const diff = Math.abs(frames[i].time_s - timeS);
    if (diff < bestDiff) {
      bestDiff = diff;
      bestIdx = i;
    }
  }
  return bestIdx;
}

export const VideoMistakeLab: React.FC<VideoMistakeLabProps> = ({
  onOpenInMatchIntelligence,
  onAnalyticsMutated,
  yoloEnabled = true,
}) => {
  // Saved jobs state
  const [jobs, setJobs] = useState<VideoUploadJob[]>([]);
  const [jobsLoading, setJobsLoading] = useState<boolean>(true);
  const [activeJob, setActiveJob] = useState<VideoUploadJob | null>(null);
  const [forceConfigView, setForceConfigView] = useState<boolean>(false);

  // Upload state
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  const [loadingDemo, setLoadingDemo] = useState<boolean>(false);
  const [uploadTitle, setUploadTitle] = useState<string>('');
  const [useYolo, setUseYolo] = useState<boolean>(yoloEnabled);
  const [yoloModel, setYoloModel] = useState<YoloModelOption>('yolov8n.pt');
  const [playbackRate, setPlaybackRate] = useState<0.25 | 0.5 | 1>(1);
  const [pendingDeleteJobId, setPendingDeleteJobId] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastNotice | null>(null);
  const showToast = useCallback((kind: 'success' | 'error', message: string) => {
    setToast({ id: Date.now() + Math.random(), kind, message });
  }, []);

  useEffect(() => {
    if (!yoloEnabled) {
      setUseYolo(false);
    }
  }, [yoloEnabled]);

  useEffect(() => {
    if (!pendingDeleteJobId) return;
    const clear = () => setPendingDeleteJobId(null);
    window.addEventListener('click', clear);
    return () => window.removeEventListener('click', clear);
  }, [pendingDeleteJobId]);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Stage 2: Team selection & calibration state
  const [homeClusterId, setHomeClusterId] = useState<0 | 1>(0);
  const [homeDefendingSide, setHomeDefendingSide] = useState<'left' | 'right'>('left');
  const [goalTimestampS, setGoalTimestampS] = useState<number | null>(null);
  const [clipStartS, setClipStartS] = useState<number>(0);
  const [clipEndS, setClipEndS] = useState<number>(25);
  const [previewVersion, setPreviewVersion] = useState<number>(0);
  const [refreshingPreview, setRefreshingPreview] = useState<boolean>(false);
  const [autoCalibration, setAutoCalibration] = useState<boolean>(true);
  const [pitchPresetKey, setPitchPresetKey] = useState<string>('full_pitch');
  const [calCornersNorm, setCalCornersNorm] = useState<Array<[number, number]>>([]);
  const [startingAnalysis, setStartingAnalysis] = useState<boolean>(false);
  const [expectedRunId, setExpectedRunId] = useState<string | null>(null);
  const [scannedMoments, setScannedMoments] = useState<CandidateMoment[]>([]);
  const [scanningMoments, setScanningMoments] = useState<boolean>(false);
  const [scanMessage, setScanMessage] = useState<string | null>(null);
  // Phase 15: Multi-Goal Conceded queue (Step 2) & active goal tab (Step 3: 'summary' or goal_number)
  const [queuedGoals, setQueuedGoals] = useState<Array<{
    id: string;
    label: string;
    clip_start_s: number;
    clip_end_s: number;
    goal_timestamp_s: number;
    home_defending_side: 'left' | 'right';
  }>>([]);
  const [activeMultiGoalView, setActiveMultiGoalView] = useState<'summary' | number>('summary');
  const miniVideoRef = useRef<HTMLVideoElement | null>(null);
  const previewContainerRef = useRef<HTMLDivElement | null>(null);

  // Stage 3: Split-screen mistake analysis state (strictly locked to Home Team)
  const [trackingFrames, setTrackingFrames] = useState<TrackingFrame[]>([]);
  const [mistakesAnalysis, setMistakesAnalysis] = useState<GoalMistakeAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState<boolean>(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const defendingTeam: 'Home' = 'Home';
  const [currentFrameIndex, setCurrentFrameIndex] = useState<number>(0);
  const [videoTimeS, setVideoTimeS] = useState<number>(0);
  const [showPitchGuides, setShowPitchGuides] = useState<boolean>(false);
  const [activeMistake, setActiveMistake] = useState<GoalMistakeItem | null>(null);
  const [activeChapterStep, setActiveChapterStep] = useState<number | null>(null);
  const [selectedPlayerId, setSelectedPlayerId] = useState<string | null>(null);
  const [exportingPdf, setExportingPdf] = useState<boolean>(false);
  const [exportDone, setExportDone] = useState<boolean>(false);
  const [showClipsDrawer, setShowClipsDrawer] = useState<boolean>(false);
  const [videoRenderBox, setVideoRenderBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const mainVideoRef = useRef<HTMLVideoElement | null>(null);
  const exportTimerRef = useRef<number | null>(null);
  const seekTimerRef = useRef<number | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const lastSyncFrameRef = useRef<number>(-1);
  const lastSyncTimeRef = useRef<number>(-1);
  const [clearManualCalibration, setClearManualCalibration] = useState<boolean>(false);

  const stopVideoRaf = useCallback(() => {
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      if (exportTimerRef.current !== null) {
        window.clearTimeout(exportTimerRef.current);
      }
      if (seekTimerRef.current !== null) {
        window.clearTimeout(seekTimerRef.current);
      }
      stopVideoRaf();
    };
  }, [stopVideoRaf]);

  // Load saved jobs
  const refreshJobs = useCallback(async () => {
    try {
      const list = await listVideoJobs();
      setJobs(list);
    } catch (err) {
      console.error('Failed to list video jobs:', err);
    } finally {
      setJobsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshJobs();
  }, [refreshJobs]);

  // Sync Stage 2 defaults when active job changes
  const selectJob = useCallback((job: VideoUploadJob, openConfig = false) => {
    setGlobalError(null);
    setActiveJob(job);
    setForceConfigView(openConfig);
    setHomeClusterId(job.home_cluster_id === 1 ? 1 : 0);
    if (job.yolo_model === 'yolov8s.pt' || job.yolo_model === 'yolov8n.pt') {
      setYoloModel(job.yolo_model);
    }
    setHomeDefendingSide(job.home_defending_side === 'right' ? 'right' : 'left');
    setGoalTimestampS(job.goal_timestamp_s ?? null);
    const dur = job.video_meta?.duration_s ?? 25;
    const defaultStart = job.clip_window?.start_time_s ?? job.video_meta?.first_pitch_timestamp_s ?? 0;
    const defaultEnd =
      job.clip_window?.end_time_s ?? (dur > 45 ? Math.min(dur, defaultStart + 25) : Math.max(1, dur));
    setClipStartS(defaultStart);
    setClipEndS(defaultEnd);
    setPreviewVersion(Date.now());
    // Phase 12: Hydrate persisted manual 4-point homography corners across load/reconfigure
    const persistedCal =
      job.manual_corners?.image_points?.length === 4
        ? job.manual_corners
        : job.calibration && !job.calibration.is_fallback && job.calibration.image_points?.length === 4
          ? { image_points: job.calibration.image_points, pitch_points: job.calibration.pitch_points }
          : null;
    if (persistedCal) {
      const mw = job.video_meta?.width ?? 1280;
      const mh = job.video_meta?.height ?? 720;
      setCalCornersNorm(
        persistedCal.image_points.map(([px, py]) => [
          Math.max(0, Math.min(1, px / Math.max(1, mw))),
          Math.max(0, Math.min(1, py / Math.max(1, mh))),
        ])
      );
      if (persistedCal.pitch_points?.length === 4) {
        const matchedPreset = Object.entries(PITCH_PRESETS).find(
          ([, preset]) =>
            preset.points.length === 4 &&
            preset.points.every(
              (pt, idx) =>
                Math.abs(pt[0] - persistedCal.pitch_points![idx][0]) < 0.2 &&
                Math.abs(pt[1] - persistedCal.pitch_points![idx][1]) < 0.2
            )
        );
        if (matchedPreset) setPitchPresetKey(matchedPreset[0]);
      }
      setAutoCalibration(false);
    } else {
      setCalCornersNorm([]);
      setAutoCalibration(true);
    }
    setClearManualCalibration(false);
    setExpectedRunId(job.analysis_run_id ?? null);
    setScannedMoments([]);
    setScanMessage(null);
    if (job.multi_goal_jobs?.length) {
      setQueuedGoals(
        job.multi_goal_jobs.map((g, idx) => ({
          id: `mg_${idx}_${g.goal_timestamp_s}`,
          label: g.label || `Goal ${idx + 1}`,
          clip_start_s: g.clip_start_s,
          clip_end_s: g.clip_end_s,
          goal_timestamp_s: g.goal_timestamp_s,
          home_defending_side: g.home_defending_side === 'right' ? 'right' : 'left',
        }))
      );
      setActiveMultiGoalView(job.multi_goal_jobs.length >= 2 ? 'summary' : 1);
    } else {
      setQueuedGoals([]);
      setActiveMultiGoalView('summary');
    }
    setActiveMistake(null);
    setActiveChapterStep(null);
    setSelectedPlayerId(null);
    setCurrentFrameIndex(0);
    setShowClipsDrawer(false);
    if (job.status !== 'ready') {
      setTrackingFrames([]);
      setMistakesAnalysis(null);
    }
  }, []);

  // Poll active job status every 1s while processing (or waiting for expectedRunId)
  useEffect(() => {
    const waitingForNewRun =
      !!activeJob &&
      !!expectedRunId &&
      activeJob.analysis_run_id !== expectedRunId;
    if (!activeJob || (!PROCESSING_STATUSES.includes(activeJob.status) && !waitingForNewRun)) {
      return;
    }

    const timer = window.setInterval(async () => {
      try {
        const fresh = await getVideoJob(activeJob.job_id);
        setActiveJob(fresh);
        setJobs((prev) => prev.map((j) => (j.job_id === fresh.job_id ? fresh : j)));
        if (fresh.status === 'ready' && (!expectedRunId || fresh.analysis_run_id === expectedRunId)) {
          setForceConfigView(false);
          onAnalyticsMutated?.();
        }
      } catch (err) {
        console.error('Polling video job error:', err);
      }
    }, 1000);

    return () => window.clearInterval(timer);
  }, [activeJob, expectedRunId]);

  // Resolve currently viewed sequence ID (supports multi-goal child switching)
  const multiGoalEntries = activeJob?.multi_goal_jobs || [];
  const isMultiGoalReady = multiGoalEntries.length >= 2;
  const activeMultiGoalEntry =
    isMultiGoalReady && typeof activeMultiGoalView === 'number'
      ? multiGoalEntries.find((g) => g.goal_number === activeMultiGoalView) ?? multiGoalEntries[0]
      : null;
  const activeSequenceId = activeJob
    ? activeMultiGoalEntry
      ? activeMultiGoalEntry.sequence_id
      : `vid_${activeJob.job_id}`
    : '';

  // Fetch tracking + mistakes when active job (or selected multi-goal child) is ready
  useEffect(() => {
    if (!activeJob || activeJob.status !== 'ready' || forceConfigView) return;
    if (expectedRunId && activeJob.analysis_run_id !== expectedRunId) return;
    if (isMultiGoalReady && activeMultiGoalView === 'summary') return;
    let cancelled = false;
    setAnalysisLoading(true);
    setAnalysisError(null);
    setMistakesAnalysis(null);
    setActiveMistake(null);

    const seqId = activeSequenceId;
    const cacheKey = activeJob.analysis_run_id || expectedRunId || String(Date.now());
    Promise.all([
      fetchSequenceTracking(seqId, cacheKey),
      fetchGoalMistakes(seqId, 'Home', cacheKey),
    ])
      .then(([trRes, mRes]) => {
        if (cancelled) return;
        setTrackingFrames(trRes.tracking.frames || []);
        setMistakesAnalysis(mRes.analysis);
        setAnalysisLoading(false);
        const startT = activeMultiGoalEntry?.clip_start_s ?? activeJob.clip_window?.start_time_s ?? trRes.tracking.frames?.[0]?.time_s;
        if (mainVideoRef.current && startT !== undefined) {
          try {
            mainVideoRef.current.currentTime = startT;
            setVideoTimeS(startT);
          } catch {
            // Ignore seek errors before metadata loads
          }
        }
      })
      .catch((err) => {
        if (cancelled) return;
        console.error('Error loading ready video analysis:', err);
        setAnalysisError(err instanceof Error ? err.message : 'Failed to load tracking & mistake analysis.');
        setAnalysisLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeJob?.job_id, activeJob?.status, activeJob?.analysis_run_id, expectedRunId, forceConfigView, isMultiGoalReady, activeMultiGoalView, activeSequenceId]);

  // Measure actual rendered video content rect (handles letterboxing/pillarboxing cleanly)
  const updateVideoRenderBox = useCallback(() => {
    const vid = mainVideoRef.current;
    if (!vid) return;
    const cw = vid.clientWidth;
    const ch = vid.clientHeight;
    const vw = vid.videoWidth;
    const vh = vid.videoHeight;
    if (!cw || !ch || !vw || !vh) {
      setVideoRenderBox(null);
      return;
    }
    const videoAspect = vw / vh;
    const containerAspect = cw / ch;
    let rw = cw;
    let rh = ch;
    let ox = 0;
    let oy = 0;
    if (videoAspect > containerAspect) {
      rh = cw / videoAspect;
      oy = (ch - rh) / 2;
    } else if (videoAspect < containerAspect) {
      rw = ch * videoAspect;
      ox = (cw - rw) / 2;
    }
    setVideoRenderBox({ left: ox, top: oy, width: rw, height: rh });
  }, []);

  useEffect(() => {
    const vid = mainVideoRef.current;
    if (!vid) return;
    updateVideoRenderBox();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => updateVideoRenderBox()) : null;
    if (ro) ro.observe(vid);
    window.addEventListener('resize', updateVideoRenderBox);
    return () => {
      if (ro) ro.disconnect();
      window.removeEventListener('resize', updateVideoRenderBox);
    };
  }, [activeJob?.job_id, activeJob?.status, forceConfigView, updateVideoRenderBox]);

  // Upload handler
  const handleFileUpload = async (file: File) => {
    setGlobalError(null);
    setUploading(true);
    try {
      const created = await uploadVideoClip(file, {
        title: uploadTitle.trim() || undefined,
        useYolo,
        yoloModel,
      });
      setUploadTitle('');
      setJobs((prev) => [created, ...prev.filter((j) => j.job_id !== created.job_id)]);
      selectJob(created, true);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleLoadDemoClip = async () => {
    if (loadingDemo) return;
    setGlobalError(null);
    setLoadingDemo(true);
    try {
      const demoJob = await loadDemoClip();
      setJobs((prev) => [demoJob, ...prev.filter((j) => j.job_id !== demoJob.job_id)]);
      selectJob(demoJob, false);
      onAnalyticsMutated?.();
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to load built-in demo clip.');
    } finally {
      setLoadingDemo(false);
    }
  };

  const handleDeleteJob = async (jobId: string) => {
    setGlobalError(null);
    try {
      await deleteVideoJob(jobId);
      setJobs((prev) => prev.filter((j) => j.job_id !== jobId));
      onAnalyticsMutated?.();
      if (activeJob?.job_id === jobId) {
        setActiveJob(null);
        setTrackingFrames([]);
        setMistakesAnalysis(null);
        setActiveMistake(null);
      }
      showToast('success', 'Clip removed from library and Cross-Goal ledger');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to delete job.';
      setGlobalError(msg);
      showToast('error', msg);
    }
  };

  // Click handler for optional 4-point pitch calibration
  const handlePreviewClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (autoCalibration || !previewContainerRef.current) return;
    if (calCornersNorm.length >= 4) return;
    const rect = previewContainerRef.current.getBoundingClientRect();
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(rect.width, 1)));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(rect.height, 1)));
    setCalCornersNorm((prev) => [...prev, [nx, ny]]);
  };

  // Refresh preview & jersey clusters on selected clip window
  const handleDetectTeamsOnWindow = async () => {
    if (!activeJob) return;
    setGlobalError(null);
    if (clipEndS <= clipStartS) {
      setGlobalError('Clip End must be greater than Clip Start.');
      return;
    }
    if (clipEndS - clipStartS > 45) {
      setGlobalError('Selected clip window exceeds the maximum of 45 seconds.');
      return;
    }
    setRefreshingPreview(true);
    try {
      const miniTime = miniVideoRef.current?.currentTime;
      const previewTime =
        miniTime !== undefined && miniTime >= clipStartS && miniTime <= clipEndS
          ? Math.round(miniTime * 100) / 100
          : Math.round(((clipStartS + clipEndS) / 2) * 100) / 100;

      const updated = await refreshPreviewWindow(activeJob.job_id, {
        start_time_s: clipStartS,
        end_time_s: clipEndS,
        preview_time_s: previewTime,
        use_yolo: useYolo,
        yolo_model: yoloModel,
      });
      setActiveJob(updated);
      setJobs((prev) => prev.map((j) => (j.job_id === updated.job_id ? updated : j)));
      setPreviewVersion(Date.now());
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to detect teams on selected clip.');
    } finally {
      setRefreshingPreview(false);
    }
  };

  // Scan full video for moments where the selected Home Team is pinned defending
  const handleScanDefendingMoments = async () => {
    if (!activeJob) return;
    setGlobalError(null);
    setScanMessage(null);
    setScanningMoments(true);
    try {
      const res = await scanVideoMoments(activeJob.job_id, {
        home_cluster_id: homeClusterId,
        use_yolo: useYolo,
        yolo_model: yoloModel,
      });
      setScannedMoments(res.moments || []);
      if (!res.moments || res.moments.length === 0) {
        setScanMessage('No extended defending segments (>= 4s) found for this team colour.');
      }
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to scan defending moments.');
    } finally {
      setScanningMoments(false);
    }
  };

  // Click candidate moment chip -> populate window, goal time, side, and seek mini video
  const handleApplyMoment = (m: CandidateMoment) => {
    setClipStartS(m.start_time_s);
    setClipEndS(m.end_time_s);
    setGoalTimestampS(m.suggested_goal_time_s);
    setHomeDefendingSide(m.inferred_home_defending_side);
    const vid = miniVideoRef.current;
    if (vid) {
      try {
        vid.currentTime = m.start_time_s;
      } catch {
        // Ignore seek errors before metadata is loaded
      }
    }
  };

  // Trigger backend tracking + goal mistake analysis
  const handleStartAnalysis = async () => {
    if (!activeJob) return;
    setGlobalError(null);

    if (clipEndS <= clipStartS) {
      setGlobalError('Clip End must be greater than Clip Start.');
      return;
    }
    if (clipEndS - clipStartS > 45) {
      setGlobalError('Selected clip window exceeds the maximum of 45 seconds.');
      return;
    }

    if (!autoCalibration && calCornersNorm.length !== 4) {
      setGlobalError('Please click all 4 pitch corners on the preview image, or enable Auto Calibration.');
      return;
    }

    // Immediately clear stale analysis artifacts from any previous run
    setTrackingFrames([]);
    setMistakesAnalysis(null);
    setActiveMistake(null);
    setSelectedPlayerId(null);
    setCurrentFrameIndex(0);
    setExpectedRunId(null);

    setStartingAnalysis(true);
    try {
      const metaW = activeJob.video_meta?.width ?? 1280;
      const metaH = activeJob.video_meta?.height ?? 720;
      const calibrationPayload =
        !autoCalibration && calCornersNorm.length === 4
          ? {
              image_points: calCornersNorm.map(([nx, ny]) => [
                Math.round(nx * metaW * 10) / 10,
                Math.round(ny * metaH * 10) / 10,
              ]),
              pitch_points: PITCH_PRESETS[pitchPresetKey].points,
            }
          : null;

      let updated: VideoUploadJob;
      if (queuedGoals.length >= 2) {
        updated = await analyzeMultiGoals(activeJob.job_id, {
          home_cluster_id: homeClusterId,
          use_yolo: useYolo,
          yolo_model: yoloModel,
          manual_corners: calibrationPayload,
          goals: queuedGoals.slice(0, 5).map((g, idx) => ({
            label: g.label || `Goal ${idx + 1}`,
            clip_start_s: g.clip_start_s,
            clip_end_s: g.clip_end_s,
            goal_timestamp_s: g.goal_timestamp_s,
            home_defending_side: g.home_defending_side,
          })),
        });
        setActiveMultiGoalView('summary');
      } else {
        updated = await analyzeVideoJob(activeJob.job_id, {
          home_cluster_id: homeClusterId,
          defending_team: 'Home',
          home_defending_side: homeDefendingSide,
          goal_timestamp_s: goalTimestampS,
          start_time_s: clipStartS,
          end_time_s: clipEndS,
          calibration_points: calibrationPayload,
          clear_manual_calibration: clearManualCalibration && autoCalibration,
          sample_fps: 10.0,
          use_yolo: useYolo,
          yolo_model: yoloModel,
        });
      }
      setClearManualCalibration(false);
      setExpectedRunId(updated.analysis_run_id ?? null);
      setActiveJob(updated);
      setJobs((prev) => prev.map((j) => (j.job_id === updated.job_id ? updated : j)));
      setForceConfigView(false);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Failed to start analysis.');
    } finally {
      setStartingAnalysis(false);
    }
  };

  // Video -> Pitch sync (high-precision rAF loop during playback + event sync when paused)
  const syncVideoFrame = useCallback(() => {
    const vid = mainVideoRef.current;
    if (!vid) return;
    const t = vid.currentTime;
    const qt = Math.round(t * 50) / 50; // 0.02s quantization avoids unnecessary re-renders
    if (qt !== lastSyncTimeRef.current) {
      lastSyncTimeRef.current = qt;
      setVideoTimeS(t);
    }
    if (trackingFrames.length > 0) {
      const nearestIdx = findNearestFrameIndex(trackingFrames, t);
      if (nearestIdx !== lastSyncFrameRef.current) {
        lastSyncFrameRef.current = nearestIdx;
        setCurrentFrameIndex(nearestIdx);
      }
    }
  }, [trackingFrames]);

  const startVideoRaf = useCallback(() => {
    stopVideoRaf();
    const tick = () => {
      syncVideoFrame();
      rafIdRef.current = window.requestAnimationFrame(tick);
    };
    rafIdRef.current = window.requestAnimationFrame(tick);
  }, [stopVideoRaf, syncVideoFrame]);

  const handleMainVideoTimeUpdate = () => {
    syncVideoFrame();
  };

  // Click mistake card -> pause video, seek, jump pitch, highlight culprit + ghost
  const handleSelectMistake = (mistake: GoalMistakeItem) => {
    setActiveMistake(mistake);
    const targetFrameNum = mistake.ghost_fix?.frame ?? mistake.key_frame;
    let targetTimeS = mistake.time_s;

    if (trackingFrames.length > 0) {
      let bestIdx = 0;
      let bestDiff = Infinity;
      trackingFrames.forEach((f, idx) => {
        const diff = Math.abs(f.frame - targetFrameNum);
        if (diff < bestDiff) {
          bestDiff = diff;
          bestIdx = idx;
        }
      });
      setCurrentFrameIndex(bestIdx);
      targetTimeS = trackingFrames[bestIdx].time_s;
    }

    const vid = mainVideoRef.current;
    if (vid) {
      vid.pause();
      try {
        vid.currentTime = targetTimeS;
      } catch {
        // Ignore seek errors before metadata is loaded
      }
    }

    const culpritId = mistake.ghost_fix?.culprit_player_id ?? mistake.involved_defenders[0] ?? null;
    setSelectedPlayerId(culpritId);
  };

  const handleJumpToFrame = (frameNum: number, timeS: number) => {
    let targetTimeS = timeS;
    if (trackingFrames.length > 0) {
      let bestIdx = 0;
      let bestDiff = Infinity;
      trackingFrames.forEach((f, idx) => {
        const diff = Math.abs(f.frame - frameNum);
        if (diff < bestDiff) {
          bestDiff = diff;
          bestIdx = idx;
        }
      });
      setCurrentFrameIndex(bestIdx);
      targetTimeS = trackingFrames[bestIdx].time_s;
    }
    const vid = mainVideoRef.current;
    if (vid) {
      vid.pause();
      try {
        vid.currentTime = targetTimeS;
      } catch {
        // Ignore seek errors before metadata is loaded
      }
    }
  };

  const handleExportPdfDossier = async () => {
    if (!activeJob || exportingPdf) return;
    setGlobalError(null);
    setExportDone(false);
    setExportingPdf(true);
    try {
      const res = await generateTacticalReport({
        report_type: 'goal_mistake_dossier',
        sequence_id: activeSequenceId || `vid_${activeJob.job_id}`,
        defending_team: 'Home',
        export_formats: ['pdf', 'html'],
      });
      const pdfUrl = res.export_links?.pdf || getReportPdfUrl(res.report_id);
      const link = document.createElement('a');
      link.href = pdfUrl;
      link.download = `${res.report_id}.pdf`;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setExportDone(true);
      showToast('success', 'PDF dossier downloaded');
      if (exportTimerRef.current !== null) {
        window.clearTimeout(exportTimerRef.current);
      }
      exportTimerRef.current = window.setTimeout(() => {
        setExportDone(false);
        exportTimerRef.current = null;
      }, 3000);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to export PDF dossier.';
      setGlobalError(msg);
      showToast('error', msg);
    } finally {
      setExportingPdf(false);
    }
  };

  const handleChangePlaybackRate = useCallback((rate: 0.25 | 0.5 | 1) => {
    setPlaybackRate(rate);
    if (mainVideoRef.current) {
      mainVideoRef.current.playbackRate = rate;
    }
  }, []);

  const handleStepFrame = useCallback((direction: -1 | 1) => {
    const vid = mainVideoRef.current;
    if (!vid) return;
    vid.pause();
    const fps = activeJob?.video_meta?.sampled_fps || activeJob?.video_meta?.fps || 25;
    const stepS = fps > 0 ? 1 / fps : 0.04;
    const maxDur = Number.isFinite(vid.duration) && vid.duration > 0 ? vid.duration : (activeJob?.video_meta?.duration_s ?? 999);
    const nextT = Math.max(0, Math.min(maxDur, vid.currentTime + direction * stepS));
    try {
      vid.currentTime = nextT;
    } catch {
      // Ignore seek errors before metadata loads
    }
    setVideoTimeS(nextT);
    if (trackingFrames.length > 0) {
      setCurrentFrameIndex(findNearestFrameIndex(trackingFrames, nextT));
    }
  }, [activeJob?.video_meta?.duration_s, activeJob?.video_meta?.fps, activeJob?.video_meta?.sampled_fps, trackingFrames]);

  const handleSelectChapterRef = useRef<
    ((step: number, frame: number, timeS: number, linked: GoalMistakeItem | null) => void) | null
  >(null);

  useEffect(() => {
    const inSplitReady =
      !!activeJob && activeJob.status === 'ready' && !forceConfigView && !analysisLoading;
    if (!inSplitReady) return;

    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || (e.target as HTMLElement | null)?.isContentEditable) {
        return;
      }
      if (e.code === 'Space') {
        e.preventDefault();
        const vid = mainVideoRef.current;
        if (!vid) return;
        if (vid.paused) {
          vid.play().catch(() => {});
        } else {
          vid.pause();
        }
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        handleStepFrame(-1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        handleStepFrame(1);
      } else if (['1', '2', '3', '4'].includes(e.key)) {
        const chapters = mistakesAnalysis?.simple_summary?.story_chapters || [];
        const step = Number(e.key);
        const ch = chapters.find((c) => c.step === step);
        if (ch && handleSelectChapterRef.current) {
          const linked = ch.highlight_mistake_type
            ? mistakesAnalysis?.mistakes.find((m) => m.mistake_type === ch.highlight_mistake_type) ?? null
            : null;
          handleSelectChapterRef.current(ch.step, ch.frame, ch.time_s, linked);
        }
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeJob, forceConfigView, analysisLoading, handleStepFrame, mistakesAnalysis]);

  const handleSelectChapter = (
    step: number,
    frameNum: number,
    timeS: number,
    linkedMistake: GoalMistakeItem | null
  ) => {
    setActiveChapterStep(step);
    if (linkedMistake) {
      handleSelectMistake(linkedMistake);
    } else {
      setActiveMistake(null);
      handleJumpToFrame(frameNum, timeS);
    }
  };
  handleSelectChapterRef.current = handleSelectChapter;

  const handleReSliceAroundCurrent = () => {
    if (!activeJob) return;
    const dur = activeJob.video_meta?.duration_s ?? Math.max(videoTimeS + 3, 25);
    const t = Math.max(0, Math.min(dur, videoTimeS));
    const newStart = Math.round(Math.max(0, t - 12) * 100) / 100;
    const newEnd = Math.round(Math.min(dur, Math.max(newStart + 3, t + 3)) * 100) / 100;
    setClipStartS(newStart);
    setClipEndS(newEnd);
    setGoalTimestampS(Math.round(t * 100) / 100);
    setForceConfigView(true);
    if (seekTimerRef.current !== null) {
      window.clearTimeout(seekTimerRef.current);
    }
    seekTimerRef.current = window.setTimeout(() => {
      if (miniVideoRef.current) {
        try {
          miniVideoRef.current.currentTime = t;
        } catch {
          // Ignore seek errors before metadata loads
        }
      }
      seekTimerRef.current = null;
    }, 150);
  };

  const selectedHomeCluster = useMemo(() => {
    if (!activeJob?.clusters?.length) return null;
    const targetCid = activeJob.home_cluster_id ?? homeClusterId;
    return activeJob.clusters.find((c) => Number(c.cluster_id) === Number(targetCid)) ?? activeJob.clusters[0];
  }, [activeJob?.clusters, activeJob?.home_cluster_id, homeClusterId]);

  const currentFrame = trackingFrames[currentFrameIndex] || null;

  const historyFrames = useMemo(() => {
    if (!trackingFrames.length || currentFrameIndex <= 0) return [];
    return trackingFrames.slice(Math.max(0, currentFrameIndex - 8), currentFrameIndex + 1);
  }, [trackingFrames, currentFrameIndex]);

  const culpritIds = useMemo(() => {
    const set = new Set<string>();
    if (activeMistake) {
      (activeMistake.involved_defenders || []).forEach((id) => set.add(id));
      if (activeMistake.ghost_fix?.culprit_player_id) {
        set.add(activeMistake.ghost_fix.culprit_player_id);
      }
    }
    return set;
  }, [activeMistake]);

  const showSplitView = activeJob?.status === 'ready' && !forceConfigView;
  const isProcessing = !!activeJob && PROCESSING_STATUSES.includes(activeJob.status);

  const effectivePitchConfig: VisualizationLayersConfig = useMemo(
    () => ({
      ...labPitchConfig,
      defendingTeam,
      showDefensiveBlock: showPitchGuides,
      showDefensiveLineHeight: showPitchGuides,
      showTacticalZones: showPitchGuides,
      showVelocityArrows: showPitchGuides,
      showPlayerTrails: showPitchGuides,
    }),
    [defendingTeam, showPitchGuides]
  );

  const analyzedWindow = useMemo(() => {
    if (activeJob?.clip_window) {
      return activeJob.clip_window;
    }
    if (trackingFrames.length > 0) {
      return {
        start_time_s: trackingFrames[0].time_s,
        end_time_s: trackingFrames[trackingFrames.length - 1].time_s,
      };
    }
    return null;
  }, [activeJob?.clip_window, trackingFrames]);

  const isOutsideAnalyzedWindow = useMemo(() => {
    if (!analyzedWindow || trackingFrames.length === 0) return false;
    return videoTimeS < analyzedWindow.start_time_s - 0.4 || videoTimeS > analyzedWindow.end_time_s + 0.4;
  }, [analyzedWindow, trackingFrames.length, videoTimeS]);

  return (
    <div className="space-y-5 text-[#171717] min-w-0">
      <ActionToast toast={toast} onDismiss={() => setToast(null)} />
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white border border-[#E5E0D8] rounded-2xl p-4 sm:p-5 shadow-sm">
        <div className="flex items-center space-x-3">
          <div className="w-10 h-10 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] flex items-center justify-center text-[#F28C28]">
            <Video className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-extrabold tracking-tight text-[#171717]">
              Video Mistake Lab
            </h2>
            <p className="text-xs text-[#525252]">
              Upload a short clip → pick your Home Team jersey colour → analyze conceded-goal mistakes synced on video &amp; pitch.
            </p>
          </div>
        </div>
        {showSplitView && activeJob && (
          <div className="flex flex-wrap items-center gap-2 relative">
            {/* Compact Clips Drawer Trigger */}
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowClipsDrawer((prev) => !prev)}
                className="inline-flex items-center space-x-1.5 px-3 py-2 rounded-xl bg-[#FAF7F2] hover:bg-[#F0EAE0] border border-[#E5E0D8] text-xs font-bold text-[#171717] transition"
              >
                <Video className="w-3.5 h-3.5 text-[#F28C28]" />
                <span>Clips ({jobs.length})</span>
                <ChevronDown className={`w-3.5 h-3.5 text-[#525252] transition-transform ${showClipsDrawer ? 'rotate-180' : ''}`} />
              </button>
              {showClipsDrawer && (
                <div className="absolute right-0 mt-2 w-72 bg-white border border-[#E5E0D8] rounded-2xl shadow-xl z-50 p-3 space-y-2">
                  <div className="flex items-center justify-between px-1 pb-1 border-b border-[#E5E0D8]">
                    <span className="text-[11px] font-extrabold uppercase tracking-wider text-[#525252]">Saved Clips</span>
                    <button
                      type="button"
                      onClick={() => {
                        setShowClipsDrawer(false);
                        setActiveJob(null);
                      }}
                      className="inline-flex items-center space-x-1 text-[11px] font-bold text-[#F28C28] hover:underline"
                    >
                      <Plus className="w-3 h-3" />
                      <span>New Clip</span>
                    </button>
                  </div>
                  <div className="max-h-64 overflow-y-auto space-y-1.5 pr-1">
                    {jobs.map((job) => (
                      <div
                        key={job.job_id}
                        className={`p-2 rounded-xl border flex items-center justify-between gap-2 ${
                          job.job_id === activeJob.job_id
                            ? 'bg-[#FEF3E8] border-[#F28C28]'
                            : 'bg-[#FAF7F2] border-[#E5E0D8]'
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => selectJob(job, job.status !== 'ready')}
                          className="min-w-0 text-left flex-1"
                        >
                          <div className="text-xs font-bold text-[#171717] truncate">{job.title}</div>
                          <div className="text-[10px] font-mono text-[#525252]">
                            {job.status.toUpperCase()} {job.video_meta ? `• ${job.video_meta.duration_s}s` : ''}
                          </div>
                        </button>
                        {pendingDeleteJobId === job.job_id ? (
                          <div
                            className="inline-flex items-center gap-1 shrink-0"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <button
                              type="button"
                              onClick={() => {
                                setPendingDeleteJobId(null);
                                handleDeleteJob(job.job_id);
                              }}
                              className="px-1.5 py-0.5 rounded bg-red-600 hover:bg-red-700 text-white text-[10px] font-bold"
                            >
                              Confirm
                            </button>
                            <button
                              type="button"
                              onClick={() => setPendingDeleteJobId(null)}
                              className="px-1.5 py-0.5 rounded bg-white border border-[#E5E0D8] text-[10px] font-bold text-[#525252]"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setPendingDeleteJobId(job.job_id);
                            }}
                            className="p-1 rounded hover:bg-red-50 text-[#525252] hover:text-red-600 shrink-0"
                            title="Delete clip"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={() => {
                setShowClipsDrawer(false);
                setActiveJob(null);
              }}
              className="inline-flex items-center space-x-1 px-3 py-2 rounded-xl bg-white hover:bg-[#FAF7F2] border border-[#E5E0D8] text-xs font-bold text-[#171717] transition"
            >
              <Plus className="w-3.5 h-3.5 text-[#F28C28]" />
              <span>New Clip</span>
            </button>

            <button
              type="button"
              disabled={exportingPdf || analysisLoading || !mistakesAnalysis}
              onClick={handleExportPdfDossier}
              className={`inline-flex items-center space-x-1.5 px-3.5 py-2 rounded-xl disabled:opacity-50 text-xs font-bold shadow-sm transition ${
                exportDone
                  ? 'bg-emerald-600 text-white'
                  : 'bg-[#171717] hover:bg-[#2a2a2a] text-[#F5F0E6]'
              }`}
            >
              {exportingPdf ? (
                <Loader2 className="w-3.5 h-3.5 text-[#F28C28] animate-spin" />
              ) : exportDone ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-white" />
              ) : (
                <FileDown className="w-3.5 h-3.5 text-[#F28C28]" />
              )}
              <span>{exportingPdf ? 'Generating PDF...' : exportDone ? 'PDF Downloaded' : 'Export PDF Report'}</span>
            </button>
            <button
              type="button"
              onClick={() => setForceConfigView(true)}
              className="inline-flex items-center space-x-1.5 px-3 py-2 rounded-xl bg-[#FAF7F2] hover:bg-[#F0EAE0] border border-[#E5E0D8] text-xs font-bold text-[#171717] transition"
            >
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#525252]" />
              <span>Reconfigure</span>
            </button>
            <button
              type="button"
              onClick={() => onOpenInMatchIntelligence(`vid_${activeJob.job_id}`)}
              className="inline-flex items-center space-x-1.5 px-4 py-2 rounded-xl bg-[#F28C28] hover:bg-[#E07B18] text-white text-xs font-bold shadow-sm transition"
            >
              <span>Open in Match Intelligence</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Global Error */}
      {globalError && (
        <div className="bg-red-50 border border-red-200 rounded-xl px-4 py-3 flex items-center justify-between text-xs text-red-700">
          <div className="flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-red-600" />
            <span>{globalError}</span>
          </div>
          <button
            type="button"
            onClick={() => setGlobalError(null)}
            className="text-red-700 font-bold hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main Grid: Collapse sidebar during full-width Step 3 Analysis Stage */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Sidebar: Upload Dropzone & Saved Jobs (hidden in Step 3 ready view for 100% width) */}
        {!showSplitView && (
        <aside className="lg:col-span-3 space-y-4">
          {/* Upload Card */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm space-y-3">
            <h3 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
              1. Upload Match Clip
            </h3>

            <input
              type="text"
              value={uploadTitle}
              onChange={(e) => setUploadTitle(e.target.value)}
              placeholder="Clip title (optional)"
              className="w-full px-3 py-2 rounded-lg bg-[#FAF7F2] border border-[#E5E0D8] text-xs text-[#171717] placeholder:text-[#8C857A] focus:outline-none focus:border-[#F28C28]"
            />

            <div className="space-y-1.5">
              <label
                className={`flex items-center space-x-2 text-[11px] ${
                  yoloEnabled ? 'text-[#525252] cursor-pointer' : 'text-[#8C857A] cursor-not-allowed'
                }`}
                title={
                  yoloEnabled
                    ? undefined
                    : 'YOLOv8 disabled on low-RAM cloud host — using fast chromatic tracker'
                }
              >
                <input
                  type="checkbox"
                  checked={yoloEnabled ? useYolo : false}
                  disabled={!yoloEnabled}
                  onChange={(e) => setUseYolo(e.target.checked)}
                  className="rounded border-[#E5E0D8] accent-[#F28C28] disabled:opacity-50"
                />
                <span>Use YOLOv8 detector{!yoloEnabled ? ' (cloud chromatic mode)' : ''}</span>
              </label>
              {useYolo && (
                <div className="space-y-1">
                  <div className="grid grid-cols-2 gap-1 p-0.5 rounded-lg bg-[#FAF7F2] border border-[#E5E0D8]">
                    {([
                      { id: 'yolov8n.pt', label: 'Fast (YOLOv8n)' },
                      { id: 'yolov8s.pt', label: 'Accurate (YOLOv8s)' },
                    ] as const).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setYoloModel(opt.id)}
                        className={`px-2 py-1 rounded-md text-[10px] font-bold transition ${
                          yoloModel === opt.id
                            ? 'bg-[#171717] text-[#F5F0E6]'
                            : 'text-[#525252] hover:text-[#171717]'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                  <p className="text-[10px] text-[#8C857A]">
                    Better for small balls &amp; wide angles; slower on CPU.
                  </p>
                </div>
              )}
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const f = e.dataTransfer.files?.[0];
                if (f) handleFileUpload(f);
              }}
              onClick={() => !uploading && fileInputRef.current?.click()}
              className={`border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition ${
                isDragging
                  ? 'border-[#F28C28] bg-[#FEF3E8]'
                  : 'border-[#D8D1C6] bg-[#FAF7F2] hover:border-[#F28C28]/70'
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp4,.mov,.m4v,.webm"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleFileUpload(f);
                  e.target.value = '';
                }}
              />
              {uploading ? (
                <div className="flex flex-col items-center space-y-2">
                  <Loader2 className="w-6 h-6 text-[#F28C28] animate-spin" />
                  <span className="text-xs font-bold text-[#171717]">Uploading &amp; detecting jerseys...</span>
                </div>
              ) : (
                <div className="flex flex-col items-center space-y-1.5">
                  <UploadCloud className="w-7 h-7 text-[#F28C28]" />
                  <span className="text-xs font-bold text-[#171717]">
                    Drop clip or click to browse
                  </span>
                  <span className="text-[10px] text-[#525252]">.mp4, .mov, .m4v, .webm</span>
                </div>
              )}
            </div>

            <button
              type="button"
              disabled={loadingDemo}
              onClick={handleLoadDemoClip}
              className="w-full inline-flex items-center justify-center space-x-2 px-3 py-2.5 rounded-xl bg-[#171717] hover:bg-[#2a2a2a] disabled:opacity-60 text-[#F5F0E6] text-xs font-extrabold shadow-sm transition"
            >
              {loadingDemo ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 text-[#F28C28] animate-spin" />
                  <span>Preparing Demo Clip...</span>
                </>
              ) : (
                <>
                  <Sparkles className="w-3.5 h-3.5 text-[#F28C28]" />
                  <span>Try Built-In Demo Clip</span>
                </>
              )}
            </button>
          </div>

          {/* Saved Jobs List */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
                Saved Clips ({jobs.length})
              </h3>
            </div>

            {jobsLoading ? (
              <div className="py-6 flex items-center justify-center text-xs text-[#525252] space-x-2">
                <Loader2 className="w-4 h-4 animate-spin text-[#F28C28]" />
                <span>Loading clips...</span>
              </div>
            ) : jobs.length === 0 ? (
              <div className="py-5 text-center text-xs text-[#525252] bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl">
                No uploaded clips yet.
              </div>
            ) : (
              <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
                {jobs.map((job) => {
                  const isCurrent = activeJob?.job_id === job.job_id;
                  return (
                    <div
                      key={job.job_id}
                      className={`p-2.5 rounded-xl border transition space-y-2 ${
                        isCurrent
                          ? 'bg-[#FEF3E8]/60 border-[#F28C28]'
                          : 'bg-[#FAF7F2] border-[#E5E0D8] hover:border-[#F28C28]/50'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-xs font-bold text-[#171717] truncate" title={job.title}>
                            {job.title}
                          </div>
                          <div className="text-[10px] font-mono text-[#525252]">
                            {job.video_meta ? `${job.video_meta.duration_s}s • ${job.video_meta.width}×${job.video_meta.height}` : job.original_filename}
                          </div>
                        </div>
                        <span
                          className={`shrink-0 text-[9px] font-bold uppercase px-1.5 py-0.5 rounded-full border ${statusBadgeStyle(job.status)}`}
                        >
                          {job.status.replace('_', ' ')}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-1.5">
                        <button
                          type="button"
                          onClick={() => selectJob(job, job.status !== 'ready')}
                          className="flex-1 inline-flex items-center justify-center space-x-1 px-2.5 py-1 rounded-lg bg-white hover:bg-[#F5F0E6] border border-[#E5E0D8] text-[11px] font-bold text-[#171717] transition"
                        >
                          <Play className="w-3 h-3 text-[#F28C28]" />
                          <span>Load</span>
                        </button>
                        {pendingDeleteJobId === job.job_id ? (
                          <div
                            className="inline-flex items-center gap-1"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <button
                              type="button"
                              onClick={() => {
                                setPendingDeleteJobId(null);
                                handleDeleteJob(job.job_id);
                              }}
                              className="px-2 py-1 rounded-lg bg-red-600 hover:bg-red-700 text-white text-[10px] font-bold transition"
                            >
                              Confirm
                            </button>
                            <button
                              type="button"
                              onClick={() => setPendingDeleteJobId(null)}
                              className="px-1.5 py-1 rounded-lg bg-white border border-[#E5E0D8] text-[10px] font-bold text-[#525252] hover:text-[#171717] transition"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setPendingDeleteJobId(job.job_id);
                            }}
                            className="p-1.5 rounded-lg bg-white hover:bg-red-50 border border-[#E5E0D8] hover:border-red-200 text-[#525252] hover:text-red-600 transition"
                            title="Delete clip"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>
        )}

        {/* Main Workspace Area */}
        <section className={`${showSplitView ? 'lg:col-span-12' : 'lg:col-span-9'} space-y-5`}>
          {/* Empty State */}
          {!activeJob && (
            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-10 text-center shadow-sm space-y-3">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-[#FAF7F2] border border-[#E5E0D8] flex items-center justify-center text-[#F28C28]">
                <UploadCloud className="w-7 h-7" />
              </div>
              <h3 className="text-base font-extrabold text-[#171717]">
                Start with a short football clip
              </h3>
              <p className="text-xs text-[#525252] max-w-md mx-auto leading-relaxed">
                Upload an `.mp4` or `.mov` clip on the left (or load a saved clip). TacticalGhost will auto-detect the two jersey colours so you can pick your Home Team and inspect conceded-goal mistakes with counterfactual Ghost Defender fixes.
              </p>
              <div className="pt-2">
                <button
                  type="button"
                  disabled={loadingDemo}
                  onClick={handleLoadDemoClip}
                  className="inline-flex items-center space-x-2 px-5 py-2.5 rounded-xl bg-[#171717] hover:bg-[#2a2a2a] disabled:opacity-60 text-[#F5F0E6] text-xs font-extrabold shadow-sm transition"
                >
                  {loadingDemo ? (
                    <>
                      <Loader2 className="w-4 h-4 text-[#F28C28] animate-spin" />
                      <span>Preparing Demo Clip...</span>
                    </>
                  ) : (
                    <>
                      <Sparkles className="w-4 h-4 text-[#F28C28]" />
                      <span>Try Built-In Demo Clip</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          )}

          {/* Processing Progress Banner */}
          {activeJob && isProcessing && (
            <div className="bg-white border border-[#FCD8B3] rounded-2xl p-6 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center space-x-2.5">
                  <Loader2 className="w-5 h-5 text-[#F28C28] animate-spin" />
                  <div>
                    <h3 className="text-sm font-extrabold text-[#171717]">
                      Processing {activeJob.title}
                    </h3>
                    <p className="text-xs text-[#525252]">
                      {activeJob.progress_message || `Stage: ${activeJob.status.replace('_', ' ')} (${Math.round(activeJob.progress_pct)}%)`}
                    </p>
                  </div>
                </div>
                <span className="text-sm font-mono font-extrabold text-[#F28C28]">
                  {Math.round(activeJob.progress_pct)}%
                </span>
              </div>

              <div className="w-full h-2.5 bg-[#FAF7F2] rounded-full overflow-hidden border border-[#E5E0D8]">
                <div
                  className="h-full bg-[#F28C28] transition-all duration-300"
                  style={{ width: `${Math.max(4, Math.min(100, activeJob.progress_pct))}%` }}
                />
              </div>

              <div className="grid grid-cols-5 gap-2 text-[10px]">
                {PIPELINE_STAGES.map((st, idx) => {
                  const activeIdx = PIPELINE_STAGES.findIndex((s) => s.key === activeJob.status);
                  const done = idx < activeIdx;
                  const current = idx === activeIdx;
                  return (
                    <div
                      key={st.key}
                      className={`px-2 py-1.5 rounded-lg border text-center font-bold ${
                        done
                          ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                          : current
                          ? 'bg-[#FEF3E8] border-[#F28C28] text-[#C8640C]'
                          : 'bg-[#FAF7F2] border-[#E5E0D8] text-[#8C857A]'
                      }`}
                    >
                      {st.label}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Failed State */}
          {activeJob && activeJob.status === 'failed' && !forceConfigView && (
            <div className="bg-red-50 border border-red-200 rounded-2xl p-5 space-y-3">
              <div className="flex items-start space-x-2.5">
                <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
                <div>
                  <h3 className="text-sm font-extrabold text-red-800">Analysis Failed</h3>
                  <p className="text-xs text-red-700 mt-1 font-mono break-all">
                    {activeJob.error || 'Unknown pipeline error.'}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setForceConfigView(true)}
                className="px-3.5 py-1.5 rounded-lg bg-white border border-red-200 text-xs font-bold text-red-700 hover:bg-red-100 transition"
              >
                Adjust Settings &amp; Retry
              </button>
            </div>
          )}

          {/* Stage 2: Team Selection & Calibration */}
          {activeJob && !isProcessing && (activeJob.status === 'uploaded' || activeJob.status === 'failed' || forceConfigView) && (
            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E0D8] pb-3">
                <div>
                  <h3 className="text-sm font-extrabold text-[#171717]">
                    2. Select Home Team &amp; Pitch Calibration
                  </h3>
                  <p className="text-xs text-[#525252]">
                    {activeJob.title}
                    {activeJob.video_meta
                      ? ` • ${activeJob.video_meta.width}×${activeJob.video_meta.height} @ ${activeJob.video_meta.fps} fps (${activeJob.video_meta.duration_s}s)`
                      : ''}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {useYolo && (
                    <div className="inline-flex rounded-lg bg-[#FAF7F2] border border-[#E5E0D8] p-0.5">
                      {([
                        { id: 'yolov8n.pt', label: 'Fast (YOLOv8n)' },
                        { id: 'yolov8s.pt', label: 'Accurate (YOLOv8s)' },
                      ] as const).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => setYoloModel(opt.id)}
                          title="Better for small balls & wide angles; slower on CPU"
                          className={`px-2 py-1 rounded-md text-[10px] font-bold transition ${
                            yoloModel === opt.id
                              ? 'bg-[#171717] text-[#F5F0E6]'
                              : 'text-[#525252] hover:text-[#171717]'
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  )}
                  <span className="text-[10px] font-bold px-2.5 py-1 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] text-[#525252]">
                    Detector: {activeJob.detector_backend || 'auto'}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
                {/* Preview Image with Cluster Sample Boxes + Optional 4-Point Calibration */}
                <div className="xl:col-span-7 space-y-2.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-bold text-[#171717]">
                      {autoCalibration
                        ? 'Preview Frame (auto-detected jersey clusters)'
                        : `Click 4 pitch corners (${calCornersNorm.length}/4)`}
                    </span>
                    {!autoCalibration && calCornersNorm.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setCalCornersNorm([])}
                        className="inline-flex items-center space-x-1 text-[11px] font-bold text-[#F28C28] hover:underline"
                      >
                        <RotateCcw className="w-3 h-3" />
                        <span>Reset corners</span>
                      </button>
                    )}
                  </div>

                  <div
                    ref={previewContainerRef}
                    onClick={handlePreviewClick}
                    className={`relative w-full rounded-xl overflow-hidden border bg-[#171717] ${
                      !autoCalibration ? 'cursor-crosshair border-[#F28C28]' : 'border-[#E5E0D8]'
                    }`}
                  >
                    <img
                      src={`${getVideoPreviewUrl(activeJob.job_id)}?t=${previewVersion}`}
                      alt="Video preview frame"
                      className="w-full h-auto block select-none pointer-events-none"
                    />
                    <svg
                      viewBox="0 0 1 1"
                      preserveAspectRatio="none"
                      className="absolute inset-0 w-full h-full pointer-events-none"
                    >
                      {/* Cluster bounding boxes */}
                      {activeJob.clusters.map((cluster) => {
                        const isHome = cluster.cluster_id === homeClusterId;
                        return cluster.sample_boxes.map((sb, idx) => {
                          const [x1, y1, x2, y2] = sb.box_norm;
                          return (
                            <rect
                              key={`c${cluster.cluster_id}-b${idx}`}
                              x={x1}
                              y={y1}
                              width={Math.max(0.005, x2 - x1)}
                              height={Math.max(0.005, y2 - y1)}
                              fill="none"
                              stroke={cluster.hex_color}
                              strokeWidth={isHome ? 0.006 : 0.003}
                              strokeDasharray={isHome ? undefined : '0.012,0.008'}
                              opacity={isHome ? 0.95 : 0.75}
                            />
                          );
                        });
                      })}

                      {/* 4-point calibration overlay */}
                      {!autoCalibration && calCornersNorm.length > 1 && (
                        <polygon
                          points={calCornersNorm.map(([x, y]) => `${x},${y}`).join(' ')}
                          fill="rgba(242,140,40,0.16)"
                          stroke="#F28C28"
                          strokeWidth="0.004"
                        />
                      )}
                      {!autoCalibration &&
                        calCornersNorm.map(([x, y], idx) => (
                          <g key={`pin-${idx}`}>
                            <circle
                              cx={x}
                              cy={y}
                              r="0.016"
                              fill="#F28C28"
                              stroke="#ffffff"
                              strokeWidth="0.004"
                            />
                            <text
                              x={x}
                              y={y + 0.006}
                              fill="#ffffff"
                              fontSize="0.022"
                              fontWeight="bold"
                              textAnchor="middle"
                            >
                              {idx + 1}
                            </text>
                          </g>
                        ))}
                    </svg>
                  </div>

                  {/* Calibration Mode Controls */}
                  <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="flex items-center space-x-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={autoCalibration}
                          onChange={(e) => {
                            const useAuto = e.target.checked;
                            setAutoCalibration(useAuto);
                            if (useAuto) {
                              setCalCornersNorm([]);
                              setClearManualCalibration(true);
                            } else {
                              setClearManualCalibration(false);
                            }
                          }}
                          className="accent-[#F28C28] w-4 h-4"
                        />
                        <Crosshair className="w-4 h-4 text-[#F28C28]" />
                        <span className="text-xs font-bold text-[#171717]">
                          Use Auto Calibration (recommended for quick run)
                        </span>
                      </label>
                      {!autoCalibration && calCornersNorm.length === 4 && (
                        <div className="flex items-center gap-2">
                          <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 text-[10px] font-bold">
                            Manual 4-Point Calibration Active
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setCalCornersNorm([]);
                              setAutoCalibration(true);
                              setClearManualCalibration(true);
                            }}
                            className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-lg bg-white border border-[#E5E0D8] hover:border-[#F28C28] text-[10px] font-bold text-[#171717] transition"
                          >
                            <RotateCcw className="w-3 h-3 text-[#F28C28]" />
                            <span>Reset to Auto-Calibration</span>
                          </button>
                        </div>
                      )}
                    </div>
                    {!autoCalibration && (
                      <div className="pt-2 border-t border-[#E5E0D8] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <span className="text-[11px] text-[#525252]">
                          Click corners clockwise (TL → TR → BR → BL) mapped to:
                        </span>
                        <select
                          value={pitchPresetKey}
                          onChange={(e) => setPitchPresetKey(e.target.value)}
                          className="px-2.5 py-1.5 rounded-lg bg-white border border-[#E5E0D8] text-xs font-semibold text-[#171717]"
                        >
                          {Object.entries(PITCH_PRESETS).map(([k, preset]) => (
                            <option key={k} value={k}>
                              {preset.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                  </div>
                </div>

                {/* Right Controls: Home Team Swatches, Defending Side, Goal Timestamp */}
                <div className="xl:col-span-5 space-y-4">
                  {/* Team Cluster Selection */}
                  <div className="space-y-2">
                    <h4 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
                      Pick Home Team Jersey Colour
                    </h4>
                    {activeJob.clusters.length === 0 ? (
                      <div className="p-3 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-xs text-[#525252]">
                        No player clusters detected on preview frame. You can still run analysis with default clustering.
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 gap-2.5">
                        {activeJob.clusters.map((cluster) => {
                          const cid = cluster.cluster_id === 1 ? 1 : 0;
                          const isHome = homeClusterId === cid;
                          return (
                            <button
                              key={cluster.cluster_id}
                              type="button"
                              onClick={() => {
                                if (cid !== homeClusterId) {
                                  setHomeClusterId(cid);
                                  // Auto-flip suggested defending goal so newly selected Home Team defends its opposite end
                                  setHomeDefendingSide((prev) => (prev === 'left' ? 'right' : 'left'));
                                  setScannedMoments([]);
                                  setScanMessage(null);
                                }
                              }}
                              className={`p-3 rounded-xl border text-left flex items-center justify-between transition ${
                                isHome
                                  ? 'bg-[#FEF3E8] border-[#F28C28] ring-1 ring-[#F28C28]/40 shadow-sm'
                                  : 'bg-white border-[#E5E0D8] hover:border-[#F28C28]/50'
                              }`}
                            >
                              <div className="flex items-center space-x-3">
                                <span
                                  className="w-10 h-10 rounded-xl border border-black/15 shadow-inner shrink-0"
                                  style={{ backgroundColor: cluster.hex_color }}
                                />
                                <div>
                                  <div className="text-xs font-extrabold text-[#171717]">
                                    Cluster {cluster.cluster_id} ({cluster.hex_color.toUpperCase()})
                                  </div>
                                  <div className="text-[11px] text-[#525252]">
                                    {cluster.sample_count} players detected
                                  </div>
                                </div>
                              </div>
                              <span
                                className={`text-[10px] font-extrabold uppercase px-2 py-0.5 rounded-full border ${
                                  isHome
                                    ? 'bg-[#F28C28] text-white border-[#F28C28]'
                                    : 'bg-[#FAF7F2] text-[#525252] border-[#E5E0D8]'
                                }`}
                              >
                                {isHome ? 'Home Team' : 'Away Team'}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Multi-Minute Team-Specific Moment Scanner */}
                  {activeJob.clusters.length >= 2 && (
                    <div className="space-y-2">
                      <button
                        type="button"
                        disabled={scanningMoments}
                        onClick={handleScanDefendingMoments}
                        className="w-full inline-flex items-center justify-center space-x-2 px-3 py-2 rounded-xl bg-[#FAF7F2] hover:bg-[#FEF3E8] border border-[#E5E0D8] hover:border-[#F28C28] disabled:opacity-60 text-xs font-extrabold text-[#171717] transition"
                      >
                        {scanningMoments ? (
                          <>
                            <Loader2 className="w-3.5 h-3.5 text-[#F28C28] animate-spin" />
                            <span>Scanning video for Home defending moments...</span>
                          </>
                        ) : (
                          <>
                            <Search className="w-3.5 h-3.5 text-[#F28C28]" />
                            <span>Find Moments Where Home Defends</span>
                          </>
                        )}
                      </button>

                      {scanMessage && (
                        <p className="text-[11px] text-[#525252] px-1">{scanMessage}</p>
                      )}

                      {scannedMoments.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {scannedMoments.map((m) => {
                            const isPicked =
                              Math.abs(clipStartS - m.start_time_s) < 0.2 &&
                              Math.abs(clipEndS - m.end_time_s) < 0.2;
                            return (
                              <button
                                key={m.moment_id}
                                type="button"
                                onClick={() => handleApplyMoment(m)}
                                title={`${m.label} (pressure ${m.pressure_score.toFixed(0)}/100)`}
                                className={`px-2.5 py-1.5 rounded-lg border text-[10px] font-bold transition text-left ${
                                  isPicked
                                    ? 'bg-[#171717] text-[#F5F0E6] border-[#171717]'
                                    : 'bg-white hover:bg-[#FEF3E8] text-[#171717] border-[#E5E0D8] hover:border-[#F28C28]'
                                }`}
                              >
                                <span className="font-mono">{m.timestamp_range_label}</span>
                                <span className={isPicked ? 'text-[#FCD8B3] ml-1.5' : 'text-[#C8640C] ml-1.5'}>
                                  • {m.inferred_home_defending_side === 'left' ? 'Left Goal' : 'Right Goal'}
                                </span>
                                <span className={isPicked ? 'text-[#A39E93] ml-1.5' : 'text-[#525252] ml-1.5'}>
                                  ({m.pressure_score.toFixed(0)})
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Home Defending Goal Toggle */}
                  <div className="space-y-2">
                    <h4 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
                      Home Defending Goal
                    </h4>
                    <div className="grid grid-cols-2 gap-2">
                      {([
                        { id: 'left', label: 'Left (x=0m)' },
                        { id: 'right', label: 'Right (x=105m)' },
                      ] as const).map((side) => {
                        const active = homeDefendingSide === side.id;
                        return (
                          <button
                            key={side.id}
                            type="button"
                            onClick={() => setHomeDefendingSide(side.id)}
                            className={`px-3 py-2 rounded-xl border text-xs font-bold transition ${
                              active
                                ? 'bg-[#171717] text-[#F5F0E6] border-[#171717]'
                                : 'bg-white text-[#525252] border-[#E5E0D8] hover:text-[#171717]'
                            }`}
                          >
                            {side.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Optional Goal Timestamp Picker */}
                  <div className="space-y-2 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                    <div className="flex items-center justify-between">
                      <h4 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
                        Opponent Goal Time (Optional)
                      </h4>
                      {goalTimestampS !== null && (
                        <button
                          type="button"
                          onClick={() => setGoalTimestampS(null)}
                          className="text-[10px] font-bold text-[#F28C28] hover:underline"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                    <video
                      ref={miniVideoRef}
                      src={getVideoSourceUrl(activeJob.job_id)}
                      controls
                      preload="metadata"
                      className="w-full rounded-lg bg-black max-h-[150px]"
                    />
                    <div className="grid grid-cols-3 gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          const t = Math.round((miniVideoRef.current?.currentTime ?? 0) * 100) / 100;
                          setClipStartS(t);
                          if (clipEndS <= t) setClipEndS(Math.min(activeJob.video_meta?.duration_s ?? t + 25, t + 25));
                        }}
                        className="px-2 py-1.5 rounded-lg bg-white hover:bg-[#FEF3E8] border border-[#E5E0D8] text-[10px] font-bold text-[#171717] transition"
                      >
                        Set Clip Start
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          const t = Math.round((miniVideoRef.current?.currentTime ?? 0) * 100) / 100;
                          setClipEndS(t);
                        }}
                        className="px-2 py-1.5 rounded-lg bg-white hover:bg-[#FEF3E8] border border-[#E5E0D8] text-[10px] font-bold text-[#171717] transition"
                      >
                        Set Clip End
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          const t = miniVideoRef.current?.currentTime ?? 0;
                          setGoalTimestampS(Math.round(t * 100) / 100);
                        }}
                        className="inline-flex items-center justify-center space-x-1 px-2 py-1.5 rounded-lg bg-white hover:bg-[#FEF3E8] border border-[#E5E0D8] text-[10px] font-bold text-[#171717] transition"
                      >
                        <Flag className="w-3 h-3 text-[#F28C28]" />
                        <span>Set Goal</span>
                      </button>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10px] font-mono text-[#525252] px-0.5">
                      <span>Window: <strong className="text-[#171717]">{formatMatchTime(clipStartS)} → {formatMatchTime(clipEndS)}</strong> ({Math.max(0, clipEndS - clipStartS).toFixed(1)}s)</span>
                      <span>Goal: <strong className="text-[#171717]">{goalTimestampS !== null ? formatMatchTime(goalTimestampS) : 'Auto'}</strong></span>
                    </div>
                    <button
                      type="button"
                      disabled={refreshingPreview}
                      onClick={handleDetectTeamsOnWindow}
                      className="w-full inline-flex items-center justify-center space-x-1.5 px-3 py-1.5 rounded-lg bg-[#171717] hover:bg-[#2a2a2a] disabled:opacity-60 text-[#F5F0E6] text-[11px] font-bold transition"
                    >
                      {refreshingPreview ? (
                        <>
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-[#F28C28]" />
                          <span>Detecting Teams...</span>
                        </>
                      ) : (
                        <>
                          <Crosshair className="w-3.5 h-3.5 text-[#F28C28]" />
                          <span>Detect Teams on Selected Clip</span>
                        </>
                      )}
                    </button>
                  </div>

                  {/* Phase 15: Multi-Goal Conceded Queue (1–5 goals in one video) */}
                  <div className="space-y-2 bg-white border border-[#E5E0D8] rounded-xl p-3">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <h4 className="text-xs font-extrabold uppercase tracking-wider text-[#525252]">
                        Goals Conceded by Home Team ({queuedGoals.length}/5)
                      </h4>
                      <div className="flex items-center gap-1.5">
                        {scannedMoments.length >= 2 && (
                          <button
                            type="button"
                            onClick={() => {
                              const top = scannedMoments.slice(0, 3);
                              setQueuedGoals(
                                top.map((m, idx) => ({
                                  id: `mg_scan_${m.moment_id}`,
                                  label: `Goal ${idx + 1}`,
                                  clip_start_s: m.start_time_s,
                                  clip_end_s: m.end_time_s,
                                  goal_timestamp_s: m.suggested_goal_time_s,
                                  home_defending_side: m.inferred_home_defending_side,
                                }))
                              );
                            }}
                            className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C] hover:bg-[#FDE6C9] transition"
                          >
                            Select Top {Math.min(3, scannedMoments.length)} Moments
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={queuedGoals.length >= 5 || clipEndS <= clipStartS}
                          onClick={() => {
                            const gTime =
                              goalTimestampS !== null && goalTimestampS >= clipStartS && goalTimestampS <= clipEndS
                                ? goalTimestampS
                                : Math.round(((clipStartS + clipEndS) / 2) * 100) / 100;
                            setQueuedGoals((prev) => [
                              ...prev,
                              {
                                id: `mg_${Date.now()}`,
                                label: `Goal ${prev.length + 1}`,
                                clip_start_s: clipStartS,
                                clip_end_s: clipEndS,
                                goal_timestamp_s: gTime,
                                home_defending_side: homeDefendingSide,
                              },
                            ]);
                          }}
                          className="inline-flex items-center space-x-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#171717] text-[#F5F0E6] disabled:opacity-40 transition"
                        >
                          <Plus className="w-3 h-3 text-[#F28C28]" />
                          <span>Add Current Window</span>
                        </button>
                      </div>
                    </div>

                    {queuedGoals.length === 0 ? (
                      <p className="text-[11px] text-[#8C857A]">
                        Optional: add multiple goals conceded in this highlight clip (up to 5) to analyze them together.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-1.5">
                        {queuedGoals.map((g, idx) => (
                          <div
                            key={g.id}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#FAF7F2] border border-[#E5E0D8] text-[10px] font-bold text-[#171717]"
                          >
                            <span className="text-[#C8640C]">Goal {idx + 1}</span>
                            <span className="font-mono text-[#525252]">
                              {formatMatchTime(g.clip_start_s)}–{formatMatchTime(g.clip_end_s)}
                            </span>
                            <button
                              type="button"
                              onClick={() => setQueuedGoals((prev) => prev.filter((item) => item.id !== g.id))}
                              className="text-[#8C857A] hover:text-red-600 font-extrabold px-0.5"
                              title="Remove goal"
                            >
                              ×
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Primary CTA */}
                  <button
                    type="button"
                    disabled={startingAnalysis}
                    onClick={handleStartAnalysis}
                    className="w-full inline-flex items-center justify-center space-x-2 px-5 py-3 rounded-xl bg-[#F28C28] hover:bg-[#E07B18] disabled:opacity-60 text-white text-sm font-extrabold shadow-sm transition"
                  >
                    {startingAnalysis ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        <span>Starting Analysis...</span>
                      </>
                    ) : (
                      <>
                        <CheckCircle2 className="w-4 h-4" />
                        <span>
                          {queuedGoals.length >= 2
                            ? `Analyze All ${queuedGoals.length} Goals Conceded`
                            : 'Analyze Home Team Mistakes'}
                        </span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Stage 3: Split-Screen Mistake Analysis View */}
          {showSplitView && activeJob && (
            <div className="space-y-4">
              {/* Phase 15: Prominent Conceded Goals Bar for Multi-Goal Videos */}
              {isMultiGoalReady && (
                <div className="flex flex-wrap items-center gap-2 bg-white border border-[#E5E0D8] rounded-2xl p-2.5 shadow-sm">
                  <button
                    type="button"
                    onClick={() => setActiveMultiGoalView('summary')}
                    className={`px-3 py-1.5 rounded-xl text-xs font-extrabold transition whitespace-nowrap ${
                      activeMultiGoalView === 'summary'
                        ? 'bg-[#171717] text-[#F5F0E6]'
                        : 'bg-[#FAF7F2] text-[#525252] hover:text-[#171717]'
                    }`}
                  >
                    All {multiGoalEntries.length} Goals Summary
                  </button>
                  {multiGoalEntries.map((g) => (
                    <button
                      key={g.child_job_id}
                      type="button"
                      onClick={() => setActiveMultiGoalView(g.goal_number)}
                      className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition whitespace-nowrap ${
                        activeMultiGoalView === g.goal_number
                          ? 'bg-[#F28C28] text-white border-[#F28C28]'
                          : 'bg-white text-[#171717] border-[#E5E0D8] hover:border-[#F28C28]'
                      }`}
                    >
                      Goal {g.goal_number} ({formatMatchTime(g.goal_timestamp_s)})
                    </button>
                  ))}
                </div>
              )}

              {/* All N Goals Plain-English Summary Cards */}
              {isMultiGoalReady && activeMultiGoalView === 'summary' && (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                  {multiGoalEntries.map((g) => (
                    <div
                      key={g.child_job_id}
                      className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm flex flex-col justify-between gap-3"
                    >
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-extrabold text-[#171717]">
                            Goal {g.goal_number} Conceded ({formatMatchTime(g.goal_timestamp_s)})
                          </span>
                          <span
                            className={`text-[9px] font-bold uppercase px-2 py-0.5 rounded-full border ${
                              g.status === 'ready'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                : 'bg-red-50 text-red-700 border-red-200'
                            }`}
                          >
                            {g.status}
                          </span>
                        </div>
                        <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 space-y-1.5 text-xs">
                          <p>
                            <strong className="text-red-700">The 1 Mistake:</strong>{' '}
                            <span className="text-[#171717]">{g.one_line_story || g.mistake_title_plain || 'Analysis ready.'}</span>
                          </p>
                          {g.why_opponent_scored && (
                            <p>
                              <strong className="text-[#C8640C]">Why Opponent Scored:</strong>{' '}
                              <span className="text-[#3F3F46]">{g.why_opponent_scored}</span>
                            </p>
                          )}
                          {g.simple_fix && (
                            <p>
                              <strong className="text-emerald-700">Fix:</strong>{' '}
                              <span className="text-[#3F3F46]">{g.simple_fix}</span>
                            </p>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={g.status !== 'ready'}
                        onClick={() => setActiveMultiGoalView(g.goal_number)}
                        className="w-full inline-flex items-center justify-center space-x-1.5 px-3 py-2 rounded-xl bg-[#171717] hover:bg-[#2a2a2a] disabled:opacity-40 text-[#F5F0E6] text-xs font-bold transition"
                      >
                        <Play className="w-3.5 h-3.5 text-[#F28C28]" />
                        <span>Watch Goal {g.goal_number} Replay &amp; Fix</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* Metadata bar + Video/Pitch/Panel shown when viewing single goal or selected child goal */}
              {(!isMultiGoalReady || activeMultiGoalView !== 'summary') && (
              <>
              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                <span className="px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 font-bold">
                  READY • vid_{activeJob.job_id}
                </span>
                <span className="px-2.5 py-1 rounded-full bg-white border border-[#E5E0D8] text-[#525252]">
                  {trackingFrames.length} frames
                </span>
                <span className="px-2.5 py-1 rounded-full bg-white border border-[#E5E0D8] text-[#525252]">
                  Detector: {activeJob.detector_backend || 'auto'}
                </span>
                {activeJob.tracking_quality && (
                  <span
                    className="px-2.5 py-1 rounded-full bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C] font-bold"
                    title={`Zoom range: ${activeJob.tracking_quality.zoom_range?.[0]?.toFixed(2) ?? '1.00'}x–${activeJob.tracking_quality.zoom_range?.[1]?.toFixed(2) ?? '1.00'}x • Max shift: ${activeJob.tracking_quality.max_cumulative_shift_px ?? 0}px • Ball det/ROI/Kalman: ${activeJob.tracking_quality.ball_detected_frames}/${activeJob.tracking_quality.ball_roi_recovered_frames}/${activeJob.tracking_quality.ball_kalman_bridged_frames}`}
                  >
                    Pan/Zoom Stabilized • Ball {activeJob.tracking_quality.ball_coverage_pct.toFixed(0)}%
                  </span>
                )}
                {activeJob.calibration && (
                  <span
                    className={`px-2.5 py-1 rounded-full border ${
                      activeJob.calibration.is_fallback
                        ? 'bg-[#FEF3E8] border-[#FCD8B3] text-[#C8640C]'
                        : 'bg-white border-[#E5E0D8] text-[#171717]'
                    }`}
                  >
                    {activeJob.calibration.is_fallback ? 'Auto trapezoid calibration' : `Custom Homography (RMSE ${activeJob.calibration.reprojection_error_m ?? '—'}m)`}
                  </span>
                )}
                {mistakesAnalysis?.player_role_labels &&
                  Object.keys(mistakesAnalysis.player_role_labels).length > 0 && (
                    <span
                      className="px-2.5 py-1 rounded-full bg-white border border-[#E5E0D8] text-[#525252] font-sans font-medium"
                      title="Spatial roles are inferred from each player's median position inside the analyzed clip window, not official team sheets."
                    >
                      Roles inferred from clip positioning
                    </span>
                  )}
              </div>

              {activeJob.tracking_quality?.calibration_warning && (
                <div className="flex items-start space-x-2 rounded-xl border border-[#FCD8B3] bg-[#FEF3E8] px-3 py-2 text-xs text-[#8A4608]">
                  <AlertCircle className="w-4 h-4 text-[#F28C28] shrink-0 mt-0.5" />
                  <span>{activeJob.tracking_quality.calibration_warning}</span>
                </div>
              )}

              {/* Left Video + Right TacticalPitch */}
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                {/* Left Pane: Video + Aligned SVG Pixel Box Overlay */}
                <div className="bg-white border border-[#E5E0D8] rounded-2xl p-3 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-xs px-1">
                    <span className="font-extrabold text-[#171717]">Synced Match Video</span>
                    <span className="font-mono text-[11px] text-[#525252]">
                      {currentFrame ? (
                        <>
                          <strong className="text-[#171717]">{formatMatchTime(currentFrame.time_s)}</strong>
                          <span className="text-[9px] text-[#8C857A] ml-1.5">f{currentFrame.frame}</span>
                        </>
                      ) : (
                        'Loading...'
                      )}
                    </span>
                  </div>
                  <div className="relative w-full rounded-xl overflow-hidden bg-black">
                    <video
                      ref={mainVideoRef}
                      src={getVideoSourceUrl(activeJob.job_id)}
                      controls
                      onLoadedMetadata={(e) => {
                        updateVideoRenderBox();
                        const targetStart = activeJob.clip_window?.start_time_s ?? trackingFrames[0]?.time_s;
                        if (targetStart !== undefined && targetStart > 0) {
                          try {
                            e.currentTarget.currentTime = targetStart;
                          } catch {
                            // Ignore seek errors
                          }
                        }
                      }}
                      onPlay={startVideoRaf}
                      onPause={stopVideoRaf}
                      onEnded={stopVideoRaf}
                      onTimeUpdate={handleMainVideoTimeUpdate}
                      onSeeked={handleMainVideoTimeUpdate}
                      className="w-full h-auto block max-h-[540px] object-contain mx-auto"
                    />
                    {/* Non-blocking bottom-aligned bar when outside analyzed clip window */}
                    {isOutsideAnalyzedWindow && analyzedWindow && (
                      <div className="absolute bottom-12 inset-x-3 flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl bg-[#171717]/88 backdrop-blur-sm border border-[#F28C28]/70 shadow-lg pointer-events-auto">
                        <span className="text-[11px] font-medium text-[#F5F0E6]">
                          Outside analyzed clip ({formatMatchTime(analyzedWindow.start_time_s)}–{formatMatchTime(analyzedWindow.end_time_s)})
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              const vid = mainVideoRef.current;
                              if (vid) {
                                vid.currentTime = analyzedWindow.start_time_s;
                                setVideoTimeS(analyzedWindow.start_time_s);
                              }
                            }}
                            className="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-[#F5F0E6] text-[10px] font-bold transition"
                          >
                            Jump to Analyzed Clip ({formatMatchTime(analyzedWindow.start_time_s)}–{formatMatchTime(analyzedWindow.end_time_s)})
                          </button>
                          <button
                            type="button"
                            onClick={handleReSliceAroundCurrent}
                            className="px-2.5 py-1 rounded-lg bg-[#F28C28] hover:bg-[#E07B18] text-white text-[10px] font-bold transition"
                          >
                            Analyze Around Current Time ({formatMatchTime(videoTimeS)})
                          </button>
                        </div>
                      </div>
                    )}
                    {/* Letterbox-locked SVG Bounding Box Overlay + Culprit Spotlight */}
                    {!isOutsideAnalyzedWindow && currentFrame?.pixel_boxes_norm && (
                      <svg
                        viewBox="0 0 1 1"
                        preserveAspectRatio="none"
                        className="absolute pointer-events-none"
                        style={
                          videoRenderBox
                            ? {
                                left: videoRenderBox.left,
                                top: videoRenderBox.top,
                                width: videoRenderBox.width,
                                height: videoRenderBox.height,
                              }
                            : { inset: 0, width: '100%', height: '100%' }
                        }
                      >
                        {Object.entries(currentFrame.pixel_boxes_norm).map(([pid, box]) => {
                          if (!box || box.length < 4) return null;
                          const [x1, y1, x2, y2] = box;
                          const isHome = pid.startsWith('Home_');
                          const isOfficial = pid.startsWith('Official_');
                          const isCulprit = !isOfficial && culpritIds.has(pid);
                          const jersey = pid.split('_').pop() || '';
                          const framePlayer = [...currentFrame.home_players, ...currentFrame.away_players].find(
                            (p) => p.player_id === pid
                          );
                          const roleInfo = mistakesAnalysis?.player_role_labels?.[pid];
                          const shortTag = isOfficial
                            ? 'REF'
                            : framePlayer?.short_role || roleInfo?.short_code || `${isHome ? 'H' : 'A'}${jersey}`;
                          const fullLabel = framePlayer?.display_label || roleInfo?.full_label || `${isHome ? 'Home' : 'Away'} #${jersey}`;
                          const culpritCallout = `KEY ERROR • ${fullLabel}`;
                          const calloutW = Math.min(0.42, Math.max(0.2, culpritCallout.length * 0.0115));
                          const tagW = Math.max(0.038, shortTag.length * 0.013 + 0.012);
                          const cx = (x1 + x2) / 2;
                          const cy = (y1 + y2) / 2;
                          const stroke = isOfficial
                            ? '#94a3b8'
                            : isCulprit
                              ? '#ef4444'
                              : isHome
                                ? (selectedHomeCluster?.hex_color || '#3b82f6')
                                : '#94a3b8';
                          const strokeWidth = isCulprit ? 0.0085 : isOfficial ? 0.002 : 0.0028;

                          return (
                            <g key={pid} opacity={isOfficial ? 0.45 : 1}>
                              {isCulprit && (
                                <ellipse
                                  cx={cx}
                                  cy={cy}
                                  rx={Math.max(0.032, (x2 - x1) * 0.9)}
                                  ry={Math.max(0.055, (y2 - y1) * 0.72)}
                                  fill="rgba(239, 68, 68, 0.18)"
                                  stroke="#ef4444"
                                  strokeWidth="0.004"
                                  strokeDasharray="0.012,0.008"
                                  className="animate-pulse"
                                />
                              )}
                              <rect
                                x={x1}
                                y={y1}
                                width={Math.max(0.005, x2 - x1)}
                                height={Math.max(0.005, y2 - y1)}
                                fill={isCulprit ? 'rgba(239, 68, 68, 0.24)' : 'none'}
                                stroke={stroke}
                                strokeWidth={strokeWidth}
                                className={isCulprit ? 'animate-pulse' : undefined}
                              />
                              {isCulprit ? (
                                <g>
                                  <rect
                                    x={Math.max(0.005, Math.min(0.995 - calloutW, cx - calloutW / 2))}
                                    y={Math.max(0.008, y1 - 0.052)}
                                    width={calloutW}
                                    height={0.04}
                                    rx={0.008}
                                    fill="#171717"
                                    stroke="#ef4444"
                                    strokeWidth="0.003"
                                  />
                                  <text
                                    x={Math.max(0.005 + calloutW / 2, Math.min(0.995 - calloutW / 2, cx))}
                                    y={Math.max(0.034, y1 - 0.025)}
                                    fill="#F5F0E6"
                                    fontSize="0.019"
                                    fontWeight="bold"
                                    fontFamily="sans-serif"
                                    textAnchor="middle"
                                  >
                                    {culpritCallout}
                                  </text>
                                </g>
                              ) : (
                                <g>
                                  <rect
                                    x={x1}
                                    y={Math.max(0, y1 - 0.032)}
                                    width={tagW}
                                    height={0.028}
                                    rx={0.006}
                                    fill={isOfficial ? '#64748b' : isHome ? '#1d4ed8' : '#171717'}
                                    opacity={isOfficial ? 0.72 : 0.82}
                                  />
                                  <text
                                    x={x1 + tagW / 2}
                                    y={Math.max(0.02, y1 - 0.011)}
                                    fill="#ffffff"
                                    fontSize="0.0165"
                                    fontWeight="bold"
                                    fontFamily="monospace"
                                    textAnchor="middle"
                                  >
                                    {shortTag}
                                  </text>
                                </g>
                              )}
                            </g>
                          );
                        })}
                      </svg>
                    )}
                  </div>

                  {/* Analyst Playback Speed & Frame Step Controls */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 px-0.5">
                    <div className="inline-flex items-center gap-1 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-0.5">
                      {([0.25, 0.5, 1] as const).map((rate) => (
                        <button
                          key={rate}
                          type="button"
                          onClick={() => handleChangePlaybackRate(rate)}
                          className={`px-2 py-1 rounded-lg text-[10px] font-mono font-bold transition ${
                            playbackRate === rate
                              ? 'bg-[#171717] text-[#F5F0E6]'
                              : 'text-[#525252] hover:text-[#171717]'
                          }`}
                        >
                          {rate}x
                        </button>
                      ))}
                    </div>
                    <div className="inline-flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => handleStepFrame(-1)}
                        className="px-2 py-1 rounded-lg bg-[#FAF7F2] hover:bg-[#FEF3E8] border border-[#E5E0D8] text-[10px] font-mono font-bold text-[#171717] transition"
                        title="Step back 1 frame (ArrowLeft)"
                      >
                        -1f
                      </button>
                      <button
                        type="button"
                        onClick={() => handleStepFrame(1)}
                        className="px-2 py-1 rounded-lg bg-[#FAF7F2] hover:bg-[#FEF3E8] border border-[#E5E0D8] text-[10px] font-mono font-bold text-[#171717] transition"
                        title="Step forward 1 frame (ArrowRight)"
                      >
                        +1f
                      </button>
                      <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] text-[9px] text-[#525252] font-medium ml-1 whitespace-nowrap">
                        Space: Play/Pause · ←/→: ±1f · 1–4: Chapters
                      </span>
                    </div>
                  </div>

                  {/* Interactive Mistake Pin Bar (Key Moments Strip) directly below video */}
                  {mistakesAnalysis?.simple_summary?.story_chapters?.length ? (
                    <div className="pt-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {mistakesAnalysis.simple_summary.story_chapters.map((ch) => {
                          const linkedMistake = ch.highlight_mistake_type
                            ? mistakesAnalysis.mistakes.find((m) => m.mistake_type === ch.highlight_mistake_type) ?? null
                            : null;
                          const isActive = activeChapterStep === ch.step;
                          const shortLabel = ch.title.replace(/^\d+\.\s*/, '');
                          const pinLabels = ['Setup', 'Key Mistake', 'Scorer Free', 'Ghost Fix'];
                          const label = pinLabels[ch.step - 1] || shortLabel;

                          return (
                            <button
                              key={`pin-${ch.step}`}
                              type="button"
                              onClick={() => handleSelectChapter(ch.step, ch.frame, ch.time_s, linkedMistake)}
                              className={`flex-1 min-w-[100px] sm:min-w-[115px] inline-flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-xl border text-[11px] font-bold transition ${
                                isActive
                                  ? 'bg-[#171717] text-[#F5F0E6] border-[#F28C28] shadow-sm'
                                  : 'bg-[#FAF7F2] hover:bg-[#FEF3E8] text-[#171717] border-[#E5E0D8] hover:border-[#F28C28]'
                              }`}
                            >
                              <span className="inline-flex items-center space-x-1.5 truncate">
                                <span className={`font-mono text-[10px] ${isActive ? 'text-[#F28C28]' : 'text-[#C8640C]'}`}>
                                  {String(ch.step).padStart(2, '0')}
                                </span>
                                <span className="truncate">{label}</span>
                              </span>
                              <span className={`font-mono text-[10px] shrink-0 ${isActive ? 'text-[#FCD8B3]' : 'text-[#525252]'}`}>
                                {ch.time_label}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}
                </div>

                {/* Right Pane: TacticalPitch with Active Culprit & Ghost Fix */}
                <div className="bg-white border border-[#E5E0D8] rounded-2xl p-3 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-xs px-1">
                    <span className="font-extrabold text-[#171717]">Projected 2D Pitch &amp; Ghost Fix</span>
                    <button
                      type="button"
                      onClick={() => setShowPitchGuides((prev) => !prev)}
                      className={`text-[10px] font-bold px-2 py-0.5 rounded-full border transition ${
                        showPitchGuides
                          ? 'bg-[#171717] text-[#F5F0E6] border-[#171717]'
                          : 'bg-[#FAF7F2] text-[#525252] border-[#E5E0D8] hover:text-[#171717]'
                      }`}
                    >
                      {showPitchGuides ? 'Hide Guides' : 'Show Guides'}
                    </button>
                  </div>
                  <TacticalPitch
                    frame={currentFrame}
                    historyFrames={historyFrames}
                    selectedPlayerId={selectedPlayerId}
                    onSelectPlayer={(p) => setSelectedPlayerId(p.player_id)}
                    config={effectivePitchConfig}
                    activeMistake={activeMistake}
                    scorerApproach={mistakesAnalysis?.scorer_approach ?? null}
                    defendingGoalX={mistakesAnalysis?.defending_goal_x}
                  />
                </div>
              </div>

              {/* Bottom Section: Reused GoalMistakesPanel */}
              <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 sm:p-5 shadow-sm">
                <div className="border-b border-[#E5E0D8] pb-2.5 mb-3">
                  <h3 className="text-sm font-extrabold text-[#171717]">
                    Goal-Conceded Mistakes &amp; Counterfactual Ghost Fixes
                  </h3>
                  <p className="text-xs text-[#525252]">
                    Click any mistake card to pause the video, jump to the decisive frame, and highlight the culprit defender + Ghost fix on both panes.
                  </p>
                </div>
                <GoalMistakesPanel
                  analysis={mistakesAnalysis}
                  loading={analysisLoading}
                  error={analysisError}
                  defendingTeam="Home"
                  lockDefendingTeam={true}
                  homeJerseyHex={selectedHomeCluster?.hex_color}
                  sequenceId={activeSequenceId || `vid_${activeJob.job_id}`}
                  sequenceDefendingTeam="Home"
                  activeChapterStep={activeChapterStep}
                  onSelectChapter={handleSelectChapter}
                  onChangeDefendingTeam={() => {}}
                  activeMistake={activeMistake}
                  onSelectMistake={handleSelectMistake}
                  onJumpToFrame={handleJumpToFrame}
                  onClearMistake={() => {
                    setActiveMistake(null);
                    setActiveChapterStep(null);
                  }}
                />
              </div>
              </>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
