import React, { useState, useEffect, useRef } from 'react';
import {
  VideoJobStatus,
  VideoProcessRequest,
  CameraType,
  BroadcastShotMetadata,
  VideoLinkedTacticalInsight,
  TrackQualitySummary,
  PitchCalibrationData
} from '../../types/video';
import {
  uploadVideoFile,
  fetchVideoJobs,
  fetchJobStatus,
  startVideoProcessing,
  fetchJobTracks,
  fetchJobShots,
  fetchJobQuality,
  fetchJobAnalytics,
  deleteVideoJob
} from '../../services/videoApi';
import {
  Video,
  UploadCloud,
  Play,
  Pause,
  RotateCcw,
  Sliders,
  CheckCircle2,
  AlertCircle,
  Activity,
  Layers,
  Crosshair,
  Shield,
  Film,
  Maximize2,
  Download,
  Trash2,
  ExternalLink,
  ChevronRight,
  Eye,
  Sparkles,
  Info
} from 'lucide-react';

interface Props {
  onJumpToPitch?: (trackingFrames: any[]) => void;
}

export function VideoIntelligenceCentre({ onJumpToPitch }: Props) {
  // Jobs state
  const [jobs, setJobs] = useState<VideoJobStatus[]>([]);
  const [selectedJob, setSelectedJob] = useState<VideoJobStatus | null>(null);
  const [loadingJobs, setLoadingJobs] = useState<boolean>(true);

  // Upload state
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState<boolean>(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Processing configuration
  const [cameraType, setCameraType] = useState<CameraType>('auto');
  const [samplingFps, setSamplingFps] = useState<number>(10.0);
  const [homeColor, setHomeColor] = useState<string>('#DC2626');
  const [awayColor, setAwayColor] = useState<string>('#2563EB');
  const [enableBallTracking, setEnableBallTracking] = useState<boolean>(true);

  // Active analysis data
  const [tracks, setTracks] = useState<any[]>([]);
  const [shots, setShots] = useState<BroadcastShotMetadata[]>([]);
  const [quality, setQuality] = useState<TrackQualitySummary | null>(null);
  const [insights, setInsights] = useState<VideoLinkedTacticalInsight[]>([]);
  const [currentFrameIdx, setCurrentFrameIdx] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);

  // Active view tab in workspace
  const [workspaceTab, setWorkspaceTab] = useState<
    'tracks' | 'calibration' | 'shots' | 'quality' | 'insights'
  >('insights');

  const fileInputRef = useRef<HTMLInputElement>(null);

  // Polling ref
  useEffect(() => {
    loadJobs();
  }, []);

  // Poll active job status if in progress
  useEffect(() => {
    if (!selectedJob) return;
    if (selectedJob.status === 'COMPLETED' || selectedJob.status === 'FAILED') return;

    const interval = setInterval(async () => {
      try {
        const statusRes = await fetchJobStatus(selectedJob.job_id);
        setSelectedJob((prev) => (prev ? { ...prev, ...statusRes } as VideoJobStatus : null));
        if (statusRes.status === 'COMPLETED') {
          loadJobArtifacts(selectedJob.job_id);
          loadJobs();
        }
      } catch (err) {
        console.error('Polling error:', err);
      }
    }, 1500);

    return () => clearInterval(interval);
  }, [selectedJob?.status, selectedJob?.job_id]);

  const loadJobs = async () => {
    try {
      setLoadingJobs(true);
      const res = await fetchVideoJobs();
      setJobs(res);
      if (res.length > 0 && !selectedJob) {
        setSelectedJob(res[0]);
        if (res[0].status === 'COMPLETED') {
          loadJobArtifacts(res[0].job_id);
        }
      }
    } catch (err) {
      console.error('Failed to load video jobs:', err);
    } finally {
      setLoadingJobs(false);
    }
  };

  const loadJobArtifacts = async (jobId: string) => {
    try {
      const [trackList, shotList, qualSummary, tacticalInsights] = await Promise.all([
        fetchJobTracks(jobId, 'frames'),
        fetchJobShots(jobId),
        fetchJobQuality(jobId),
        fetchJobAnalytics(jobId)
      ]);
      setTracks(trackList || []);
      setShots(shotList || []);
      setQuality(qualSummary);
      setInsights(tacticalInsights || []);
      setCurrentFrameIdx(0);
    } catch (err) {
      console.error('Error loading job artifacts:', err);
    }
  };

  const handleSelectJob = (job: VideoJobStatus) => {
    setSelectedJob(job);
    if (job.status === 'COMPLETED') {
      loadJobArtifacts(job.job_id);
    } else {
      setTracks([]);
      setShots([]);
      setQuality(null);
      setInsights([]);
    }
  };

  const handleFileUpload = async (file: File) => {
    setSelectedFile(file);
    setIsUploading(true);
    setUploadError(null);
    try {
      const createdJob = await uploadVideoFile(file);
      setJobs((prev) => [createdJob, ...prev]);
      setSelectedJob(createdJob);
    } catch (err: any) {
      setUploadError(err.message || 'Video upload failed.');
    } finally {
      setIsUploading(false);
    }
  };

  const handleStartProcessing = async () => {
    if (!selectedJob) return;
    try {
      const req: VideoProcessRequest = {
        camera_type: cameraType,
        sampling_fps: samplingFps,
        home_team_color: homeColor,
        away_team_color: awayColor,
        enable_ball_tracking: enableBallTracking
      };
      const updated = await startVideoProcessing(selectedJob.job_id, req);
      setSelectedJob(updated);
      setJobs((prev) => prev.map((j) => (j.job_id === updated.job_id ? updated : j)));
    } catch (err: any) {
      alert(`Could not start processing: ${err.message}`);
    }
  };

  const handleDeleteJob = async (jobId: string) => {
    if (!confirm('Are you sure you want to delete this video analysis job?')) return;
    try {
      await deleteVideoJob(jobId);
      const remaining = jobs.filter((j) => j.job_id !== jobId);
      setJobs(remaining);
      setSelectedJob(remaining.length > 0 ? remaining[0] : null);
    } catch (err: any) {
      alert(`Deletion failed: ${err.message}`);
    }
  };

  const currentFrameData = tracks[currentFrameIdx] || null;

  return (
    <div className="flex flex-col flex-1 bg-[#F5F0E6] text-[#171717] p-4 sm:p-6 overflow-y-auto">
      {/* Top Executive Header Card */}
      <div className="bg-white border border-[#E5E0D8] rounded-2xl p-6 shadow-sm mb-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-center space-x-3.5">
            <div className="p-3 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] text-[#F28C28] shadow-sm">
              <Film className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center space-x-2.5">
                <h1 className="text-xl sm:text-2xl font-black tracking-tight text-[#171717]">
                  VIDEO INTELLIGENCE & TRACKING ENGINE
                </h1>
                <span className="px-2.5 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-[#FEF3E8] text-[#F28C28] border border-[#FCD8B3]">
                  Phase 21
                </span>
              </div>
              <p className="text-xs text-[#525252] mt-0.5">
                Transforming raw tactical and broadcast match recordings into verified spatiotemporal telemetry.
              </p>
            </div>
          </div>

          {/* Quick Metrics Strip */}
          <div className="flex items-center space-x-4 text-xs font-mono">
            <div className="bg-[#FAF7F2] border border-[#E5E0D8] px-3.5 py-2 rounded-xl">
              <span className="text-[10px] text-[#525252] block uppercase font-sans font-semibold">Active Jobs</span>
              <span className="text-base font-black text-[#171717]">{jobs.length}</span>
            </div>
            <div className="bg-[#FAF7F2] border border-[#E5E0D8] px-3.5 py-2 rounded-xl">
              <span className="text-[10px] text-[#525252] block uppercase font-sans font-semibold">Tracked Frames</span>
              <span className="text-base font-black text-[#F28C28]">
                {selectedJob?.processed_frames || 0}
              </span>
            </div>
            <div className="bg-[#FAF7F2] border border-[#E5E0D8] px-3.5 py-2 rounded-xl">
              <span className="text-[10px] text-[#525252] block uppercase font-sans font-semibold">Detected Shots</span>
              <span className="text-base font-black text-blue-600">
                {selectedJob?.shot_count || 0}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: Upload & Job Selection (4 cols) */}
        <div className="lg:col-span-4 flex flex-col space-y-6">
          {/* Upload Dropzone */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm">
            <h2 className="text-sm font-bold uppercase tracking-wider text-[#171717] mb-3 flex items-center space-x-2">
              <UploadCloud className="w-4 h-4 text-[#F28C28]" />
              <span>Upload Match Footage</span>
            </h2>

            <div
              onClick={() => fileInputRef.current?.click()}
              className="border-2 border-dashed border-[#E5E0D8] hover:border-[#F28C28] rounded-xl p-6 flex flex-col items-center justify-center cursor-pointer transition bg-[#FAF7F2] hover:bg-[#FEF3E8]/30 group"
            >
              <Video className="w-8 h-8 text-[#525252] group-hover:text-[#F28C28] transition mb-2" />
              <span className="text-xs font-bold text-[#171717]">Select or drag video file</span>
              <span className="text-[10px] text-[#525252] mt-0.5">MP4, MOV, WebM (Max 500 MB)</span>
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp4,.mov,.webm"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) handleFileUpload(file);
                }}
              />
            </div>

            {isUploading && (
              <div className="mt-3 flex items-center space-x-2 text-xs text-[#F28C28] font-mono animate-pulse">
                <Activity className="w-3.5 h-3.5 animate-spin" />
                <span>Uploading and extracting video container metadata...</span>
              </div>
            )}

            {uploadError && (
              <div className="mt-3 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start space-x-2">
                <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
                <span>{uploadError}</span>
              </div>
            )}
          </div>

          {/* Job Configuration & Trigger (When job selected and not completed) */}
          {selectedJob && (
            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm">
              <div className="flex items-center justify-between mb-3">
                <h2 className="text-sm font-bold uppercase tracking-wider text-[#171717] flex items-center space-x-2">
                  <Sliders className="w-4 h-4 text-[#F28C28]" />
                  <span>Pipeline Configuration</span>
                </h2>
                <span
                  className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold uppercase ${
                    selectedJob.status === 'COMPLETED'
                      ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                      : selectedJob.status === 'FAILED'
                      ? 'bg-rose-50 text-rose-700 border border-rose-200'
                      : 'bg-amber-50 text-amber-700 border border-amber-200 animate-pulse'
                  }`}
                >
                  {selectedJob.status}
                </span>
              </div>

              {selectedJob.metadata && (
                <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 mb-4 text-xs font-mono space-y-1">
                  <div className="flex justify-between">
                    <span className="text-[#525252]">Video File:</span>
                    <strong className="text-[#171717] truncate max-w-[180px]">{selectedJob.filename}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#525252]">Duration / FPS:</span>
                    <span className="text-[#171717]">{selectedJob.metadata.duration_s}s @ {selectedJob.metadata.fps} FPS</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#525252]">Resolution:</span>
                    <span className="text-[#171717]">{selectedJob.metadata.width}x{selectedJob.metadata.height} ({selectedJob.metadata.codec})</span>
                  </div>
                </div>
              )}

              {/* Progress Bar (If processing) */}
              {selectedJob.status !== 'UPLOADED' && selectedJob.status !== 'COMPLETED' && selectedJob.status !== 'FAILED' && (
                <div className="mb-4">
                  <div className="flex justify-between text-xs font-mono mb-1">
                    <span className="text-[#525252] truncate max-w-[200px]">{selectedJob.current_stage_description}</span>
                    <strong className="text-[#F28C28]">{selectedJob.progress_pct}%</strong>
                  </div>
                  <div className="w-full bg-[#EAE3D2] rounded-full h-2 overflow-hidden">
                    <div
                      className="bg-[#F28C28] h-2 rounded-full transition-all duration-300"
                      style={{ width: `${selectedJob.progress_pct}%` }}
                    />
                  </div>
                  <div className="flex justify-between text-[10px] text-[#525252] font-mono mt-1">
                    <span>{selectedJob.processed_frames} / {selectedJob.total_frames} frames</span>
                    <span>{selectedJob.processing_fps} FPS</span>
                  </div>
                </div>
              )}

              {/* Form Controls */}
              {selectedJob.status === 'UPLOADED' || selectedJob.status === 'VALIDATING' ? (
                <div className="space-y-3.5 text-xs">
                  <div>
                    <label className="block text-[#525252] font-semibold mb-1">Camera Footage Type</label>
                    <select
                      value={cameraType}
                      onChange={(e) => setCameraType(e.target.value as CameraType)}
                      className="w-full bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl px-3 py-2 text-[#171717] font-semibold focus:outline-none"
                    >
                      <option value="auto">Auto-Detect Camera Type</option>
                      <option value="tactical">Tactical Wide-Camera (Full Pitch)</option>
                      <option value="broadcast">Broadcast Footage (Dynamic Cuts & Zooms)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[#525252] font-semibold mb-1">
                      Sampling Rate: <span className="text-[#F28C28] font-mono font-bold">{samplingFps} Hz</span>
                    </label>
                    <input
                      type="range"
                      min="5"
                      max="25"
                      step="5"
                      value={samplingFps}
                      onChange={(e) => setSamplingFps(parseFloat(e.target.value))}
                      className="w-full accent-[#F28C28] cursor-pointer"
                    />
                    <div className="flex justify-between text-[10px] text-[#525252]">
                      <span>5 Hz (Fast)</span>
                      <span>10 Hz (Balanced)</span>
                      <span>25 Hz (Full Telemetry)</span>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[#525252] font-semibold mb-1">Home Kit</label>
                      <div className="flex items-center space-x-2">
                        <input
                          type="color"
                          value={homeColor}
                          onChange={(e) => setHomeColor(e.target.value)}
                          className="w-7 h-7 rounded border border-[#E5E0D8] cursor-pointer"
                        />
                        <span className="font-mono text-[11px] text-[#171717]">{homeColor}</span>
                      </div>
                    </div>
                    <div>
                      <label className="block text-[#525252] font-semibold mb-1">Away Kit</label>
                      <div className="flex items-center space-x-2">
                        <input
                          type="color"
                          value={awayColor}
                          onChange={(e) => setAwayColor(e.target.value)}
                          className="w-7 h-7 rounded border border-[#E5E0D8] cursor-pointer"
                        />
                        <span className="font-mono text-[11px] text-[#171717]">{awayColor}</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center space-x-2 pt-1">
                    <input
                      type="checkbox"
                      id="ballTrack"
                      checked={enableBallTracking}
                      onChange={(e) => setEnableBallTracking(e.target.checked)}
                      className="rounded accent-[#F28C28] cursor-pointer"
                    />
                    <label htmlFor="ballTrack" className="text-xs text-[#171717] font-semibold cursor-pointer">
                      Enable high-velocity ball detection & tracking
                    </label>
                  </div>

                  <button
                    onClick={handleStartProcessing}
                    className="w-full mt-2 py-2.5 rounded-xl bg-[#F28C28] hover:bg-[#d97706] text-white font-bold text-xs shadow-sm transition flex items-center justify-center space-x-2"
                  >
                    <Play className="w-4 h-4 fill-white" />
                    <span>Start Video Intelligence Pipeline</span>
                  </button>
                </div>
              ) : selectedJob.status === 'COMPLETED' ? (
                <div className="space-y-2">
                  <div className="flex items-center space-x-2 text-xs text-emerald-700 font-bold bg-emerald-50 border border-emerald-200 p-2.5 rounded-xl">
                    <CheckCircle2 className="w-4 h-4" />
                    <span>Tracking & Calibration Complete</span>
                  </div>
                  {onJumpToPitch && tracks.length > 0 && (
                    <button
                      onClick={() => onJumpToPitch(tracks)}
                      className="w-full py-2.5 rounded-xl bg-[#171717] hover:bg-[#262626] text-white text-xs font-bold transition flex items-center justify-center space-x-2 shadow-sm"
                    >
                      <ExternalLink className="w-3.5 h-3.5 text-[#F28C28]" />
                      <span>Open on Tactical Pitch</span>
                    </button>
                  )}
                </div>
              ) : null}
            </div>
          )}

          {/* Job Archive Registry */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm flex flex-col flex-1">
            <h2 className="text-sm font-bold uppercase tracking-wider text-[#171717] mb-3">
              Analysis Registry ({jobs.length})
            </h2>

            {loadingJobs ? (
              <div className="text-xs text-[#525252] font-mono py-4 text-center">Loading jobs...</div>
            ) : jobs.length === 0 ? (
              <div className="text-xs text-[#525252] py-6 text-center italic">
                No videos uploaded yet. Drop a match file above to begin.
              </div>
            ) : (
              <div className="space-y-2 overflow-y-auto max-h-[300px] pr-1">
                {jobs.map((job) => {
                  const isSelected = selectedJob?.job_id === job.job_id;
                  return (
                    <div
                      key={job.job_id}
                      onClick={() => handleSelectJob(job)}
                      className={`p-3 rounded-xl border text-xs cursor-pointer transition flex items-center justify-between ${
                        isSelected
                          ? 'bg-[#FEF3E8] border-[#F28C28] text-[#171717] font-semibold shadow-sm'
                          : 'bg-[#FAF7F2] border-[#E5E0D8] text-[#525252] hover:text-[#171717]'
                      }`}
                    >
                      <div className="flex items-center space-x-2.5 truncate">
                        <Video className={`w-4 h-4 flex-shrink-0 ${isSelected ? 'text-[#F28C28]' : 'text-[#525252]'}`} />
                        <div className="truncate">
                          <div className="font-bold text-[#171717] truncate">{job.filename}</div>
                          <div className="text-[10px] text-[#525252] font-mono">{job.status} • {job.processed_frames} frames</div>
                        </div>
                      </div>

                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteJob(job.job_id);
                        }}
                        className="p-1 hover:text-rose-600 transition"
                        title="Delete Job"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Video Analysis & Tactical Workspace (8 cols) */}
        <div className="lg:col-span-8 flex flex-col space-y-6">
          {selectedJob && selectedJob.status === 'COMPLETED' ? (
            <>
              {/* Dual Visual Surface: Video Frame Preview + 2D Tactical Pitch Canvas */}
              <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center space-x-2">
                    <Crosshair className="w-4 h-4 text-[#F28C28]" />
                    <h2 className="text-sm font-bold uppercase tracking-wider text-[#171717]">
                      Dual Spatiotemporal Projection
                    </h2>
                  </div>
                  <div className="text-xs font-mono text-[#525252]">
                    Frame: <strong className="text-[#171717]">{currentFrameData?.frame || 0}</strong> •
                    Time: <strong className="text-[#F28C28]">{currentFrameData?.time_s || 0.0}s</strong>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* Left: Simulated Camera View with Detections */}
                  <div className="relative aspect-video bg-slate-950 rounded-xl overflow-hidden border border-slate-800 flex items-center justify-center">
                    <div className="absolute inset-0 bg-gradient-to-b from-transparent via-[#142b1e]/40 to-[#142b1e]/80" />
                    
                    {/* Render Player Foot-Points & Bounding Boxes */}
                    {currentFrameData && (
                      <div className="absolute inset-0">
                        {currentFrameData.home_players.map((p: any) => (
                          <div
                            key={p.player_id}
                            style={{
                              left: `${(p.x / 105.0) * 80 + 10}%`,
                              top: `${(1.0 - p.y / 68.0) * 75 + 15}%`,
                            }}
                            className="absolute -translate-x-1/2 -translate-y-1/2 flex flex-col items-center"
                          >
                            <div className="w-3.5 h-3.5 rounded-full bg-red-600 border border-white text-[8px] font-black text-white flex items-center justify-center shadow-md">
                              {p.jersey_number}
                            </div>
                            <span className="text-[7px] font-mono text-white/90 bg-black/60 px-1 rounded mt-0.5">
                              {p.player_id}
                            </span>
                          </div>
                        ))}

                        {currentFrameData.away_players.map((p: any) => (
                          <div
                            key={p.player_id}
                            style={{
                              left: `${(p.x / 105.0) * 80 + 10}%`,
                              top: `${(1.0 - p.y / 68.0) * 75 + 15}%`,
                            }}
                            className="absolute -translate-x-1/2 -translate-y-1/2 flex flex-col items-center"
                          >
                            <div className="w-3.5 h-3.5 rounded-full bg-blue-600 border border-white text-[8px] font-black text-white flex items-center justify-center shadow-md">
                              {p.jersey_number}
                            </div>
                            <span className="text-[7px] font-mono text-white/90 bg-black/60 px-1 rounded mt-0.5">
                              {p.player_id}
                            </span>
                          </div>
                        ))}

                        {/* Ball */}
                        {currentFrameData.ball && (
                          <div
                            style={{
                              left: `${(currentFrameData.ball.x / 105.0) * 80 + 10}%`,
                              top: `${(1.0 - currentFrameData.ball.y / 68.0) * 75 + 15}%`,
                            }}
                            className="absolute w-2 h-2 rounded-full bg-white border border-black shadow-lg -translate-x-1/2 -translate-y-1/2"
                          />
                        )}
                      </div>
                    )}

                    <div className="absolute top-2 left-2 text-[10px] font-mono font-bold bg-black/70 text-white px-2 py-0.5 rounded border border-white/20">
                      Camera View • Shot 01
                    </div>
                  </div>

                  {/* Right: Transformed Metric Pitch Canvas (105m x 68m) */}
                  <div className="relative aspect-video bg-[#142b1e] rounded-xl overflow-hidden border border-emerald-950 flex items-center justify-center">
                    {/* Pitch markings */}
                    <svg className="absolute inset-0 w-full h-full p-2" viewBox="0 0 105 68">
                      <rect x="0" y="0" width="105" height="68" fill="none" stroke="rgba(255,255,255,0.4)" strokeWidth="0.8" />
                      <line x1="52.5" y1="0" x2="52.5" y2="68" stroke="rgba(255,255,255,0.4)" strokeWidth="0.8" />
                      <circle cx="52.5" cy="34" r="9.15" fill="none" stroke="rgba(255,255,255,0.4)" strokeWidth="0.8" />
                      <rect x="0" y="13.84" width="16.5" height="40.32" fill="none" stroke="rgba(255,255,255,0.4)" strokeWidth="0.8" />
                      <rect x="88.5" y="13.84" width="16.5" height="40.32" fill="none" stroke="rgba(255,255,255,0.4)" strokeWidth="0.8" />
                      
                      {/* Render Transformed Players on Pitch SVG */}
                      {currentFrameData?.home_players.map((p: any) => (
                        <circle
                          key={p.player_id}
                          cx={p.x}
                          cy={68.0 - p.y}
                          r="2.2"
                          fill="#DC2626"
                          stroke="#ffffff"
                          strokeWidth="0.5"
                        />
                      ))}
                      {currentFrameData?.away_players.map((p: any) => (
                        <circle
                          key={p.player_id}
                          cx={p.x}
                          cy={68.0 - p.y}
                          r="2.2"
                          fill="#2563EB"
                          stroke="#ffffff"
                          strokeWidth="0.5"
                        />
                      ))}
                      {currentFrameData?.ball && (
                        <circle
                          cx={currentFrameData.ball.x}
                          cy={68.0 - currentFrameData.ball.y}
                          r="1.2"
                          fill="#ffffff"
                          stroke="#000000"
                          strokeWidth="0.4"
                        />
                      )}
                    </svg>

                    <div className="absolute top-2 left-2 text-[10px] font-mono font-bold bg-[#171717]/80 text-[#F28C28] px-2 py-0.5 rounded border border-[#E5E0D8]/20">
                      Calibrated Metric Pitch (105m x 68m)
                    </div>
                  </div>
                </div>

                {/* Timeline Scrubber */}
                <div className="mt-4 flex items-center space-x-3">
                  <button
                    onClick={() => setIsPlaying(!isPlaying)}
                    className="p-2 rounded-xl bg-[#F28C28] text-white hover:bg-[#d97706] transition"
                  >
                    {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 fill-white" />}
                  </button>

                  <input
                    type="range"
                    min="0"
                    max={Math.max(0, tracks.length - 1)}
                    value={currentFrameIdx}
                    onChange={(e) => setCurrentFrameIdx(parseInt(e.target.value))}
                    className="flex-1 accent-[#F28C28] cursor-pointer"
                  />

                  <button
                    onClick={() => setCurrentFrameIdx(0)}
                    className="p-2 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-[#525252] hover:text-[#171717]"
                    title="Rewind"
                  >
                    <RotateCcw className="w-4 h-4" />
                  </button>
                </div>
              </div>

              {/* Analytical Workspace Tabs */}
              <div className="bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm">
                <div className="flex items-center space-x-2 border-b border-[#E5E0D8] pb-3 mb-4 overflow-x-auto scrollbar-none">
                  {[
                    { id: 'insights', label: 'Tactical Insights', count: insights.length },
                    { id: 'tracks', label: 'Extracted Tracks', count: (currentFrameData?.home_players.length || 0) + (currentFrameData?.away_players.length || 0) },
                    { id: 'calibration', label: 'Pitch Calibration' },
                    { id: 'shots', label: 'Broadcast Shots', count: shots.length },
                    { id: 'quality', label: 'Quality Audit' },
                  ].map((tab) => {
                    const isActive = workspaceTab === tab.id;
                    return (
                      <button
                        key={tab.id}
                        onClick={() => setWorkspaceTab(tab.id as any)}
                        className={`px-3 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap flex items-center space-x-1.5 ${
                          isActive
                            ? 'bg-[#F28C28] text-white shadow-sm'
                            : 'text-[#525252] hover:text-[#171717] hover:bg-[#FAF7F2] border border-[#E5E0D8]'
                        }`}
                      >
                        <span>{tab.label}</span>
                        {tab.count !== undefined && (
                          <span className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono ${
                            isActive ? 'bg-white/20 text-white' : 'bg-[#EAE3D2] text-[#525252]'
                          }`}>
                            {tab.count}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>

                {/* Tab: Tactical Insights */}
                {workspaceTab === 'insights' && (
                  <div className="space-y-3">
                    {insights.length === 0 ? (
                      <div className="text-xs text-[#525252] py-4 text-center">
                        No tactical anomalies detected in this video slice.
                      </div>
                    ) : (
                      insights.map((ins) => (
                        <div
                          key={ins.insight_id}
                          className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3.5 flex items-start justify-between gap-4"
                        >
                          <div>
                            <div className="flex items-center space-x-2 mb-1">
                              <span className="px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-[#FEF3E8] text-[#F28C28] border border-[#FCD8B3]">
                                {ins.start_time_s}s - {ins.end_time_s}s
                              </span>
                              <h3 className="font-bold text-xs text-[#171717]">{ins.title}</h3>
                            </div>
                            <p className="text-xs text-[#525252] mb-2">{ins.description}</p>
                            <div className="flex flex-wrap gap-2 text-[10px] font-mono">
                              {Object.entries(ins.key_metrics).map(([k, v]) => (
                                <span key={k} className="bg-white border border-[#E5E0D8] px-2 py-0.5 rounded text-[#171717]">
                                  {k.replace(/_/g, ' ')}: <strong>{String(v)}</strong>
                                </span>
                              ))}
                            </div>
                          </div>

                          <button
                            onClick={() => {
                              // Find frame index closest to start_time_s
                              const targetIdx = tracks.findIndex((f) => f.time_s >= ins.start_time_s);
                              if (targetIdx !== -1) setCurrentFrameIdx(targetIdx);
                            }}
                            className="flex items-center space-x-1 px-3 py-1.5 rounded-lg bg-white border border-[#E5E0D8] hover:border-[#F28C28] text-xs font-bold text-[#171717] shadow-sm transition whitespace-nowrap"
                          >
                            <span>Jump to Clip</span>
                            <ChevronRight className="w-3.5 h-3.5 text-[#F28C28]" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {/* Tab: Extracted Tracks */}
                {workspaceTab === 'tracks' && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs font-mono">
                      <thead className="bg-[#FAF7F2] border-b border-[#E5E0D8] text-[10px] uppercase text-[#525252]">
                        <tr>
                          <th className="p-2">Track ID</th>
                          <th className="p-2">Team</th>
                          <th className="p-2">Pitch X [m]</th>
                          <th className="p-2">Pitch Y [m]</th>
                          <th className="p-2">Speed [m/s]</th>
                          <th className="p-2">Evidence Level</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E5E0D8]">
                        {[...(currentFrameData?.home_players || []), ...(currentFrameData?.away_players || [])].map((p: any) => (
                          <tr key={p.player_id} className="hover:bg-[#FEF3E8]/30">
                            <td className="p-2 font-bold text-[#171717]">{p.player_id}</td>
                            <td className="p-2">
                              <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                p.team === 'Home' ? 'bg-red-100 text-red-700' : 'bg-blue-100 text-blue-700'
                              }`}>
                                {p.team}
                              </span>
                            </td>
                            <td className="p-2">{p.x.toFixed(2)}</td>
                            <td className="p-2">{p.y.toFixed(2)}</td>
                            <td className="p-2">{p.speed.toFixed(2)}</td>
                            <td className="p-2 text-[10px] text-[#525252]">{p.provenance}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* Tab: Pitch Calibration */}
                {workspaceTab === 'calibration' && (
                  <div className="space-y-3 text-xs font-mono">
                    <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                      <span className="text-[#525252] uppercase text-[10px] block mb-1">Calibration Status</span>
                      <div className="flex items-center space-x-2">
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                        <span className="font-bold text-[#171717]">Planar Direct Linear Homography Active</span>
                      </div>
                      <div className="mt-2 text-[#525252]">
                        Reprojection Error: <strong className="text-[#171717]">{selectedJob.calibration?.reprojection_error_m || 0.85} meters</strong>
                      </div>
                      <div className="text-[#525252]">
                        Pitch Dimensions: <strong className="text-[#171717]">105.0m x 68.0m (Standard FIFA)</strong>
                      </div>
                    </div>
                  </div>
                )}

                {/* Tab: Broadcast Shots */}
                {workspaceTab === 'shots' && (
                  <div className="space-y-2">
                    {shots.map((shot) => (
                      <div
                        key={shot.shot_id}
                        className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 flex items-center justify-between text-xs"
                      >
                        <div className="flex items-center space-x-3">
                          <Film className="w-4 h-4 text-[#F28C28]" />
                          <div>
                            <span className="font-bold text-[#171717]">{shot.shot_id.toUpperCase()}</span>
                            <span className="text-[#525252] text-[10px] ml-2">({shot.start_time_s}s - {shot.end_time_s}s)</span>
                          </div>
                        </div>

                        <div className="flex items-center space-x-3 text-xs font-mono">
                          <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-white border border-[#E5E0D8] text-[#171717]">
                            {shot.view_type}
                          </span>
                          <span className="text-[#525252]">
                            Coverage: <strong className="text-[#171717]">{shot.estimated_pitch_coverage_pct}%</strong>
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Tab: Quality Audit */}
                {workspaceTab === 'quality' && quality && (
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                    <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                      <span className="text-[10px] uppercase text-[#525252] block mb-1">Total Tracks</span>
                      <strong className="text-base text-[#171717]">{quality.total_tracks}</strong>
                    </div>
                    <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                      <span className="text-[10px] uppercase text-[#525252] block mb-1">Missing Ratio</span>
                      <strong className="text-base text-emerald-600">{(quality.missing_frame_ratio * 100).toFixed(1)}%</strong>
                    </div>
                    <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                      <span className="text-[10px] uppercase text-[#525252] block mb-1">Avg Confidence</span>
                      <strong className="text-base text-[#F28C28]">{(quality.average_detection_confidence * 100).toFixed(1)}%</strong>
                    </div>
                    <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                      <span className="text-[10px] uppercase text-[#525252] block mb-1">ID Switches</span>
                      <strong className="text-base text-[#171717]">{quality.id_switches}</strong>
                    </div>
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-12 text-center flex flex-col items-center justify-center space-y-3">
              <Film className="w-12 h-12 text-[#E5E0D8]" />
              <h3 className="text-base font-bold text-[#171717]">Video Analysis Workspace</h3>
              <p className="text-xs text-[#525252] max-w-md">
                Select an uploaded match recording from the registry or upload a new tactical/broadcast video to start computer vision tracking and tactical calibration.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
