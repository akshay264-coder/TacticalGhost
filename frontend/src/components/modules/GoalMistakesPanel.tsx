import React, { useState } from 'react';
import { GoalMistakeAnalysis, GoalMistakeItem } from '../../types/tactical';
import { AlertTriangle, ShieldAlert, Loader2, X, Ghost, Info, CheckCircle2, PlayCircle, Users, TrendingUp, Route, Sparkles, BarChart3, FileDown } from 'lucide-react';
import { generateTacticalReport, getReportPdfUrl } from '../../services/reportingApi';

export function formatMatchTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return '--:--.-';
  }
  const tenths = Math.round(Math.max(0, seconds) * 10);
  const mins = Math.floor(tenths / 600);
  const secs = (tenths % 600) / 10;
  const minStr = String(mins).padStart(2, '0');
  const secStr = secs.toFixed(1).padStart(4, '0');
  return `${minStr}:${secStr}`;
}

interface GoalMistakesPanelProps {
  analysis: GoalMistakeAnalysis | null;
  loading: boolean;
  error: string | null;
  defendingTeam: 'Home' | 'Away';
  sequenceId?: string;
  sequenceDefendingTeam?: 'Home' | 'Away';
  onChangeDefendingTeam: (team: 'Home' | 'Away') => void;
  activeMistake: GoalMistakeItem | null;
  onSelectMistake: (mistake: GoalMistakeItem) => void;
  onJumpToFrame?: (frame: number, timeS: number) => void;
  onClearMistake: () => void;
}

const formatJersey = (playerId: string) => {
  const parts = playerId.split('_');
  return `#${parts[parts.length - 1]}`;
};

const formatMistakeType = (type: string) =>
  type
    .toLowerCase()
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');

const getSeverityBadgeClasses = (severity: GoalMistakeItem['severity']) => {
  if (severity === 'HIGH') {
    return 'bg-red-50 text-red-700 border-red-200';
  }
  if (severity === 'MEDIUM') {
    return 'bg-[#FEF3E8] text-[#C8640C] border-[#FCD8B3]';
  }
  return 'bg-[#FAF7F2] text-[#525252] border-[#E5E0D8]';
};

