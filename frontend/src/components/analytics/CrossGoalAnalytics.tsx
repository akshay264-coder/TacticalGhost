import React, { useState, useEffect, useCallback } from 'react';
import {
  BarChart3,
  Download,
  RefreshCw,
  Loader2,
  AlertCircle,
  ExternalLink,
  TrendingUp,
  ShieldCheck,
  Database,
  ChevronDown,
  Activity,
} from 'lucide-react';
import {
  CrossGoalSourceFilter,
  CrossGoalSummary,
  CrossGoalTeamFilter,
  GoalLedgerRow,
  XgModelValidationReport,
} from '../../types/crossGoal';
import {
  fetchCrossGoalSummary,
  fetchXgModelValidation,
  getCrossGoalCsvExportUrl,
  syncCrossGoalClips,
} from '../../services/crossGoalApi';
import { ActionToast, ToastNotice } from '../common/ActionToast';

interface CrossGoalAnalyticsProps {
  onOpenSequence: (sequenceId: string, sourceType: 'metrica' | 'video') => void;
  analyticsVersion?: number;
}

const formatLabel = (raw: string | null | undefined): string => {
  if (!raw) return '—';
  return raw
    .toLowerCase()
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
};

export const CrossGoalAnalytics: React.FC<CrossGoalAnalyticsProps> = ({
  onOpenSequence,
  analyticsVersion = 0,
}) => {
  const [sourceFilter, setSourceFilter] = useState<CrossGoalSourceFilter>('all');
  const [teamFilter, setTeamFilter] = useState<CrossGoalTeamFilter>('all');
  const [summary, setSummary] = useState<CrossGoalSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [csvFeedback, setCsvFeedback] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastNotice | null>(null);
  const showToast = useCallback((kind: 'success' | 'error', message: string) => {
    setToast({ id: Date.now() + Math.random(), kind, message });
  }, []);
  const [validationOpen, setValidationOpen] = useState<boolean>(false);
  const [validationReport, setValidationReport] = useState<XgModelValidationReport | null>(null);
  const [validationLoading, setValidationLoading] = useState<boolean>(false);

  const toggleValidationCard = async () => {
    const next = !validationOpen;
    setValidationOpen(next);
    if (next && !validationReport && !validationLoading) {
      setValidationLoading(true);
      try {
        const rep = await fetchXgModelValidation();
        setValidationReport(rep);
      } catch (err) {
        console.error('Failed to fetch xG model validation:', err);
      } finally {
        setValidationLoading(false);
      }
    }
  };

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchCrossGoalSummary(sourceFilter, teamFilter);
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cross-goal analytics.');
    } finally {
      setLoading(false);
    }
  }, [sourceFilter, teamFilter]);

  useEffect(() => {
    loadSummary();
  }, [loadSummary, analyticsVersion]);

  const handleSyncAll = async () => {
    setSyncing(true);
    setError(null);
    setSyncMessage(null);
    try {
      const res = await syncCrossGoalClips();
      const msg = `Synced ${res.synced_count} clip${res.synced_count === 1 ? '' : 's'}`;
      setSyncMessage(msg);
      showToast('success', msg);
      await loadSummary();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Sync failed.';
      setError(msg);
      showToast('error', msg);
    } finally {
      setSyncing(false);
    }
  };

  const maxOcc = Math.max(
    1,
    ...(summary?.mistake_breakdown.map((r) => r.occurrences) ?? [1])
  );

  return (
    <div className="space-y-5 text-[#171717]">
      {/* Header & Controls */}
      <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 sm:p-5 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex items-center space-x-3">
          <div className="w-10 h-10 rounded-xl bg-[#FEF3E8] border border-[#FCD8B3] flex items-center justify-center text-[#F28C28]">
            <BarChart3 className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-extrabold tracking-tight text-[#171717]">
              Cross-Goal Mistake Intelligence
            </h2>
            <p className="text-xs text-[#525252]">
              SQLite-backed aggregations across Metrica matches and uploaded video clips with ranked impact &amp; CSV export.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Source Filter */}
          <div className="inline-flex rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] p-0.5 text-xs font-bold">
            {([
              { id: 'all', label: 'All' },
              { id: 'metrica', label: 'Metrica' },
              { id: 'video', label: 'Uploaded Videos' },
            ] as const).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setSourceFilter(opt.id)}
                className={`px-2.5 py-1.5 rounded-lg transition whitespace-nowrap ${
                  sourceFilter === opt.id
                    ? 'bg-[#171717] text-[#F5F0E6]'
                    : 'text-[#525252] hover:text-[#171717]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {/* Defending Team Filter */}
          <div className="inline-flex rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] p-0.5 text-xs font-bold">
            {([
              { id: 'all', label: 'All Teams' },
              { id: 'Home', label: 'Home' },
              { id: 'Away', label: 'Away' },
            ] as const).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setTeamFilter(opt.id)}
                className={`px-2.5 py-1.5 rounded-lg transition whitespace-nowrap ${
                  teamFilter === opt.id
                    ? 'bg-[#F28C28] text-white'
                    : 'text-[#525252] hover:text-[#171717]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={syncing}
            onClick={handleSyncAll}
            className="inline-flex items-center space-x-1.5 px-3 py-2 rounded-xl bg-[#FAF7F2] hover:bg-[#F0EAE0] border border-[#E5E0D8] text-xs font-bold text-[#171717] transition disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 text-[#F28C28] ${syncing ? 'animate-spin' : ''}`} />
            <span>{syncing ? 'Syncing...' : 'Sync All Clips'}</span>
          </button>

          <a
            href={getCrossGoalCsvExportUrl(sourceFilter, teamFilter)}
            download="tacticalghost_goal_mistakes.csv"
            onClick={() => {
              setCsvFeedback('CSV Downloaded');
              showToast('success', 'CSV exported');
              window.setTimeout(() => setCsvFeedback(null), 3000);
            }}
            className="inline-flex items-center space-x-1.5 px-3.5 py-2 rounded-xl bg-[#F28C28] hover:bg-[#E07B18] text-white text-xs font-bold shadow-sm transition whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{csvFeedback || 'Export CSV'}</span>
          </a>
        </div>
      </div>

      <ActionToast toast={toast} onDismiss={() => setToast(null)} />

      {/* Feedback banners */}
      {syncMessage && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-xl text-xs font-semibold flex items-center space-x-2">
          <Database className="w-4 h-4 text-emerald-600" />
          <span>{syncMessage}</span>
        </div>
      )}

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-xl text-xs flex items-center space-x-2">
          <AlertCircle className="w-4 h-4 shrink-0 text-red-600" />
          <span>{error}</span>
        </div>
      )}

      {loading && (
        <div className="bg-white border border-[#E5E0D8] rounded-2xl p-12 flex flex-col items-center justify-center space-y-2 text-[#525252]">
          <Loader2 className="w-6 h-6 animate-spin text-[#F28C28]" />
          <span className="text-xs font-medium">Querying SQLite cross-goal analytics...</span>
        </div>
      )}

      {!loading && summary && (
        <>
          {/* 4 KPI Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm">
              <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">
                Goals Analyzed
              </span>
              <div className="text-2xl font-extrabold font-mono text-[#171717] mt-1">
                {summary.kpis.total_goals_analyzed}
              </div>
              <span className="text-[11px] text-[#525252]">
                {summary.kpis.total_mistakes_logged} total mistakes logged
              </span>
            </div>

            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm">
              <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">
                Most Costly Mistake
              </span>
              <div className="text-sm font-extrabold text-[#171717] mt-2 leading-snug">
                {formatLabel(summary.kpis.top_mistake_type)}
              </div>
              <span className="text-[11px] text-[#C8640C] font-semibold">
                Rank #1 by occurrences &amp; spike
              </span>
            </div>

            <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm">
              <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block flex items-center space-x-1">
                <TrendingUp className="w-3.5 h-3.5 text-[#F28C28]" />
                <span>Avg Chance Spike</span>
              </span>
              <div className="text-2xl font-extrabold font-mono text-[#171717] mt-1">
                +{summary.kpis.avg_chance_spike_pct.toFixed(1)}%
              </div>
              <span className="text-[11px] text-[#525252]">Heuristic threat delta</span>
            </div>

            <div className="bg-[#FEF3E8] border border-[#FCD8B3] rounded-2xl p-4 shadow-sm">
              <span className="text-[10px] font-bold uppercase tracking-wider text-[#C8640C] block flex items-center space-x-1">
                <ShieldCheck className="w-3.5 h-3.5 text-[#F28C28]" />
                <span>Avg Ghost Fix Saved</span>
              </span>
              <div className="text-2xl font-extrabold font-mono text-[#F28C28] mt-1">
                -{summary.kpis.avg_ghost_reduction_pct.toFixed(1)}%
              </div>
              <span className="text-[11px] text-[#7A4312]">Attacking control drop</span>
            </div>
          </div>

          {/* Mistake Impact Ranking + Secondary Breakdowns */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {/* Horizontal Ranked Bar Chart */}
            <div className="lg:col-span-7 bg-white border border-[#E5E0D8] rounded-2xl p-5 shadow-sm space-y-3">
              <div className="flex items-center justify-between border-b border-[#E5E0D8] pb-2">
                <h3 className="text-sm font-extrabold text-[#171717]">Mistake Impact Ranking</h3>
                <span className="text-[10px] font-mono text-[#525252]">RANK() OVER SQL Window</span>
              </div>
              {summary.mistake_breakdown.length === 0 ? (
                <div className="py-8 text-center text-xs text-[#525252]">
                  No mistakes recorded for the selected filters.
                </div>
              ) : (
                <div className="space-y-3">
                  {summary.mistake_breakdown.map((row) => {
                    const widthPct = Math.max(8, (row.occurrences / maxOcc) * 100);
                    return (
                      <div key={row.mistake_type} className="space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-1 text-xs">
                          <div className="flex items-center space-x-2">
                            <span className="text-[10px] font-mono font-extrabold px-1.5 py-0.5 rounded bg-[#171717] text-[#F5F0E6]">
                              #{row.impact_rank}
                            </span>
                            <span className="font-bold text-[#171717]">{formatLabel(row.mistake_type)}</span>
                          </div>
                          <div className="flex items-center space-x-2 text-[10px] font-mono text-[#525252]">
                            <span><strong className="text-[#171717]">{row.occurrences}</strong> ({row.share_pct}%)</span>
                            <span className="text-[#C8640C] font-bold">+{row.avg_chance_delta_pct.toFixed(1)}% ch</span>
                            <span className="text-emerald-700 font-bold">-{row.avg_ghost_reduction_pct.toFixed(1)}% fix</span>
                          </div>
                        </div>
                        <div className="w-full h-2.5 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] overflow-hidden">
                          <div
                            className="h-full bg-[#F28C28] rounded-full transition-all"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Escape Mechanisms + Scorer Approach Patterns */}
            <div className="lg:col-span-5 space-y-4">
              <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm space-y-2.5">
                <h3 className="text-sm font-extrabold text-[#171717] border-b border-[#E5E0D8] pb-2">
                  How Attackers Escaped
                </h3>
                {summary.escape_breakdown.length === 0 ? (
                  <p className="text-xs text-[#525252] py-2">No escape mechanisms recorded yet.</p>
                ) : (
                  <div className="space-y-2">
                    {summary.escape_breakdown.map((row) => (
                      <div
                        key={row.mechanism_type}
                        className="flex items-center justify-between px-3 py-2 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-xs"
                      >
                        <span className="font-bold text-[#171717]">{formatLabel(row.mechanism_type)}</span>
                        <span className="font-mono text-[11px] font-bold text-[#C8640C]">
                          {row.occurrences} ({row.share_pct}%)
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 shadow-sm space-y-2.5">
                <h3 className="text-sm font-extrabold text-[#171717] border-b border-[#E5E0D8] pb-2">
                  Scorer Approach Patterns
                </h3>
                {summary.approach_breakdown.length === 0 ? (
                  <p className="text-xs text-[#525252] py-2">No approach patterns recorded yet.</p>
                ) : (
                  <div className="space-y-2">
                    {summary.approach_breakdown.map((row) => (
                      <div
                        key={row.approach_pattern}
                        className="flex items-center justify-between px-3 py-2 rounded-xl bg-[#FAF7F2] border border-[#E5E0D8] text-xs"
                      >
                        <span className="font-bold text-[#171717]">{formatLabel(row.approach_pattern)}</span>
                        <span className="font-mono text-[11px] text-[#525252]">
                          <strong className="text-[#171717]">{row.occurrences}×</strong> • {row.avg_shot_chance_pct.toFixed(0)}% shot
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Analyzed Goals Ledger Table */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl p-4 sm:p-5 shadow-sm space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5E0D8] pb-2">
              <h3 className="text-sm font-extrabold text-[#171717]">Analyzed Goals Ledger</h3>
              <span className="text-[11px] text-[#525252] font-mono">
                {summary.goals_ledger.length} row{summary.goals_ledger.length === 1 ? '' : 's'}
              </span>
            </div>

            {summary.goals_ledger.length === 0 ? (
              <div className="py-8 text-center text-xs text-[#525252]">
                No goals stored matching these filters. Click <strong>Sync All Clips</strong> to index curated Metrica goals and uploaded clips.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-[#E5E0D8] text-[10px] uppercase tracking-wider text-[#525252]">
                      <th className="py-2 pr-3">Goal / Sequence</th>
                      <th className="py-2 pr-3">Source</th>
                      <th className="py-2 pr-3">Defending</th>
                      <th className="py-2 pr-3">Time</th>
                      <th className="py-2 pr-3">Start → Shot</th>
                      <th className="py-2 pr-3">Max Ghost Save</th>
                      <th className="py-2 pr-3">Headline</th>
                      <th className="py-2 text-right">Open</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5E0D8]">
                    {summary.goals_ledger.map((row: GoalLedgerRow) => (
                      <tr key={row.analysis_key} className="hover:bg-[#FAF7F2] transition">
                        <td className="py-2.5 pr-3 font-bold text-[#171717] max-w-[260px] truncate" title={row.title}>
                          {row.title}
                        </td>
                        <td className="py-2.5 pr-3 whitespace-nowrap">
                          <span
                            className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border ${
                              row.source_type === 'video'
                                ? 'bg-[#FEF3E8] text-[#C8640C] border-[#FCD8B3]'
                                : 'bg-[#FAF7F2] text-[#525252] border-[#E5E0D8]'
                            }`}
                          >
                            {row.source_type}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 font-semibold text-[#171717] whitespace-nowrap">
                          {row.defending_team}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[#171717] whitespace-nowrap">
                          {row.goal_timestamp_label || '—'}
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[#525252] whitespace-nowrap">
                          {row.start_chance_pct !== null ? `${row.start_chance_pct.toFixed(0)}%` : '—'}
                          {' → '}
                          <strong className="text-[#171717]">
                            {row.shot_chance_pct !== null ? `${row.shot_chance_pct.toFixed(0)}%` : '—'}
                          </strong>
                        </td>
                        <td className="py-2.5 pr-3 font-mono font-bold text-[#C8640C] whitespace-nowrap">
                          -{row.max_ghost_reduction_pct.toFixed(1)}%
                        </td>
                        <td className="py-2.5 pr-3 text-[#3F3F46] max-w-[260px] truncate" title={row.headline || ''}>
                          {row.headline || '—'}
                        </td>
                        <td className="py-2.5 text-right">
                          <button
                            type="button"
                            onClick={() => onOpenSequence(row.sequence_id, row.source_type)}
                            className="inline-flex items-center space-x-1 px-2.5 py-1 rounded-lg bg-white hover:bg-[#FEF3E8] border border-[#E5E0D8] hover:border-[#F28C28] text-[11px] font-bold text-[#171717] transition whitespace-nowrap"
                          >
                            <span>{row.source_type === 'video' ? 'Video Lab' : 'Inspect'}</span>
                            <ExternalLink className="w-3 h-3 text-[#F28C28]" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Collapsible Model Validation (xG Calibration) Card */}
          <div className="bg-white border border-[#E5E0D8] rounded-2xl shadow-sm overflow-hidden">
            <button
              type="button"
              onClick={toggleValidationCard}
              className="w-full px-5 py-4 flex items-center justify-between text-left hover:bg-[#FAF7F2] transition"
            >
              <div className="flex items-center space-x-2.5">
                <Activity className="w-4 h-4 text-[#F28C28]" />
                <div>
                  <h3 className="text-sm font-extrabold text-[#171717]">
                    Model Validation (xG Calibration)
                  </h3>
                  <p className="text-[11px] text-[#525252]">
                    Held-out 80/20 stratified validation metrics, calibration curve, and feature weights for the scikit-learn shot-threat model.
                  </p>
                </div>
              </div>
              <ChevronDown
                className={`w-4 h-4 text-[#525252] transition-transform ${validationOpen ? 'rotate-180' : ''}`}
              />
            </button>

            {validationOpen && (
              <div className="border-t border-[#E5E0D8] p-5 space-y-4">
                {validationLoading && (
                  <div className="py-6 flex items-center justify-center space-x-2 text-xs text-[#525252]">
                    <Loader2 className="w-4 h-4 animate-spin text-[#F28C28]" />
                    <span>Computing calibration metrics...</span>
                  </div>
                )}

                {!validationLoading && validationReport && (() => {
                  const bins = validationReport.calibration_bins;
                  const maxW = Math.max(0.1, ...validationReport.feature_weights.map((f) => Math.abs(f.weight)));
                  const svgW = 260;
                  const svgH = 190;
                  const pad = 28;
                  const plotW = svgW - pad * 2;
                  const plotH = svgH - pad * 2;
                  const sx = (p: number) => pad + Math.max(0, Math.min(1, p)) * plotW;
                  const sy = (p: number) => svgH - pad - Math.max(0, Math.min(1, p)) * plotH;
                  const curvePts = bins.filter((b) => b.count > 0).map((b) => `${sx(b.mean_predicted_prob)},${sy(b.observed_goal_rate)}`).join(' ');

                  return (
                    <div className="space-y-4">
                      {/* Metric pills */}
                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                        <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">ROC-AUC</span>
                          <span className="text-xl font-extrabold font-mono text-[#171717]">{validationReport.roc_auc.toFixed(3)}</span>
                        </div>
                        <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">Brier Score</span>
                          <span className="text-xl font-extrabold font-mono text-[#171717]">{validationReport.brier_score.toFixed(3)}</span>
                          <span className="text-[9px] text-[#525252] block">Combined test split</span>
                        </div>
                        <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-3">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-700 block">
                            Real-Shots-Only Brier
                          </span>
                          <span className="text-xl font-extrabold font-mono text-emerald-800">
                            {validationReport.real_shots_validation?.brier_score !== null &&
                            validationReport.real_shots_validation?.brier_score !== undefined
                              ? validationReport.real_shots_validation.brier_score.toFixed(3)
                              : 'N/A'}
                          </span>
                          <span className="text-[9px] text-emerald-700 block">
                            n={validationReport.real_shots_validation?.sample_count ?? validationReport.real_shot_count ?? validationReport.metrica_shots_included} out-of-fold Metrica shots
                          </span>
                        </div>
                        <div className="bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-[#525252] block">Log Loss</span>
                          <span className="text-xl font-extrabold font-mono text-[#171717]">{validationReport.log_loss.toFixed(3)}</span>
                        </div>
                        <div className="bg-[#FEF3E8] border border-[#FCD8B3] rounded-xl p-3">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-[#C8640C] block">Training Split</span>
                          <span className="text-xl font-extrabold font-mono text-[#F28C28]">{validationReport.sample_count}</span>
                          <span className="text-[9px] text-[#7A4312] block">
                            {validationReport.real_shot_count ?? validationReport.metrica_shots_included} real Metrica shots + {validationReport.prior_sample_count ?? validationReport.geometry_priors_count} geometric priors
                          </span>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
                        {/* SVG Calibration Curve */}
                        <div className="lg:col-span-5 bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl p-3 space-y-1.5">
                          <span className="text-[11px] font-extrabold text-[#171717] block">
                            Calibration Curve (Predicted vs Observed)
                          </span>
                          <svg viewBox={`0 0 ${svgW} ${svgH}`} className="w-full max-w-[300px] h-auto">
                            <line x1={pad} y1={svgH - pad} x2={svgW - pad} y2={svgH - pad} stroke="#cbd5e1" strokeWidth="1" />
                            <line x1={pad} y1={pad} x2={pad} y2={svgH - pad} stroke="#cbd5e1" strokeWidth="1" />
                            {/* Perfect calibration diagonal */}
                            <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke="#94a3b8" strokeWidth="1" strokeDasharray="4,3" />
                            {curvePts && (
                              <polyline points={curvePts} fill="none" stroke="#F28C28" strokeWidth="2.2" />
                            )}
                            {bins.filter((b) => b.count > 0).map((b) => (
                              <g key={b.bin_label}>
                                <circle cx={sx(b.mean_predicted_prob)} cy={sy(b.observed_goal_rate)} r="4" fill="#171717" stroke="#F28C28" strokeWidth="1.5" />
                                <title>{`${b.bin_label}: pred ${(b.mean_predicted_prob * 100).toFixed(1)}% vs obs ${(b.observed_goal_rate * 100).toFixed(1)}% (n=${b.count})`}</title>
                              </g>
                            ))}
                            <text x={svgW / 2} y={svgH - 6} fontSize="9" fill="#525252" textAnchor="middle">Mean Predicted Probability</text>
                            <text x="10" y={svgH / 2} fontSize="9" fill="#525252" textAnchor="middle" transform={`rotate(-90 10 ${svgH / 2})`}>Observed Goal Rate</text>
                          </svg>
                        </div>

                        {/* Standardized Feature Weights */}
                        <div className="lg:col-span-7 space-y-2">
                          <span className="text-[11px] font-extrabold text-[#171717] block">
                            Standardized Logistic Feature Weights
                          </span>
                          <div className="space-y-2">
                            {validationReport.feature_weights.map((fw) => {
                              const pct = Math.max(8, (Math.abs(fw.weight) / maxW) * 100);
                              const positive = fw.weight >= 0;
                              return (
                                <div key={fw.feature} className="space-y-0.5">
                                  <div className="flex items-center justify-between text-[11px]">
                                    <span className="font-mono text-[#171717]">{fw.feature}</span>
                                    <span className={`font-mono font-bold ${positive ? 'text-emerald-700' : 'text-red-600'}`}>
                                      {positive ? '+' : ''}{fw.weight.toFixed(3)}
                                    </span>
                                  </div>
                                  <div className="w-full h-2 rounded-full bg-[#FAF7F2] border border-[#E5E0D8] overflow-hidden">
                                    <div
                                      className={`h-full rounded-full ${positive ? 'bg-emerald-500' : 'bg-[#F28C28]'}`}
                                      style={{ width: `${pct}%` }}
                                    />
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      </div>

                      <p className="text-[11px] text-[#525252] bg-[#FAF7F2] border border-[#E5E0D8] rounded-xl px-3 py-2">
                        <strong className="text-[#171717]">Provenance ({validationReport.training_source}):</strong>{' '}
                        {validationReport.provenance_note}
                      </p>
                    </div>
                  );
                })()}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
