export interface PlayerRoleLabel {
  role: string;
  short_code: string;
  full_label: string;
  possessive_label: string;
}

export interface PlayerPos {
  player_id: string;
  jersey_number: string;
  team: 'Home' | 'Away' | 'Official';
  x: number;
  y: number;
  vx: number;
  vy: number;
  speed: number;
  acceleration?: number;
  cumulative_distance_m?: number;
  display_label?: string;
  short_role?: string;
  is_goalkeeper?: boolean;
}

export interface BallPos {
  x: number | null;
  y: number | null;
  vx: number;
  vy: number;
}

export interface TrackingFrame {
  frame: number;
  time_s: number;
  ball: BallPos;
  home_players: PlayerPos[];
  away_players: PlayerPos[];
  officials?: PlayerPos[];
  pixel_boxes?: Record<string, number[]>;
  pixel_boxes_norm?: Record<string, number[]>;
}

export interface MatchEvent {
  team: string;
  type: string;
  subtype: string | null;
  start_frame: number;
  end_frame: number;
  from_player: string | null;
  to_player: string | null;
  start_x_m: number | null;
  start_y_m: number | null;
}

export interface SequenceMeta {
  sequence_id: string;
  title: string;
  match_id: string;
  period: number;
  start_frame: number;
  end_frame: number;
  start_time_s: number;
  end_time_s: number;
  duration_s: number;
  attacking_team: 'Home' | 'Away';
  defending_team: 'Home' | 'Away';
  key_events: string[];
  tactical_theme: string;
  decision_frames: number[];
}

export interface OffBallRun {
  run_id: string;
  player_id: string;
  jersey_number: string;
  team: string;
  start_frame: number;
  end_frame: number;
  duration_s: number;
  start_position: { x: number; y: number };
  end_position: { x: number; y: number };
  distance_m: number;
  avg_speed_mps: number;
  run_type: string;
  dragged_defender_id: string | null;
  marker_tracking_index: number;
  space_created_m2: number;
  decoy_score: number;
  explanation: string;
}

export interface SpaceCreationData {
  sequence_id: string;
  attacking_team: string;
  total_runs_detected: number;
  runs: OffBallRun[];
}

export interface VulnerableZone {
  zone_name: string;
  center_point: { x: number; y: number };
  danger_score: number;
  attacking_control_prob: number;
  carrier_freedom: number;
  defensive_cover_distance_m: number;
  explanation: string;
}

export interface DefensiveFrameAnalysis {
  defending_team: string;
  convex_hull_area_m2: number;
  stretch_index_m: number;
  horizontal_spread_m: number;
  vertical_spread_m: number;
  defensive_line_height_m: number;
  midfield_defense_gap_m: number;
  is_broken_line: boolean;
  broken_defender_id: string | null;
  vulnerabilities: VulnerableZone[];
}

export interface PresserDetail {
  defender_id: string;
  jersey_number: string;
  distance_m: number;
  closing_speed_mps: number;
  time_to_contact_s: number;
  pressure_score: number;
}

export interface CoverShadowInfo {
  defender_id: string;
  jersey_number: string;
  distance_to_ball_m: number;
  center_angle_deg: number;
  angular_width_deg: number;
  blocked_teammates: string[];
  is_active_block: boolean;
}

export interface PressingFrameAnalysis {
  frame: number;
  ball_carrier?: {
    player_id: string;
    jersey_number: string;
    position: { x: number; y: number };
  };
  pressure: {
    total_pressure_score: number;
    primary_presser_id: string | null;
    primary_closing_speed_mps: number;
    time_to_contact_s: number;
    is_coordinated_trap: boolean;
    pressers_count: number;
    pressers_detail: PresserDetail[];
  };
  cover_shadows: CoverShadowInfo[];
}

export interface PassingOption {
  receiver_id: string;
  jersey_number: string;
  receiver_pos: { x: number; y: number };
  distance_m: number;
  angle_deg: number;
  forward_progression_m: number;
  receiver_pitch_control: number;
  interception_risk: number;
  is_in_cover_shadow: boolean;
  viability_score: number;
  tactical_category: string;
  explanation: string;
}

export interface PassingSynergyNetwork {
  team: string;
  nodes_count: number;
  viable_lanes_count: number;
  network_density: number;
  viable_edges: Array<{
    from: string;
    to: string;
    weight: number;
    category: string;
  }>;
}

export interface ActionAlternative {
  action_type: 'PASS' | 'CARRY' | 'SHOT';
  target_player_id: string | null;
  target_jersey: string | null;
  destination: { x: number; y: number };
  is_actual_decision: boolean;
  execution_success_prob: number;
  xt_gain: number;
  pitch_control_gain: number;
  tactical_expected_value: number;
  risk_level: string;
  recommendation_tier: string;
  explanation: string;
}