export const GoalMistakesPanel: React.FC<GoalMistakesPanelProps> = ({
  analysis,
  loading,
  error,
  defendingTeam,
  sequenceId,
  sequenceDefendingTeam,
  onChangeDefendingTeam,
  activeMistake,
  onSelectMistake,
  onJumpToFrame,
  onClearMistake,
}) => {
  const isAnalyzingAttackingTeam =
    sequenceDefendingTeam !== undefined && defendingTeam !== sequenceDefendingTeam;

  const [viewMode, setViewMode] = useState<'simple' | 'pro'>('simple');
  const [exportingPdf, setExportingPdf] = useState<boolean>(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const handleExportPdf = async () => {
    if (!sequenceId || exportingPdf) return;
    setExportError(null);
    setExportingPdf(true);
    try {
      const res = await generateTacticalReport({
        report_type: 'goal_mistake_dossier',
        sequence_id: sequenceId,
        defending_team: defendingTeam,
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
    } catch (err) {
      setExportError(err instanceof Error ? err.message : 'PDF export failed.');
    } finally {
      setExportingPdf(false);
    }
  };
  const ss = analysis?.simple_summary ?? null;
  const eb = analysis?.escape_breakdown ?? null;
  const ct = analysis?.chance_timeline ?? [];
  const mc = analysis?.moment_chances ?? null;
  const sa = analysis?.scorer_approach ?? null;
  const gfSummary = analysis?.goal_finish ?? null;

  const formatPattern = (p: string) =>
    p.toLowerCase().split('_').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');

  // Interactive Goal Chance SVG Sparkline dimensions
  const chartW = 320;
  const chartH = 74;
  const padX = 16;
  const padY = 12;
  const maxPct = Math.max(25, ...ct.map((p) => p.goal_chance_pct));
  const chartPoints = ct.map((pt, idx) => {
    const x = ct.length > 1 ? padX + (idx / (ct.length - 1)) * (chartW - padX * 2) : chartW / 2;
    const y = chartH - padY - (Math.min(100, pt.goal_chance_pct) / Math.min(100, maxPct)) * (chartH - padY * 2);
    return { ...pt, cx: x, cy: y };
  });
  const polylineStr = chartPoints.map((p) => `${p.cx},${p.cy}`).join(' ');
  const areaStr =
    chartPoints.length > 1
      ? `M ${chartPoints[0].cx} ${chartH - padY} L ${chartPoints.map((p) => `${p.cx} ${p.cy}`).join(' L ')} L ${chartPoints[chartPoints.length - 1].cx} ${chartH - padY} Z`
      : '';

  return (
    <div className="space-y-3 text-[#171717]">
      {/* Top Segmented Toggle: Simple Breakdown (default) vs Pro Analytics */}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="inline-flex rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] p-0.5">
          <button
            type="button"
            onClick={() => setViewMode('simple')}
            className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-xs font-extrabold transition ${
              viewMode === 'simple'
                ? 'bg-[#171717] text-[#F5F0E6] shadow-sm'
                : 'text-[#525252] hover:text-[#171717]'
            }`}
          >
            <Sparkles className={`w-3.5 h-3.5 ${viewMode === 'simple' ? 'text-[#F28C28]' : ''}`} />
            <span>Simple Breakdown</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode('pro')}
            className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-xs font-extrabold transition ${
              viewMode === 'pro'
                ? 'bg-[#171717] text-[#F5F0E6] shadow-sm'
                : 'text-[#525252] hover:text-[#171717]'
            }`}
          >
            <BarChart3 className={`w-3.5 h-3.5 ${viewMode === 'pro' ? 'text-[#F28C28]' : ''}`} />
            <span>Pro Analytics</span>
          </button>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {sequenceId && (
            <button
              type="button"
              disabled={exportingPdf || loading || !analysis}
              onClick={handleExportPdf}
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-[#171717] hover:bg-[#2a2a2a] disabled:opacity-50 text-[#F5F0E6] text-[11px] font-bold transition shadow-sm"
              title="Generate and download Goal Mistake PDF dossier"
            >
              {exportingPdf ? (
                <Loader2 className="w-3.5 h-3.5 text-[#F28C28] animate-spin" />
              ) : (
                <FileDown className="w-3.5 h-3.5 text-[#F28C28]" />
              )}
              <span>{exportingPdf ? 'Generating...' : 'Export PDF Report'}</span>
            </button>
          )}
          <div className="inline-flex items-center space-x-1.5 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-1">
            <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] px-1.5">
              Defending
            </span>
            <div className="inline-flex rounded-lg bg-white border border-[#E5E0D8] p-0.5">
              {(['Home', 'Away'] as const).map((team) => {
                const isActive = defendingTeam === team;
                return (
                  <button
                    key={team}
                    type="button"
                    onClick={() => onChangeDefendingTeam(team)}
                    className={`px-2.5 py-0.5 rounded-md text-[11px] font-bold transition ${
                      isActive
                        ? 'bg-[#F28C28] text-white shadow-sm'
                        : 'text-[#525252] hover:text-[#171717]'
                    }`}
                  >
                    {team}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* PDF Export Error */}
      {exportError && (
        <div className="p-2.5 bg-red-50 border border-red-200 rounded-xl text-[11px] text-red-700 flex items-center justify-between gap-2">
          <div className="flex items-center space-x-2">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-red-600" />
            <span>{exportError}</span>
          </div>
          <button
            type="button"
            onClick={() => setExportError(null)}
            className="text-red-700 font-bold hover:underline shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Attacking-team context note */}
      {isAnalyzingAttackingTeam && (
        <div className="p-2.5 bg-[#FEF3E8] border border-[#FCD8B3] rounded-xl text-[11px] text-[#7A4312] flex items-start space-x-2">
          <Info className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#F28C28]" />
          <span>
            Analyzing <strong>{defendingTeam}</strong>&apos;s defensive structure in this clip (attacking team in this sequence).
          </span>
        </div>
      )}

      {/* Loading / Error states */}
      {loading && (
        <div className="p-6 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl flex flex-col items-center justify-center space-y-2 text-[#525252]">
          <Loader2 className="w-5 h-5 text-[#F28C28] animate-spin" />
          <span className="text-xs font-medium">Recomputing {defendingTeam} defensive structure...</span>
        </div>
      )}

      {!loading && error && (
        <div className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700 flex items-start space-x-2">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-red-600" />
          <span>{error}</span>
        </div>
      )}

      {!loading && !error && !analysis && (
        <div className="p-6 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl text-center text-xs text-[#525252]">
          <ShieldAlert className="w-7 h-7 mx-auto mb-2 text-[#A39E93]" />
          Select a sequence to analyze goal-conceded defensive mistakes.
        </div>
      )}

      {!loading && !error && analysis && viewMode === 'simple' && ss && (
        <div className="space-y-3">
          {/* Headline Banner + Threat Verdict */}
          <div className="bg-[#171717] text-[#F5F0E6] rounded-2xl p-4 sm:p-5 space-y-2.5 shadow-sm">
            <div className="inline-flex items-center space-x-1.5 text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#F28C28] text-white">
              <span>Why the Goal Happened</span>
            </div>
            <h4 className="text-base sm:text-lg font-extrabold leading-snug tracking-tight">
              {ss.headline}
            </h4>
            <div className="inline-flex items-center space-x-2 text-xs font-bold px-3 py-1 rounded-lg bg-white/10 text-[#FCD8B3]">
              <span>Goal Chance:</span>
              <span className="text-white">{ss.threat_verdict}</span>
            </div>
          </div>

          {/* 4 Clickable Story Chapters */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {ss.story_chapters.map((ch) => {
              const linkedMistake = ch.highlight_mistake_type
                ? analysis.mistakes.find((m) => m.mistake_type === ch.highlight_mistake_type) ?? null
                : null;
              const isSelected =
                linkedMistake !== null &&
                activeMistake?.mistake_type === linkedMistake.mistake_type &&
                activeMistake?.key_frame === linkedMistake.key_frame;

              return (
                <button
                  key={ch.step}
                  type="button"
                  onClick={() => {
                    if (linkedMistake) {
                      onSelectMistake(linkedMistake);
                    } else if (onJumpToFrame) {
                      onJumpToFrame(ch.frame, ch.time_s);
                    }
                  }}
                  className={`text-left p-3.5 rounded-xl border transition space-y-1.5 ${
                    isSelected
                      ? 'bg-[#FEF3E8] border-[#F28C28] ring-1 ring-[#F28C28]/40 shadow-sm'
                      : 'bg-white border-[#E5E0D8] hover:border-[#F28C28]/70 hover:bg-[#FAF7F2]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-extrabold text-[#171717]">
                      {ch.title}
                    </span>
                    <span className="shrink-0 inline-flex items-center space-x-1 text-[11px] font-bold px-2 py-0.5 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] text-[#C8640C]">
                      <PlayCircle className="w-3 h-3 text-[#F28C28]" />
                      <span>{ch.time_label}</span>
                    </span>
                  </div>
                  <p className="text-xs text-[#3F3F46] leading-relaxed">
                    {ch.body}
                  </p>
                </button>
              );
            })}
          </div>

          {/* Key Takeaways */}
          <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 space-y-1.5">
            <span className="text-[10px] font-extrabold uppercase tracking-wider text-[#525252] block">
              Quick Takeaways
            </span>
            <ul className="space-y-1">
              {ss.key_takeaways.map((tk, idx) => (
                <li key={idx} className="text-xs text-[#171717] flex items-start space-x-2">
                  <span className="shrink-0 text-[10px] font-extrabold uppercase px-1.5 py-0.5 rounded bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C]">
                    {tk.label}
                  </span>
                  <span className="leading-snug">{tk.text}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {!loading && !error && analysis && (viewMode === 'pro' || !ss) && (
        <>
          {/* Phase 3B: What Happened (Play-by-Play) Card */}
          {eb && (
            <div className="bg-[#FAF7F2] border border-[#FCD8B3] rounded-xl p-3 space-y-2.5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center space-x-2">
                  <span className="text-xs font-extrabold text-[#171717]">
                    What Happened (Play-by-Play)
                  </span>
                </div>
                <div className="inline-flex items-center space-x-1.5 text-[10px] font-mono font-bold">
                  <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full bg-[#171717] text-[#F5F0E6]">
                    <Users className="w-3 h-3 text-[#F28C28]" />
                    <span>{eb.local_matchup.ratio_label}</span>
                  </span>
                  <span className="px-2 py-0.5 rounded-full bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C]">
                    {eb.local_matchup.numerical_advantage}
                  </span>
                </div>
              </div>

              {/* Plain-English Tactical Story */}
              <p className="text-[11px] text-[#171717] leading-relaxed font-medium">
                {eb.tactical_story}
              </p>

              {/* Detected Escape Mechanism Pills */}
              {eb.escape_mechanisms.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {eb.escape_mechanisms.map((mech, idx) => (
                    <span
                      key={`${mech.mechanism_type}-${idx}`}
                      className="text-[10px] font-bold px-2 py-0.5 rounded-md bg-white border border-[#E5E0D8] text-[#171717]"
                      title={mech.detail}
                    >
                      {mech.label} • {mech.timestamp_label}
                    </span>
                  ))}
                </div>
              )}

              {/* 3 Clickable Chronological Timeline Steps */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5 pt-1">
                {eb.timeline_steps.map((step) => (
                  <button
                    key={step.step_number}
                    type="button"
                    onClick={() => onJumpToFrame && onJumpToFrame(step.frame, step.time_s)}
                    title={`${step.detail} (Frame ${step.frame})`}
                    className="text-left p-2 rounded-lg bg-white hover:bg-[#FEF3E8] border border-[#E5E0D8] hover:border-[#F28C28] transition space-y-0.5"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[10px] font-extrabold text-[#C8640C] truncate">
                        {step.phase}
                      </span>
                      <span className="inline-flex items-center space-x-0.5 text-[10px] font-mono font-bold text-[#171717] shrink-0">
                        <PlayCircle className="w-2.5 h-2.5 text-[#F28C28]" />
                        <span>{step.timestamp_label}</span>
                      </span>
                    </div>
                    <div className="text-[10px] font-bold text-[#171717] leading-snug line-clamp-2">
                      {step.headline}
                    </div>
                    <div className="text-[9px] font-mono text-[#8C857A]">
                      f{step.frame}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Phase 3C: Live Goal Chance Progression Sparkline */}
          {ct.length >= 2 && (
            <div className="bg-white border border-[#E5E0D8] rounded-xl p-3 space-y-2 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center space-x-1.5">
                  <TrendingUp className="w-3.5 h-3.5 text-[#F28C28]" />
                  <span className="text-xs font-extrabold text-[#171717]">Goal Chance Progression</span>
                </div>
                <span className="text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#FAF7F2] border border-[#E5E0D8] text-[#525252]" title="Geometric threat heuristic (not calibrated historical xG)">
                  Heuristic • Not xG
                </span>
              </div>

              {mc && (
                <div className="flex items-center justify-between text-[10px] font-mono bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg px-2 py-1">
                  <span>Start: <strong className="text-[#171717]">{mc.chance_before_mistake_pct.toFixed(0)}%</strong></span>
                  <span className="text-[#F28C28] font-bold">→</span>
                  <span>Peak: <strong className="text-[#C8640C]">{mc.chance_after_mistake_pct.toFixed(0)}%</strong></span>
                  <span className="text-[#F28C28] font-bold">→</span>
                  <span>Shot: <strong className="text-red-600">{mc.chance_at_goal_pct.toFixed(0)}%</strong></span>
                </div>
              )}

              <svg viewBox={`0 0 ${chartW} ${chartH}`} className="w-full h-[80px] overflow-visible">
                <line x1={padX} y1={chartH - padY} x2={chartW - padX} y2={chartH - padY} stroke="#E5E0D8" strokeWidth="1" />
                {areaStr && <path d={areaStr} fill="rgba(242,140,40,0.14)" />}
                <polyline points={polylineStr} fill="none" stroke="#F28C28" strokeWidth="2" strokeLinejoin="round" />
                {chartPoints.map((pt, i) => {
                  const isEndpoint = i === 0 || i === chartPoints.length - 1;
                  const isPeak = pt.goal_chance_pct >= maxPct * 0.99;
                  return (
                    <g
                      key={`ct-${pt.frame}-${i}`}
                      className="cursor-pointer"
                      onClick={() => onJumpToFrame && onJumpToFrame(pt.frame, pt.time_s)}
                    >
                      <title>{`${pt.timestamp_label} (f${pt.frame}) — ${pt.goal_chance_pct.toFixed(1)}% • ${pt.ball_zone}`}</title>
                      <circle
                        cx={pt.cx}
                        cy={pt.cy}
                        r={isPeak || isEndpoint ? 3.8 : 2.3}
                        fill={isPeak ? '#dc2626' : '#F28C28'}
                        stroke="#ffffff"
                        strokeWidth="1"
                      />
                    </g>
                  );
                })}
                <text x={padX} y={chartH - 1} fontSize="8" fill="#8C857A" fontFamily="monospace">
                  {chartPoints[0].timestamp_label}
                </text>
                <text x={chartW - padX} y={chartH - 1} fontSize="8" fill="#8C857A" fontFamily="monospace" textAnchor="end">
                  {chartPoints[chartPoints.length - 1].timestamp_label}
                </text>
              </svg>
            </div>
          )}

          {/* Phase 3C: Scorer Approach, Live Options & Result-to-Goal */}
          {(sa || gfSummary || mc) && (
            <div className="bg-white border border-[#E5E0D8] rounded-xl p-3 space-y-2.5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center space-x-1.5">
                  <Route className="w-3.5 h-3.5 text-[#F28C28]" />
                  <span className="text-xs font-extrabold text-[#171717]">Scorer Approach &amp; Result to Goal</span>
                </div>
                {sa && (
                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C]">
                    {formatPattern(sa.approach_pattern)}
                  </span>
                )}
              </div>

              {sa && (
                <div className="grid grid-cols-3 gap-1.5 text-[10px] font-mono">
                  <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg p-1.5">
                    <span className="text-[9px] text-[#525252] block uppercase font-sans">Run Dist</span>
                    <strong className="text-[#171717]">{sa.run_distance_m.toFixed(1)}m</strong>
                  </div>
                  <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg p-1.5">
                    <span className="text-[9px] text-[#525252] block uppercase font-sans">Peak Speed</span>
                    <strong className="text-[#171717]">{sa.peak_speed_mps.toFixed(1)} m/s</strong>
                  </div>
                  <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg p-1.5">
                    <span className="text-[9px] text-[#525252] block uppercase font-sans">Burst Time</span>
                    <strong className="text-[#171717]">{sa.acceleration_burst_time}</strong>
                  </div>
                </div>
              )}

              {sa && sa.defenders_bypassed.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {sa.defenders_bypassed.map((b) => (
                    <span
                      key={b.player_id}
                      className="text-[10px] font-mono px-2 py-0.5 rounded-md bg-red-50 border border-red-200 text-red-700 font-bold"
                      title={`Gap grew ${b.min_gap_m.toFixed(1)}m → ${b.final_gap_m.toFixed(1)}m at ${b.timestamp_label}`}
                    >
                      Beat #{b.jersey} ({b.how_bypassed.replace(/_/g, ' ')})
                    </span>
                  ))}
                </div>
              )}

              {mc && mc.options.length > 0 && (
                <div className="space-y-1">
                  <span className="text-[9px] font-bold uppercase tracking-wider text-[#525252] block">
                    Attacker Options at {mc.timestamp_label}
                  </span>
                  <div className="space-y-1">
                    {mc.options.slice(0, 4).map((opt, idx) => (
                      <div
                        key={`${opt.action_type}-${opt.target_player_id ?? idx}`}
                        className={`flex items-center justify-between text-[10px] font-mono px-2 py-1 rounded-lg border ${
                          opt.is_actual_decision
                            ? 'bg-[#FEF3E8] border-[#F28C28] text-[#171717] font-bold'
                            : 'bg-[#FAF7F2] border-[#E5E0D8] text-[#525252]'
                        }`}
                      >
                        <span className="truncate font-sans">
                          {opt.label}
                          {opt.is_actual_decision && (
                            <span className="ml-1.5 text-[9px] font-bold text-[#C8640C] uppercase">Actual</span>
                          )}
                        </span>
                        <span className="shrink-0 ml-2">
                          {opt.goal_chance_pct.toFixed(0)}% ch • {opt.success_prob_pct.toFixed(0)}% ok
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {gfSummary && (
                <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg p-2 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] font-mono text-[#525252]">
                    <span>Dist: <strong className="text-[#171717]">{gfSummary.shot_distance_m.toFixed(1)}m</strong></span>
                    <span>Angle: <strong className="text-[#171717]">{gfSummary.open_goal_angle_deg.toFixed(1)}°</strong></span>
                    <span>Blocker: <strong className="text-[#171717]">{gfSummary.nearest_blocker_dist_m.toFixed(1)}m</strong></span>
                    {gfSummary.goalkeeper_offset_m !== null && (
                      <span>GK off-line: <strong className="text-[#171717]">{gfSummary.goalkeeper_offset_m.toFixed(1)}m</strong></span>
                    )}
                  </div>
                  <p className="text-[11px] text-[#171717] leading-relaxed">
                    {gfSummary.approach_to_goal_story}
                  </p>
                </div>
              )}
            </div>
          )}

          {/* Compact KPI Header */}
          <div className="grid grid-cols-2 gap-2">
            <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-2.5">
              <span className="text-[10px] uppercase font-bold tracking-wider text-[#525252] block">
                Mistakes Detected
              </span>
              <span className="text-lg font-extrabold font-mono text-[#171717]">
                {analysis.mistakes.length}
              </span>
              <span className="text-[10px] text-[#525252] block">
                {analysis.defending_team} defending x={analysis.defending_goal_x === 105 ? '105m' : '0m'}
                {analysis.goal_x_inferred ? ' (inferred)' : ''}
              </span>
            </div>

            <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-2.5" title={analysis.goal_frame ? `Frame ${analysis.goal_frame}` : undefined}>
              <span className="text-[10px] uppercase font-bold tracking-wider text-[#525252] block">
                Goal Time
              </span>
              <span className="text-lg font-extrabold font-mono text-[#171717]">
                {analysis.goal_timestamp_label ?? formatMatchTime(analysis.goal_time_s)}
              </span>
              <span className="text-[9px] font-mono text-[#8C857A] block">
                {analysis.goal_frame !== null ? `Frame ${analysis.goal_frame}` : 'Unavailable'}
              </span>
            </div>

            <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-2.5">
              <span className="text-[10px] uppercase font-bold tracking-wider text-[#525252] block">
                Data Quality
              </span>
              <span className="text-sm font-extrabold font-mono text-[#171717] block mt-0.5">
                {analysis.data_quality.status}
              </span>
              <span className="text-[10px] text-[#525252] block">
                Ball {analysis.data_quality.ball_coverage_pct.toFixed(1)}% • {analysis.data_quality.min_defenders} def
              </span>
            </div>

            <div className="bg-[#FEF3E8] border border-[#FCD8B3] rounded-xl p-2.5">
              <span className="text-[10px] uppercase font-bold tracking-wider text-[#C8640C] block">
                Max Ghost Reduction
              </span>
              <span className="text-lg font-extrabold font-mono text-[#F28C28]">
                {analysis.max_counterfactual_reduction_pct.toFixed(1)}%
              </span>
              <span className="text-[10px] text-[#7A4312] block">
                Attacking control drop
              </span>
            </div>
          </div>

          {/* Active Overlay Bar */}
          {activeMistake && (
            <div className="flex items-center justify-between bg-[#171717] text-[#F5F0E6] px-3 py-1.5 rounded-lg text-[11px]">
              <span className="truncate font-medium">
                Overlay: <strong className="text-[#F28C28]">{activeMistake.title}</strong>{' '}
                ({activeMistake.timestamp_label ?? formatMatchTime(activeMistake.time_s)})
                <span className="text-[9px] font-mono text-[#A39E93] ml-1">
                  f{activeMistake.ghost_fix?.frame ?? activeMistake.key_frame}
                </span>
              </span>
              <button
                type="button"
                onClick={onClearMistake}
                className="ml-2 p-0.5 rounded hover:bg-white/10 text-[#F5F0E6]"
                title="Clear pitch overlay"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Mistakes List */}
          {analysis.mistakes.length === 0 ? (
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-800 flex items-start space-x-2">
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600" />
              <div>
                <p className="font-bold">No Defensive Threshold Violations</p>
                <p className="text-[11px] text-emerald-700 mt-0.5">
                  No major structural, marking, or pressing errors crossed alert thresholds for {defendingTeam}.
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              {analysis.mistakes.map((mistake, idx) => {
                const isSelected =
                  activeMistake?.mistake_type === mistake.mistake_type &&
                  activeMistake?.key_frame === mistake.key_frame;
                const gf = mistake.ghost_fix;
                const tsLabel = mistake.timestamp_label ?? formatMatchTime(mistake.time_s);

                return (
                  <button
                    key={`${mistake.mistake_type}-${mistake.key_frame}-${idx}`}
                    type="button"
                    onClick={() => onSelectMistake(mistake)}
                    className={`w-full text-left p-3 rounded-xl border transition space-y-2 ${
                      isSelected
                        ? 'bg-[#FEF3E8]/70 border-[#F28C28] shadow-sm ring-1 ring-[#F28C28]/40'
                        : 'bg-white border-[#E5E0D8] hover:border-[#F28C28]/60 hover:bg-[#FAF7F2]'
                    }`}
                  >
                    {/* Header Row */}
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">
                          {formatMistakeType(mistake.mistake_type)}
                        </span>
                        <h4 className="text-xs font-extrabold text-[#171717] leading-snug">
                          {mistake.title}
                        </h4>
                      </div>
                      <span
                        className={`shrink-0 text-[10px] font-bold px-2 py-0.5 rounded-full border ${getSeverityBadgeClasses(mistake.severity)}`}
                      >
                        {mistake.severity} {mistake.severity_score.toFixed(2)}
                      </span>
                    </div>

                    {/* Meta Chips */}
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
                      <span
                        className="px-1.5 py-0.5 rounded bg-[#FAF7F2] border border-[#E5E0D8] text-[#171717] font-bold"
                        title={`Frame ${mistake.key_frame}`}
                      >
                        {tsLabel}
                        <span className="text-[9px] font-normal text-[#8C857A] ml-1">f{mistake.key_frame}</span>
                      </span>
                      {mistake.involved_defenders.length > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-red-50 border border-red-200 text-red-700 font-bold">
                          {defendingTeam}: {mistake.involved_defenders.map(formatJersey).join(', ')}
                        </span>
                      )}
                      {mistake.chance_delta_pct !== undefined && mistake.chance_delta_pct > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-[#171717] text-[#F5F0E6] font-bold">
                          +{mistake.chance_delta_pct.toFixed(1)}% chance
                        </span>
                      )}
                      {gf && (
                        <span className="inline-flex items-center space-x-1 px-1.5 py-0.5 rounded bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C] font-bold">
                          <Ghost className="w-3 h-3 text-[#F28C28]" />
                          <span>
                            {gf.danger_reduction_pct > 0
                              ? `Ghost -${gf.danger_reduction_pct.toFixed(1)}%`
                              : 'Ghost 0.0%'}
                          </span>
                        </span>
                      )}
                    </div>

                    {/* Evidence Explanation */}
                    <p className="text-[11px] text-[#3F3F46] leading-relaxed">
                      {mistake.tactical_explanation}
                    </p>

                    {/* Counterfactual Ghost Fix Detail */}
                    {gf && (
                      <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-lg p-2 space-y-1">
                        <div className="flex items-center justify-between text-[10px] font-mono text-[#525252]">
                          <span>
                            Ctrl before: <strong className="text-[#171717]">{(gf.attacking_control_before * 100).toFixed(1)}%</strong>
                          </span>
                          <span className="text-[#F28C28] font-bold">→</span>
                          <span>
                            After: <strong className="text-[#171717]">{(gf.attacking_control_after * 100).toFixed(1)}%</strong>
                          </span>
                        </div>
                        <p className="text-[10px] font-medium text-[#171717] leading-snug">
                          {gf.recommendation}
                        </p>
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {/* Compact Scientific Note */}
          <div className="p-2.5 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl text-[10px] text-[#525252] flex items-start space-x-1.5">
            <Info className="w-3.5 h-3.5 shrink-0 mt-0.5 text-[#F28C28]" />
            <span>
              Anonymous tracking IDs used. Ghost fixes hold all other players constant using Spearman TTI pitch control
              {analysis.goalkeeper_id ? ` (GK ${formatJersey(analysis.goalkeeper_id)} excluded from outfield line errors)` : ''}.
            </span>
          </div>
        </>
      )}
    </div>
  );
};
