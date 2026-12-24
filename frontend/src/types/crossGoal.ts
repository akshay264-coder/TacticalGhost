export type CrossGoalSourceFilter = 'all' | 'metrica' | 'video';
export type CrossGoalTeamFilter = 'all' | 'Home' | 'Away';

export interface CrossGoalKPIs {
  total_goals_analyzed: number;
  total_mistakes_logged: number;
  top_mistake_type: string | null;
  avg_chance_spike_pct: number;
  avg_ghost_reduction_pct: number;
}

export interface MistakeBreakdownRow {
  mistake_type: string;
  occurrences: number;
  share_pct: number;
  avg_severity_score: number;
  avg_chance_delta_pct: number;
  avg_ghost_reduction_pct: number;
  impact_rank: number;
}

export interface EscapeBreakdownRow {
  mechanism_type: string;
  occurrences: number;
  share_pct: number;
}

export interface ApproachBreakdownRow {
  approach_pattern: string;
  occurrences: number;
  avg_shot_chance_pct: number;
}

export interface GoalLedgerRow {
  analysis_key: string;
  sequence_id: string;
  title: string;
  source_type: 'metrica' | 'video';
  defending_team: 'Home' | 'Away';
  attacking_team: 'Home' | 'Away';
  goal_time_s: number | null;
  goal_timestamp_label: string | null;
  total_mistakes: number;
  start_chance_pct: number | null;
  peak_chance_pct: number | null;
  shot_chance_pct: number | null;
  max_ghost_reduction_pct: number;
  approach_pattern: string | null;
  headline: string | null;
  updated_at: string;
}

export interface CrossGoalSummary {
  filters: {
    source_type: CrossGoalSourceFilter | string;
    defending_team: CrossGoalTeamFilter | string;
  };
  kpis: CrossGoalKPIs;
  mistake_breakdown: MistakeBreakdownRow[];
  escape_breakdown: EscapeBreakdownRow[];
  approach_breakdown: ApproachBreakdownRow[];
  goals_ledger: GoalLedgerRow[];
}

export interface CrossGoalSyncResponse {
  synced_count: number;
  summary: CrossGoalSummary;
}

export interface CalibrationBin {
  bin_label: string;
  mean_predicted_prob: number;
  observed_goal_rate: number;
  count: number;
}

export interface FeatureWeightItem {
  feature: string;
  weight: number;
  direction: 'increases_xg' | 'decreases_xg' | string;
}

export interface RealShotsValidation {
  sample_count: number;
  goal_count: number;
  brier_score: number | null;
  log_loss: number | null;
  accuracy: number | null;
  roc_auc: number | null;
}

export interface XgModelValidationReport {
  model_type: string;
  is_calibrated_probability: boolean;
  calibration_method: string;
  training_source: string;
  metrica_shots_included: number;
  real_shot_count?: number;
  prior_sample_count?: number;
  geometry_priors_count: number;
  sample_count: number;
  train_count: number;
  test_count: number;
  base_goal_rate: number;
  roc_auc: number;
  brier_score: number;
  log_loss: number;
  real_shots_validation?: RealShotsValidation;
  calibration_bins: CalibrationBin[];
  feature_weights: FeatureWeightItem[];
  provenance_note: string;
}
