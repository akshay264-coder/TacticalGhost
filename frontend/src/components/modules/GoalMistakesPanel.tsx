import React, { useState } from 'react';
import { GoalMistakeAnalysis, GoalMistakeItem } from '../../types/tactical';
import { AlertTriangle, ShieldAlert, Loader2, X, Ghost, Info, CheckCircle2, PlayCircle, Users, TrendingUp, Route, Sparkles, BarChart3, FileDown, AlertOctagon, Zap, ShieldCheck, ArrowRight } from 'lucide-react';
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
  lockDefendingTeam?: boolean;
  homeJerseyHex?: string;
  sequenceId?: string;
  sequenceDefendingTeam?: 'Home' | 'Away';
  activeChapterStep?: number | null;
  onSelectChapter?: (step: number, frame: number, timeS: number, linkedMistake: GoalMistakeItem | null) => void;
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

const formatRoleOrJersey = (
  playerId: string,
  roleLabels?: Record<string, { role: string; short_code: string; full_label: string; possessive_label: string }>
) => roleLabels?.[playerId]?.full_label || formatJersey(playerId);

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
  lockDefendingTeam = false,
  homeJerseyHex,
  sequenceId,
  sequenceDefendingTeam,
  activeChapterStep = null,
  onSelectChapter,
  onChangeDefendingTeam,
  activeMistake,
  onSelectMistake,
  onJumpToFrame,
  onClearMistake,
}) => {
  const isAnalyzingAttackingTeam =
    !lockDefendingTeam &&
    sequenceDefendingTeam !== undefined &&
    defendingTeam !== sequenceDefendingTeam;

  const [viewMode, setViewMode] = useState<'simple' | 'pro'>('simple');
  const [showOtherFactors, setShowOtherFactors] = useState<boolean>(false);
  const [exportingPdf, setExportingPdf] = useState<boolean>(false);
  const [exportDone, setExportDone] = useState<boolean>(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const handleExportPdf = async () => {
    if (!sequenceId || exportingPdf) return;
    setExportError(null);
    setExportDone(false);
    setExportingPdf(true);
    try {
      const res = await generateTacticalReport({
        report_type: 'goal_mistake_dossier',
        sequence_id: sequenceId,
        defending_team: lockDefendingTeam ? 'Home' : defendingTeam,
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
      window.setTimeout(() => setExportDone(false), 3000);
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
              className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl text-[11px] font-bold transition shadow-sm disabled:opacity-50 ${
                exportDone
                  ? 'bg-emerald-600 text-white'
                  : 'bg-[#171717] hover:bg-[#2a2a2a] text-[#F5F0E6]'
              }`}
              title="Generate and download Goal Mistake PDF dossier"
            >
              {exportingPdf ? (
                <Loader2 className="w-3.5 h-3.5 text-[#F28C28] animate-spin" />
              ) : exportDone ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-white" />
              ) : (
                <FileDown className="w-3.5 h-3.5 text-[#F28C28]" />
              )}
              <span>{exportingPdf ? 'Generating...' : exportDone ? 'PDF Downloaded' : 'Export PDF Report'}</span>
            </button>
          )}
          {lockDefendingTeam ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="inline-flex items-center space-x-2 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl px-2.5 py-1.5">
                <span
                  className="w-3 h-3 rounded-full border border-black/20 shrink-0"
                  style={{ backgroundColor: homeJerseyHex || '#3b82f6' }}
                />
                <span className="text-[11px] font-bold text-[#171717] whitespace-nowrap">
                  Defending: Home Team
                </span>
              </div>
              {sequenceId?.startsWith('vid_') &&
                analysis?.player_role_labels &&
                Object.keys(analysis.player_role_labels).length > 0 && (
                  <span
                    className="inline-flex items-center space-x-1 text-[10px] font-medium text-[#525252] bg-white border border-[#E5E0D8] rounded-full px-2 py-0.5"
                    title="Spatial roles are inferred from each player's median position inside the analyzed clip window, not official team sheets."
                  >
                    <Info className="w-3 h-3 text-[#F28C28]" />
                    <span>Roles inferred from clip positioning</span>
                  </span>
                )}
            </div>
          ) : (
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
          )}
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

      {!loading && !error && analysis && analysis.suppression_reason === 'NO_PITCH_FOOTAGE' && (
        <div className="p-4 bg-[#FEF3E8] border border-[#FCD8B3] rounded-2xl text-xs text-[#8A4608] flex items-start space-x-3">
          <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-[#F28C28]" />
          <div className="space-y-1">
            <p className="font-extrabold text-[#171717]">No Live Football Pitch Detected</p>
            <p className="leading-relaxed">
              {analysis.summary ||
                'This window looks like an intro, title card, or replay graphic. Drag the clip window past the intro onto live match footage and re-analyze.'}
            </p>
          </div>
        </div>
      )}

      {!loading && !error && analysis && analysis.suppression_reason !== 'NO_PITCH_FOOTAGE' && viewMode === 'simple' && ss && (() => {
        const startPct = Math.round(
          mc?.chance_before_mistake_pct ?? ct[0]?.goal_chance_pct ?? 10
        );
        const peakPct = Math.round(
          Math.max(
            startPct,
            mc?.chance_after_mistake_pct ??
              (ct.length ? Math.max(...ct.map((p) => p.goal_chance_pct)) : startPct)
          )
        );
        const goalPct = Math.round(
          mc?.chance_at_goal_pct ??
            gfSummary?.final_goal_chance_pct ??
            ct[ct.length - 1]?.goal_chance_pct ??
            peakPct
        );
        const meterWidth = Math.max(8, Math.min(100, Math.max(peakPct, goalPct)));

        const plb = ss.plain_language_breakdown;
        const primaryM = analysis.mistakes[0] ?? null;
        const otherCount = plb?.other_factors_count ?? Math.max(0, analysis.mistakes.length - 1);

        return (
          <div className="space-y-3.5">
            {/* Hero Dark Banner: THE 1 Main Mistake That Caused the Goal */}
            <div className="bg-[#171717] text-[#F5F0E6] rounded-2xl p-5 sm:p-6 space-y-3.5 shadow-sm border border-[#2a2a2a]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex items-center space-x-1.5 text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-[#F28C28] text-white">
                  <span>{analysis.mistakes.length === 0 ? 'Defensive Summary' : 'The 1 Main Mistake'}</span>
                </div>
                {plb?.primary_mistake?.mistake_title_plain && (
                  <span className="text-[11px] font-bold text-[#FCD8B3]">
                    {plb.primary_mistake.mistake_title_plain}
                  </span>
                )}
              </div>

              <h4 className="text-lg sm:text-xl font-extrabold leading-snug tracking-tight text-white">
                {plb?.one_line_story || ss.headline}
              </h4>

              {/* Clean Intuition Danger Bar (no xG/decimal jargon in Simple mode) */}
              <div className="space-y-1.5 pt-1">
                <div className="flex items-center justify-between text-[11px] font-semibold">
                  <span className="text-amber-300">Start of attack</span>
                  <span className="text-red-400">
                    {goalPct >= 45 ? 'Big scoring chance' : goalPct >= 25 ? 'Good scoring chance' : 'Tough scoring chance'}
                  </span>
                </div>
                <div className="w-full h-2.5 rounded-full bg-white/10 overflow-hidden p-0.5">
                  <div
                    className="h-full rounded-full transition-all duration-700 ease-out"
                    style={{
                      width: `${meterWidth}%`,
                      background: 'linear-gradient(90deg, #f59e0b 0%, #F28C28 50%, #ef4444 100%)',
                    }}
                  />
                </div>
              </div>
            </div>

            {/* Phase 15: High-Contrast 3-Step Cause & Effect Story */}
            {plb && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 space-y-1.5 min-w-0">
                  <div className="inline-flex items-center space-x-1.5 text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200">
                    <AlertOctagon className="w-3 h-3" />
                    <span>1. What Went Wrong</span>
                  </div>
                  <p className="text-xs font-bold text-[#171717]">{plb.primary_mistake.who_plain}</p>
                  <p className="text-xs text-[#3F3F46] leading-relaxed">
                    {plb.primary_mistake.what_went_wrong}
                  </p>
                </div>

                <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 space-y-1.5 min-w-0">
                  <div className="inline-flex items-center space-x-1.5 text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-[#FEF3E8] text-[#C8640C] border border-[#FCD8B3]">
                    <Zap className="w-3 h-3" />
                    <span>2. Why the Opponent Scored</span>
                  </div>
                  <p className="text-xs text-[#3F3F46] leading-relaxed pt-0.5">
                    {plb.primary_mistake.why_opponent_scored}
                  </p>
                </div>

                <div className="bg-emerald-50/70 border border-emerald-200 rounded-2xl p-4 flex flex-col justify-between gap-2.5 min-w-0">
                  <div className="space-y-1.5">
                    <div className="inline-flex items-center space-x-1.5 text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-200">
                      <ShieldCheck className="w-3 h-3" />
                      <span>3. The Simple Fix</span>
                    </div>
                    <p className="text-xs text-emerald-950 font-medium leading-relaxed">
                      {plb.primary_mistake.simple_fix}
                    </p>
                  </div>
                  {primaryM && (
                    <button
                      type="button"
                      onClick={() => onSelectMistake(primaryM)}
                      className="inline-flex items-center justify-center space-x-1.5 px-3 py-1.5 rounded-xl bg-[#171717] hover:bg-[#2a2a2a] text-[#F5F0E6] text-[11px] font-bold transition"
                    >
                      <Ghost className="w-3.5 h-3.5 text-[#F28C28]" />
                      <span>Show Fix on Pitch</span>
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Collapsed Secondary Contributing Factors */}
            {otherCount > 0 && (
              <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl overflow-hidden">
                <button
                  type="button"
                  onClick={() => setShowOtherFactors((prev) => !prev)}
                  className="w-full px-3.5 py-2 flex items-center justify-between text-[11px] font-bold text-[#525252] hover:text-[#171717] transition"
                >
                  <span>
                    {showOtherFactors
                      ? `Hide ${otherCount} smaller contributing factor${otherCount === 1 ? '' : 's'}`
                      : `Show ${otherCount} smaller contributing factor${otherCount === 1 ? '' : 's'}`}
                  </span>
                  <ArrowRight className={`w-3.5 h-3.5 transition-transform ${showOtherFactors ? 'rotate-90 text-[#F28C28]' : ''}`} />
                </button>
                {showOtherFactors && (
                  <div className="px-3.5 pb-3 space-y-1.5 border-t border-[#E5E0D8] pt-2">
                    {analysis.mistakes.slice(1).map((sm, idx) => (
                      <button
                        key={`${sm.mistake_type}-${sm.key_frame}-${idx}`}
                        type="button"
                        onClick={() => onSelectMistake(sm)}
                        className="w-full text-left px-3 py-2 rounded-lg bg-white border border-[#E5E0D8] hover:border-[#F28C28] text-xs transition flex items-center justify-between gap-2"
                      >
                        <span className="font-semibold text-[#171717] truncate">{sm.title}</span>
                        <span className="font-mono text-[10px] text-[#C8640C] shrink-0">
                          {sm.timestamp_label ?? formatMatchTime(sm.time_s)}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Clean Zero-Mistake Card inside Simple Breakdown */}
            {analysis.mistakes.length === 0 && (
              <div className="p-3.5 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-900 flex items-start space-x-2.5">
                <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600" />
                <div>
                  <p className="font-extrabold">Disciplined Defending — No Critical Error Detected</p>
                  <p className="text-[11px] text-emerald-800 mt-0.5">
                    Defensive structure, marking, and pressing stayed within alert thresholds throughout this sequence.
                  </p>
                </div>
              </div>
            )}

            {/* Clean 2x2 Grid of Numbered Story Chapter Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {ss.story_chapters.map((ch) => {
                const linkedMistake = ch.highlight_mistake_type
                  ? analysis.mistakes.find((m) => m.mistake_type === ch.highlight_mistake_type) ?? null
                  : null;
                const isSelected =
                  (activeChapterStep !== null && activeChapterStep === ch.step) ||
                  (activeChapterStep === null &&
                    linkedMistake !== null &&
                    activeMistake?.mistake_type === linkedMistake.mistake_type &&
                    activeMistake?.key_frame === linkedMistake.key_frame);
                const stepNum = String(ch.step).padStart(2, '0');
                const cleanTitle = ch.title.replace(/^\d+\.\s*/, '');

                return (
                  <button
                    key={ch.step}
                    type="button"
                    onClick={() => {
                      if (onSelectChapter) {
                        onSelectChapter(ch.step, ch.frame, ch.time_s, linkedMistake);
                      } else if (linkedMistake) {
                        onSelectMistake(linkedMistake);
                      } else if (onJumpToFrame) {
                        onJumpToFrame(ch.frame, ch.time_s);
                      }
                    }}
                    className={`group text-left p-4 rounded-2xl border transition flex flex-col justify-between gap-2.5 min-w-0 ${
                      isSelected
                        ? 'bg-[#FEF3E8] border-[#F28C28] ring-2 ring-[#F28C28]/40 shadow-sm'
                        : 'bg-white border-[#E5E0D8] hover:border-[#F28C28]/70 hover:bg-[#FAF7F2]'
                    }`}
                  >
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center space-x-2 min-w-0">
                          <span
                            className={`shrink-0 w-7 h-7 rounded-lg text-xs font-extrabold font-mono flex items-center justify-center ${
                              isSelected
                                ? 'bg-[#F28C28] text-white'
                                : 'bg-[#171717] text-[#F5F0E6]'
                            }`}
                          >
                            {stepNum}
                          </span>
                          <span className="text-sm font-extrabold text-[#171717] leading-tight">
                            {cleanTitle}
                          </span>
                        </div>
                        <span className="shrink-0 inline-flex items-center space-x-1 text-[11px] font-mono font-bold px-2.5 py-0.5 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] text-[#C8640C]">
                          <PlayCircle className="w-3 h-3 text-[#F28C28]" />
                          <span>{ch.time_label}</span>
                        </span>
                      </div>
                      <p className="text-xs text-[#3F3F46] leading-relaxed">
                        {ch.body}
                      </p>
                    </div>
                    <div className="flex items-center justify-end text-[11px] font-bold text-[#C8640C] group-hover:text-[#F28C28] transition">
                      <span>Jump to moment</span>
                      <ArrowRight className="w-3.5 h-3.5 ml-1 group-hover:translate-x-0.5 transition-transform" />
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Distinct 3-Column Takeaway Strip */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
              {ss.key_takeaways.slice(0, 3).map((tk, idx) => {
                const lbl = tk.label.toLowerCase();
                const Icon = lbl.includes('error') || lbl.includes('mistake')
                  ? AlertOctagon
                  : lbl.includes('turn') || lbl.includes('point')
                  ? Zap
                  : ShieldCheck;
                const badgeCls = lbl.includes('error') || lbl.includes('mistake')
                  ? 'bg-red-50 text-red-700 border-red-200'
                  : lbl.includes('turn') || lbl.includes('point')
                  ? 'bg-[#FEF3E8] text-[#C8640C] border-[#FCD8B3]'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200';
                return (
                  <div
                    key={idx}
                    className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3.5 space-y-1.5"
                  >
                    <div className={`inline-flex items-center space-x-1.5 text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-md border ${badgeCls}`}>
                      <Icon className="w-3 h-3" />
                      <span>{tk.label}</span>
                    </div>
                    <p className="text-xs text-[#171717] font-medium leading-snug">
                      {tk.text}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })()}

      {!loading && !error && analysis && analysis.suppression_reason !== 'NO_PITCH_FOOTAGE' && (viewMode === 'pro' || !ss) && (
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
                <span
                  className="text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#FEF3E8] border border-[#FCD8B3] text-[#C8640C]"
                  title={
                    analysis.model_meta
                      ? `Calibrated scikit-learn logistic xG • ROC-AUC ${analysis.model_meta.roc_auc?.toFixed(3) ?? '—'} • Brier ${analysis.model_meta.brier_score?.toFixed(3) ?? '—'} (${analysis.model_meta.training_source})`
                      : 'Calibrated scikit-learn logistic xG model'
                  }
                >
                  CALIBRATED ML • xG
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
                      Beat {b.display_label || analysis.player_role_labels?.[b.player_id]?.full_label || `#${b.jersey}`} ({b.how_bypassed.replace(/_/g, ' ')})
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
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-900 flex items-start space-x-2.5">
              <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5 text-emerald-600" />
              <div>
                <p className="font-extrabold">Disciplined Defending — No Critical Error Detected</p>
                <p className="text-[11px] text-emerald-800 mt-0.5">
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
                          {mistake.involved_defenders
                            .map((id) => formatRoleOrJersey(id, analysis.player_role_labels))
                            .join(', ')}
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
                            {gf.display_label || formatRoleOrJersey(gf.culprit_player_id, analysis.player_role_labels)} • Ctrl:{' '}
                            <strong className="text-[#171717]">{(gf.attacking_control_before * 100).toFixed(1)}%</strong>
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
              {analysis.goalkeeper_id
                ? ` (${formatRoleOrJersey(analysis.goalkeeper_id, analysis.player_role_labels)} excluded from outfield line errors)`
                : ''}.
            </span>
          </div>
        </>
      )}
    </div>
  );
};
