import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { GoalMistakesPanel, formatMatchTime } from '../GoalMistakesPanel';
import { GoalMistakeAnalysis } from '../../../types/tactical';

const mockAnalysis: GoalMistakeAnalysis = {
  defending_team: 'Home',
  attacking_team: 'Away',
  defending_goal_x: 0,
  goal_x_inferred: false,
  goal_frame: 120,
  goal_time_s: 12.0,
  goal_timestamp_label: '00:12.0',
  shot_event: null,
  assist_event: null,
  scorer_id: 'Away_9',
  assister_id: 'Away_10',
  goalkeeper_id: 'Home_1',
  frame_range: { start: 0, end: 120 },
  total_frames: 121,
  frames_analyzed: 25,
  data_quality: {
    ball_coverage_pct: 92,
    min_defenders: 5,
    max_defenders: 6,
    status: 'OK',
  },
  model_meta: {
    model_type: 'calibrated_logistic_xg',
    is_calibrated_probability: true,
    training_source: 'metrica_shots_plus_geometry_priors',
    roc_auc: 0.785,
    brier_score: 0.124,
    log_loss: 0.41,
    sample_count: 1450,
  },
  mistakes: [
    {
      mistake_type: 'BROKEN_OFFSIDE_LINE',
      title: 'Broken Outfield Defensive Line',
      severity: 'HIGH',
      severity_score: 0.86,
      frame_range: { start: 60, end: 90 },
      key_frame: 80,
      time_s: 8.0,
      timestamp_label: '00:08.0',
      chance_delta_pct: 22.4,
      involved_defenders: ['Home_4'],
      involved_attackers: ['Away_9'],
      measured_evidence: {},
      tactical_explanation: 'Home #4 dropped behind the backline.',
      coaching_correction: 'Hold a synchronized line.',
      evidence_note: 'Measured from tracking.',
    },
  ],
  primary_mistake: null,
  max_counterfactual_reduction_pct: 18.5,
  chance_timeline: [
    {
      frame: 40,
      time_s: 4.0,
      timestamp_label: '00:04.0',
      goal_chance_pct: 10.0,
      home_stop_prob_pct: 90.0,
      ball_zone: 'edge of the box',
      model_type: 'calibrated_logistic_xg',
      is_calibrated_probability: true,
    },
    {
      frame: 120,
      time_s: 12.0,
      timestamp_label: '00:12.0',
      goal_chance_pct: 48.0,
      home_stop_prob_pct: 52.0,
      ball_zone: 'inside the penalty box',
      model_type: 'calibrated_logistic_xg',
      is_calibrated_probability: true,
    },
  ],
  moment_chances: {
    frame: 80,
    time_s: 8.0,
    timestamp_label: '00:08.0',
    chance_before_mistake_pct: 10.0,
    chance_after_mistake_pct: 32.4,
    chance_at_goal_pct: 48.0,
    home_stop_chance_pct: 52.0,
    options: [],
    model_type: 'calibrated_logistic_xg',
    is_calibrated_probability: true,
  },
  simple_summary: {
    headline: 'Two defenders chased the ball and left the scorer free.',
    threat_verdict: 'Low Chance (10%) → Big Chance (48%)',
    story_chapters: [
      { step: 1, time_label: '00:04', time_s: 4.0, frame: 40, title: 'Before the Mistake', body: 'Home had 4 defenders back.', highlight_mistake_type: null, highlight_player_id: null },
      { step: 2, time_label: '00:08', time_s: 8.0, frame: 80, title: 'The Key Mistake', body: 'Center-back stepped too deep.', highlight_mistake_type: 'BROKEN_OFFSIDE_LINE', highlight_player_id: 'Home_4' },
      { step: 3, time_label: '00:10', time_s: 10.0, frame: 100, title: 'How the Scorer Got Free', body: 'Striker ran into the gap.', highlight_mistake_type: null, highlight_player_id: null },
      { step: 4, time_label: '00:12', time_s: 12.0, frame: 120, title: 'How Home Could Have Stopped It', body: 'Hold the defensive line.', highlight_mistake_type: null, highlight_player_id: 'Home_4' },
    ],
    key_takeaways: [
      { label: 'Line Discipline', text: 'Hold defensive line' },
      { label: 'Back-Post Cover', text: 'Track back-post runner' },
    ],
    plain_language_breakdown: {
      one_line_story: 'Your Left Centre-Back dropped too deep, keeping the striker onside to score.',
      primary_mistake: {
        who_plain: 'Your Left Centre-Back',
        mistake_title_plain: 'One defender stayed too deep',
        what_went_wrong: 'Your Left Centre-Back sat behind the defensive line.',
        why_opponent_scored: 'That extra room kept the striker onside for an easy shot.',
        simple_fix: 'Push up about 3 steps to stay level with the back line.',
        key_timestamp_s: 8.0,
      },
      other_factors_count: 0,
    },
  },
  defensive_accountability: [],
  timeline: [],
  summary: 'Summary text',
  limitations: [],
};

describe('GoalMistakesPanel', () => {
  it('formats match timestamps cleanly without 60.0 rollover', () => {
    expect(formatMatchTime(8.4)).toBe('00:08.4');
    expect(formatMatchTime(59.99)).toBe('01:00.0');
    expect(formatMatchTime(null)).toBe('--:--.-');
  });

  it('renders Simple Breakdown by default with 4 chapter cards', () => {
    render(
      <GoalMistakesPanel
        analysis={mockAnalysis}
        loading={false}
        error={null}
        defendingTeam="Home"
        onChangeDefendingTeam={vi.fn()}
        activeMistake={null}
        onSelectMistake={vi.fn()}
        onClearMistake={vi.fn()}
      />
    );

    expect(screen.getByText('Your Left Centre-Back dropped too deep, keeping the striker onside to score.')).toBeInTheDocument();
    expect(screen.getByText(/1\. What Went Wrong/i)).toBeInTheDocument();
    expect(screen.getByText(/2\. Why the Opponent Scored/i)).toBeInTheDocument();
    expect(screen.getByText(/3\. The Simple Fix/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Show Fix on Pitch/i })).toBeInTheDocument();
    expect(screen.getByText(/Before the Mistake/i)).toBeInTheDocument();
    expect(screen.getByText(/The Key Mistake/i)).toBeInTheDocument();
    expect(screen.getByText(/How the Scorer Got Free/i)).toBeInTheDocument();
    expect(screen.getByText(/How Home Could Have Stopped It/i)).toBeInTheDocument();
  });

  it('hides Home/Away toggle when lockDefendingTeam is true', () => {
    render(
      <GoalMistakesPanel
        analysis={mockAnalysis}
        loading={false}
        error={null}
        defendingTeam="Home"
        lockDefendingTeam={true}
        homeJerseyHex="#3b82f6"
        onChangeDefendingTeam={vi.fn()}
        activeMistake={null}
        onSelectMistake={vi.fn()}
        onClearMistake={vi.fn()}
      />
    );

    expect(screen.getByText(/Defending: Home Team/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Away$/i })).not.toBeInTheDocument();
  });

  it('displays CALIBRATED ML • xG badge when switching to Pro Analytics', () => {
    render(
      <GoalMistakesPanel
        analysis={mockAnalysis}
        loading={false}
        error={null}
        defendingTeam="Home"
        onChangeDefendingTeam={vi.fn()}
        activeMistake={null}
        onSelectMistake={vi.fn()}
        onClearMistake={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Pro Analytics/i }));
    expect(screen.getByText('CALIBRATED ML • xG')).toBeInTheDocument();
  });
});