export interface DecisionEvaluation {
  decision_frame: number;
  associated_event: MatchEvent | null;
  evaluation: {
    frame: number;
    time_s: number;
    ball_carrier: {
      player_id: string;
      jersey_number: string;
      team: string;
      position: { x: number; y: number };
      current_xt: number;
    };
    total_options_evaluated: number;
    alternatives: ActionAlternative[];
  };
}

export interface PitchControlSurface {
  x_coords: number[];
  y_coords: number[];
  pitch_control_home: number[][];
  pitch_control_away: number[][];
  home_controlled_area_m2: number;
  away_controlled_area_m2: number;
  home_pitch_control_pct: number;
  away_pitch_control_pct: number;
}

export type PitchControlMode = 'dual' | 'home' | 'away' | 'contested';
export type PassingLaneFilter = 'all' | 'viable_only' | 'blocked_only';
export type TrailTarget = 'selected' | 'all';

export interface VisualizationLayersConfig {
  // Pitch control
  showPitchControl: boolean;
  pitchControlOpacity: number; // 0.1 to 1.0
  pitchControlMode: PitchControlMode;

  // Player kinematics & movement trails
  showPlayerTrails: boolean;
  trailLength: number; // 5, 10, 15, 20
  trailTarget: TrailTarget;
  showVelocityArrows: boolean;
  showAccelerationBadges: boolean;

  // Passing lanes
  showPassingLanes: boolean;
  passingLaneFilter: PassingLaneFilter;

  // Defensive block & structure
  showDefensiveBlock: boolean;
  defendingTeam: 'Home' | 'Away';
  showDefensiveLineHeight: boolean;
  showInterLineGaps: boolean;

  // Pressing & Cover Shadows
  showCoverShadows: boolean;
  showPressingVectors: boolean;
  showTimeThresholds: boolean;

  // Off-ball runs
  showRuns: boolean;
  showVacatedSpace: boolean;

  // Counterfactual alternatives
  showDecisions: boolean;

  // Tactical pitch zones
  showTacticalZones: boolean;
}

export interface Point2D {
  x: number;
  y: number;
}

export interface GhostFix {
  culprit_player_id: string;
  frame: number;
  actual_position: Point2D;
  ghost_position: Point2D;
  target_zone: Point2D;
  attacking_control_before: number;
  attacking_control_after: number;
  danger_reduction_pct: number;
  recommendation: string;
  display_label?: string;
  short_code?: string;
}

export interface GoalMistakeItem {
  mistake_type: string;
  title: string;
  severity: 'HIGH' | 'MEDIUM' | 'LOW';
  severity_score: number;
  frame_range: { start: number; end: number };
  key_frame: number;
  time_s: number;
  timestamp_label?: string;
  involved_defenders: string[];
  involved_attackers: string[];
  measured_evidence: Record<string, any>;
  tactical_explanation: string;
  coaching_correction: string;
  evidence_note: string;
  chance_delta_pct?: number;
  ghost_fix?: GhostFix;
}

export interface ChanceTimelinePoint {
  frame: number;
  time_s: number;
  timestamp_label: string;
  goal_chance_pct: number;
  home_stop_prob_pct: number;
  ball_zone: string;
  model_type: string;
  is_calibrated_probability: boolean;
}

export interface MomentOption {
  action_type: 'PASS' | 'CARRY' | 'SHOT' | string;
  target_player_id: string | null;
  target_jersey: string | null;
  label: string;
  is_actual_decision: boolean;
  success_prob_pct: number;
  goal_chance_pct: number;
  xt_gain: number;
  risk_level: string;
  display_label?: string;
  short_code?: string;
}

export interface MomentChances {
  model_type: string;
  is_calibrated_probability: boolean;
  frame: number;
  time_s: number;
  timestamp_label: string;
  chance_before_mistake_pct: number;
  chance_after_mistake_pct: number;
  chance_at_goal_pct: number;
  home_stop_chance_pct: number;
  options: MomentOption[];
}

export interface DefenderBypassed {
  player_id: string;
  jersey: string;
  timestamp_label: string;
  min_gap_m: number;
  final_gap_m: number;
  how_bypassed: string;
  display_label?: string;
  short_code?: string;
}

export interface ApproachPathPoint {
  frame: number;
  time_s: number;
  timestamp_label: string;
  x: number;
  y: number;
  speed: number;
  goal_chance_pct: number;
}

export interface ScorerApproach {
  scorer_id: string;
  scorer_jersey: string;
  start_zone: string;
  finish_zone: string;
  run_distance_m: number;
  peak_speed_mps: number;
  acceleration_burst_time: string;
  approach_pattern: string;
  defenders_bypassed: DefenderBypassed[];
  approach_path: ApproachPathPoint[];
}

