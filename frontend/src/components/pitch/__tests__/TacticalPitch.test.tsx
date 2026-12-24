import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TacticalPitch } from '../TacticalPitch';
import { GoalMistakeItem, TrackingFrame, VisualizationLayersConfig } from '../../../types/tactical';

const minimalConfig: VisualizationLayersConfig = {
  showPitchControl: false,
  pitchControlOpacity: 0.5,
  pitchControlMode: 'dual',
  showPlayerTrails: false,
  trailLength: 5,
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

const sampleFrame: TrackingFrame = {
  frame: 50,
  time_s: 5.0,
  ball: { x: 18.0, y: 34.0, vx: -1.0, vy: 0.0 },
  home_players: [
    { player_id: 'Home_1', jersey_number: '1', team: 'Home', x: 5.0, y: 34.0, vx: 0, vy: 0, speed: 0, short_role: 'GK' },
    { player_id: 'Home_2', jersey_number: '2', team: 'Home', x: 16.0, y: 18.0, vx: 0, vy: 0, speed: 1.5, short_role: 'RB' },
    { player_id: 'Home_3', jersey_number: '3', team: 'Home', x: 15.0, y: 39.0, vx: 0, vy: 0, speed: 1.2, short_role: 'LCB' },
  ],
  away_players: [
    { player_id: 'Away_9', jersey_number: '9', team: 'Away', x: 18.5, y: 33.5, vx: -1, vy: 0, speed: 2.0, short_role: 'ST' },
  ],
  officials: [
    { player_id: 'Official_42', jersey_number: 'REF', team: 'Official', x: 32.0, y: 40.0, vx: 0, vy: 0, speed: 0.5 },
  ],
};

const activeMistake: GoalMistakeItem = {
  mistake_type: 'BROKEN_OFFSIDE_LINE',
  title: 'Broken Outfield Defensive Line',
  severity: 'HIGH',
  severity_score: 0.85,
  frame_range: { start: 40, end: 60 },
  key_frame: 50,
  time_s: 5.0,
  involved_defenders: ['Home_3'],
  involved_attackers: ['Away_9'],
  measured_evidence: {},
  tactical_explanation: 'LCB dropped behind line.',
  coaching_correction: 'Hold line.',
  evidence_note: 'Measured from tracking.',
  ghost_fix: {
    culprit_player_id: 'Home_3',
    frame: 50,
    actual_position: { x: 15.0, y: 39.0 },
    ghost_position: { x: 17.5, y: 36.0 },
    target_zone: { x: 18.5, y: 33.5 },
    attacking_control_before: 0.72,
    attacking_control_after: 0.54,
    danger_reduction_pct: 18.0,
    recommendation: 'Step up 2.5m to hold the offside line.',
  },
};

describe('TacticalPitch', () => {
  it('renders short_role codes, muted REF official marker, and Ghost Fix overlay', () => {
    const { container } = render(
      <TacticalPitch
        frame={sampleFrame}
        historyFrames={[sampleFrame]}
        selectedPlayerId="Home_3"
        onSelectPlayer={vi.fn()}
        config={minimalConfig}
        activeMistake={activeMistake}
        defendingGoalX={0}
      />
    );

    expect(screen.getByText('RB')).toBeInTheDocument();
    // Appears on both the real player circle and the Ghost Fix circle
    expect(screen.getAllByText('LCB').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('REF')).toBeInTheDocument();
    // Ghost Fix renders dashed orange marker/path (-18% label or ghost circle)
    const dashedEls = container.querySelectorAll('[stroke-dasharray]');
    expect(dashedEls.length).toBeGreaterThan(0);
  });
});
