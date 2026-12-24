import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { CrossGoalAnalytics } from '../CrossGoalAnalytics';

vi.mock('../../../services/crossGoalApi', () => ({
  fetchCrossGoalSummary: vi.fn().mockResolvedValue({
    filters: { source_type: 'all', defending_team: 'all' },
    kpis: {
      total_goals_analyzed: 4,
      total_mistakes_logged: 11,
      top_mistake_type: 'BROKEN_OFFSIDE_LINE',
      avg_chance_spike_pct: 19.4,
      avg_ghost_reduction_pct: 14.2,
    },
    mistake_breakdown: [
      {
        mistake_type: 'BROKEN_OFFSIDE_LINE',
        occurrences: 5,
        share_pct: 45.5,
        avg_severity_score: 0.78,
        avg_chance_delta_pct: 21.3,
        avg_ghost_reduction_pct: 16.0,
        impact_rank: 1,
      },
    ],
    escape_breakdown: [
      { mechanism_type: 'BALL_MAGNET_DOUBLE_COMMIT', occurrences: 3, share_pct: 60.0 },
    ],
    approach_breakdown: [
      { approach_pattern: 'DIAGONAL_BLINDSIDE_RUN', occurrences: 2, avg_shot_chance_pct: 44.0 },
    ],
    goals_ledger: [
      {
        analysis_key: 'seq_g2_goal_away::Home',
        sequence_id: 'seq_g2_goal_away',
        title: 'Metrica G2 Away Goal',
        source_type: 'metrica',
        defending_team: 'Home',
        attacking_team: 'Away',
        goal_time_s: 2121.9,
        goal_timestamp_label: '35:21.9',
        total_mistakes: 3,
        start_chance_pct: 12.0,
        peak_chance_pct: 42.0,
        shot_chance_pct: 48.0,
        max_ghost_reduction_pct: 18.5,
        approach_pattern: 'CENTRAL_SEAM_SPLIT',
        headline: 'Defenders separated inside the box.',
        updated_at: '2026-12-24T00:00:00Z',
      },
    ],
  }),
  fetchXgModelValidation: vi.fn().mockResolvedValue({
    model_type: 'calibrated_logistic_xg',
    is_calibrated_probability: true,
    calibration_method: 'sigmoid_cv3',
    training_source: 'metrica_shots_plus_geometry_priors',
    metrica_shots_included: 48,
    real_shot_count: 48,
    prior_sample_count: 1400,
    geometry_priors_count: 1400,
    sample_count: 1448,
    train_count: 1158,
    test_count: 290,
    base_goal_rate: 0.16,
    roc_auc: 0.812,
    brier_score: 0.109,
    log_loss: 0.365,
    real_shots_validation: {
      sample_count: 48,
      goal_count: 6,
      brier_score: 0.118,
      log_loss: 0.382,
      accuracy: 0.875,
      roc_auc: 0.742,
    },
    calibration_bins: [
      { bin_label: '0–20%', mean_predicted_prob: 0.08, observed_goal_rate: 0.07, count: 180 },
    ],
    feature_weights: [
      { feature: 'shot_distance_m', weight: -0.92, direction: 'decreases_xg' },
    ],
    provenance_note: 'Trained on Metrica shots plus geometry priors.',
  }),
  syncCrossGoalClips: vi.fn().mockResolvedValue({ synced_goals: 4 }),
  getCrossGoalCsvExportUrl: vi.fn().mockReturnValue('/api/analytics/cross-goal/export.csv'),
}));

describe('CrossGoalAnalytics', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders KPI cards, ranked mistakes, and expands xG model validation drawer', async () => {
    render(<CrossGoalAnalytics onOpenSequence={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('4')).toBeInTheDocument();
      expect(screen.getByText(/11 total mistakes logged/i)).toBeInTheDocument();
    });

    expect(screen.getAllByText(/Broken Offside Line/i).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: /Model Validation \(xG Calibration\)/i }));

    await waitFor(() => {
      expect(screen.getByText('0.812')).toBeInTheDocument();
      expect(screen.getByText('0.109')).toBeInTheDocument();
      expect(screen.getByText('0.118')).toBeInTheDocument();
      expect(screen.getByText(/48 real Metrica shots \+ 1400 geometric priors/i)).toBeInTheDocument();
    });
  });
});