export interface GoalFinish {
  shot_distance_m: number;
  open_goal_angle_deg: number;
  nearest_blocker_dist_m: number;
  goalkeeper_offset_m: number | null;
  blockers_in_cone: number;
  final_goal_chance_pct: number;
  model_type: string;
  is_calibrated_probability: boolean;
  approach_to_goal_story: string;
}

export interface SimpleStoryChapter {
  step: number;
  time_label: string;
  time_s: number;
  frame: number;
  title: string;
  body: string;
  highlight_mistake_type: string | null;
  highlight_player_id: string | null;
}

export interface SimpleTakeaway {
  label: string;
  text: string;
}

export interface PlainLanguagePrimaryMistake {
  who_plain: string;
  mistake_title_plain: string;
  what_went_wrong: string;
  why_opponent_scored: string;
  simple_fix: string;
  key_timestamp_s: number;
}

export interface PlainLanguageBreakdown {
  one_line_story: string;
  primary_mistake: PlainLanguagePrimaryMistake;
  other_factors_count: number;
}

export interface SimpleSummary {
  headline: string;
  threat_verdict: string;
  story_chapters: SimpleStoryChapter[];
  key_takeaways: SimpleTakeaway[];
  plain_language_breakdown?: PlainLanguageBreakdown;
}

export interface EscapeLocalMatchup {
  frame: number;
  time_s: number;
  timestamp_label: string;
  defenders_in_zone: number;
  attackers_in_zone: number;
  ratio_label: string;
  numerical_advantage: string;
  goal_frame_defenders: number;
  goal_frame_attackers: number;
  goal_frame_ratio_label: string;
}

export interface EscapeMechanism {
  mechanism_type: string;
  label: string;
  frame: number;
  time_s: number;
  timestamp_label: string;
  involved_defenders: string[];
  involved_attackers: string[];
  evidence: Record<string, any>;
  detail: string;
}

export interface EscapeTimelineStep {
  step_number: number;
  phase: string;
  frame: number;
  time_s: number;
  timestamp_label: string;
  headline: string;
  detail: string;
}

export interface EscapeBreakdown {
  local_matchup: EscapeLocalMatchup;
  escape_mechanisms: EscapeMechanism[];
  tactical_story: string;
  timeline_steps: EscapeTimelineStep[];
}

export interface DefensiveAccountabilityRow {
  defender_id: string;
  min_dist_to_scorer_m: number;
  max_dist_to_scorer_m: number;
  dist_to_scorer_at_pass_m: number | null;
  dist_to_scorer_at_shot_m: number;
  peak_speed_mps: number;
  linked_mistakes: string[];
}

export interface GoalMistakeAnalysis {
  defending_team: 'Home' | 'Away';
  attacking_team: 'Home' | 'Away';
  defending_goal_x: number;
  goal_x_inferred: boolean;
  goal_frame: number | null;
  goal_time_s: number | null;
  goal_timestamp_label?: string;
  shot_event: MatchEvent | null;
  assist_event: MatchEvent | null;
  scorer_id: string | null;
  assister_id: string | null;
  goalkeeper_id: string | null;
  frame_range: { start: number; end: number } | null;
  total_frames: number;
  frames_analyzed: number;
  analysis_suppressed?: boolean;
  suppression_reason?: string | null;
  data_quality: {
    ball_coverage_pct: number;
    min_defenders: number;
    max_defenders: number;
    status: string;
  };
  mistakes: GoalMistakeItem[];
  primary_mistake: GoalMistakeItem | null;
  max_counterfactual_reduction_pct: number;
  escape_breakdown?: EscapeBreakdown | null;
  chance_timeline?: ChanceTimelinePoint[];
  moment_chances?: MomentChances | null;
  scorer_approach?: ScorerApproach | null;
  goal_finish?: GoalFinish | null;
  simple_summary?: SimpleSummary | null;
  player_role_labels?: Record<string, PlayerRoleLabel>;
  model_meta?: {
    model_type: string;
    is_calibrated_probability: boolean;
    training_source: string;
    roc_auc?: number;
    brier_score?: number;
    log_loss?: number;
    sample_count?: number;
  };
  defensive_accountability: DefensiveAccountabilityRow[];
  timeline: Array<Record<string, any>>;
  summary: string;
  limitations: string[];
}

export interface GoalMistakesResponse {
  sequence_id: string;
  match_id: string | null;
  title: string | null;
  sequence_defending_team?: 'Home' | 'Away';
  sequence_attacking_team?: 'Home' | 'Away';
  analysis: GoalMistakeAnalysis;
}
