import {
  CrossGoalSourceFilter,
  CrossGoalSummary,
  CrossGoalSyncResponse,
  CrossGoalTeamFilter,
  XgModelValidationReport,
} from '../types/crossGoal';

import { apiUrl } from './apiBase';

const BASE_URL = apiUrl('/api/analytics/cross-goal');

export async function fetchCrossGoalSummary(
  sourceType: CrossGoalSourceFilter = 'all',
  defendingTeam: CrossGoalTeamFilter = 'all'
): Promise<CrossGoalSummary> {
  const params = new URLSearchParams({
    source_type: sourceType,
    defending_team: defendingTeam,
  });
  const res = await fetch(`${BASE_URL}/summary?${params.toString()}`, { cache: 'no-store' });
  if (!res.ok) throw new Error('Failed to load cross-goal analytics summary');
  return res.json();
}

export async function syncCrossGoalClips(): Promise<CrossGoalSyncResponse> {
  const res = await fetch(`${BASE_URL}/sync`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to sync analyzed goals');
  return res.json();
}

export function getCrossGoalCsvExportUrl(
  sourceType: CrossGoalSourceFilter = 'all',
  defendingTeam: CrossGoalTeamFilter = 'all'
): string {
  const params = new URLSearchParams({
    source_type: sourceType,
    defending_team: defendingTeam,
  });
  return `${BASE_URL}/export.csv?${params.toString()}`;
}

export async function fetchXgModelValidation(): Promise<XgModelValidationReport> {
  const res = await fetch(`${BASE_URL}/model-validation`, { cache: 'no-store' });
  if (!res.ok) throw new Error('Failed to load xG model validation report');
  return res.json();
}
