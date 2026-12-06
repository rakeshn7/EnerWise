import type {
  AnalyticsSeries,
  AnalyticsSummary,
  AuthResponse,
  Building,
  BuildingEvent,
  BuildingEventPayload,
  BuildingPayload,
  BuildingSettings,
  ControlApprovalRequest,
  ControllerMode,
  ExternalAdapterStatus,
  ForecastBatch,
  MonitoringCurrent,
  OccupancyOverview,
  OptimizationHistory,
  OptimizationRun,
  PerformanceReport,
  PreconditioningMode,
  PreconditioningPlan,
  RLStatus,
  SafetyStatusSummary,
  SafetyValidationLog,
  SensorReading,
  SimulationSession,
  SystemAlert,
  User,
  VerificationJobStatus,
  VerificationRun,
} from '../types/api';

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.DEV ? '/api' : 'http://127.0.0.1:8000/api');

const TOKEN_STORAGE_KEY = 'enerwise_access_token';
const REFRESH_TOKEN_STORAGE_KEY = 'enerwise_refresh_token';

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function getStoredRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
}

export function setStoredRefreshToken(token: string | null): void {
  if (token) {
    localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
  }
}

export const SESSION_EXPIRED_EVENT = 'enerwise:session-expired';

let refreshInFlight: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  const refreshToken = getStoredRefreshToken();
  if (!refreshToken) {
    return false;
  }
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!res.ok) {
          return false;
        }
        const data = (await res.json()) as AuthResponse;
        if (!data?.access_token) {
          return false;
        }
        setStoredToken(data.access_token);
        if (data.refresh_token) {
          setStoredRefreshToken(data.refresh_token);
        }
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

function handleExpiredSession(): void {
  const hadSession = Boolean(getStoredToken() || getStoredRefreshToken());
  setStoredToken(null);
  setStoredRefreshToken(null);
  if (hadSession && typeof window !== 'undefined') {
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

interface RequestOptions extends RequestInit {
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 30000;

function formatTransportError(err: unknown): ApiError {
  if (err instanceof DOMException && err.name === 'AbortError') {
    return new ApiError(
      0,
      'Request timed out waiting for the EnerWise backend. The server may still be waking up; please try again.'
    );
  }
  if (err instanceof TypeError) {
    return new ApiError(
      0,
      'Unable to reach the EnerWise backend (network connection error or server waking up). Please retry in a few seconds.'
    );
  }
  return new ApiError(
    0,
    err instanceof Error ? err.message : 'Network error communicating with EnerWise API.'
  );
}

async function request<T>(
  path: string,
  options: RequestOptions = {},
  canRetryAuth = true
): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, ...fetchOptions } = options;
  const token = getStoredToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(fetchOptions.headers as Record<string, string> | undefined),
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const controller = new AbortController();
  const externalSignal = fetchOptions.signal;
  const abortFromExternal = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', abortFromExternal, { once: true });
    }
  }
  const timerId = globalThis.setTimeout(() => controller.abort(), timeoutMs);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });
  } catch (err) {
    throw formatTransportError(err);
  } finally {
    globalThis.clearTimeout(timerId);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', abortFromExternal);
    }
  }

  const isAuthBypassPath =
    path.startsWith('/auth/login') ||
    path.startsWith('/auth/register') ||
    path.startsWith('/auth/refresh') ||
    path.startsWith('/auth/logout');

  if (response.status === 401 && !isAuthBypassPath) {
    if (canRetryAuth && (await tryRefreshSession())) {
      return request<T>(path, options, false);
    }
    handleExpiredSession();
  }

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}`;
    try {
      const errBody = await response.json();
      if (typeof errBody?.detail === 'string') {
        detail = errBody.detail;
      } else if (Array.isArray(errBody?.detail)) {
        detail = errBody.detail.map((d: { msg?: string }) => d.msg || '').join('; ');
      }
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

export const api = {
  // Auth
  login: (email: string, password: string) =>
    request<AuthResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  register: (email: string, full_name: string, password: string) =>
    request<AuthResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, full_name, password }),
    }),
  me: () => request<User>('/auth/me'),
  refreshToken: (refreshToken: string) =>
    request<AuthResponse>('/auth/refresh', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),
  logout: (refreshToken?: string | null) =>
    request<void>('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refreshToken ?? null }),
    }),

  // Buildings
  listBuildings: () => request<Building[]>('/buildings'),
  createBuilding: (payload: BuildingPayload) =>
    request<Building>('/buildings', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateBuilding: (id: number, payload: Partial<BuildingPayload>) =>
    request<Building>(`/buildings/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteBuilding: (id: number) =>
    request<void>(`/buildings/${id}`, { method: 'DELETE' }),

  // Monitoring & Occupancy
  getMonitoringCurrent: (buildingId: number) =>
    request<MonitoringCurrent>(`/monitoring/current/${buildingId}`),
  getMonitoringHistory: (buildingId: number, hours = 48) =>
    request<SensorReading[]>(`/monitoring/history/${buildingId}?hours=${hours}`),
  getOccupancyEvents: (buildingId: number, hours = 24) =>
    request<OccupancyOverview>(`/monitoring/occupancy/${buildingId}?hours=${hours}`),

  // Simulation
  startSimulation: (
    buildingId: number,
    speedMultiplier = 1.0,
    stepsToAdvance = 1
  ) =>
    request<{
      session: SimulationSession;
      generated_steps: number;
      latest_reading: SensorReading | null;
    }>('/simulation/start', {
      method: 'POST',
      body: JSON.stringify({
        building_id: buildingId,
        speed_multiplier: speedMultiplier,
        steps_to_advance: stepsToAdvance,
      }),
    }),
  stopSimulation: (buildingId: number) =>
    request<SimulationSession>('/simulation/stop', {
      method: 'POST',
      body: JSON.stringify({ building_id: buildingId }),
    }),
  getSimulationStatus: (buildingId: number) =>
    request<SimulationSession>(`/simulation/status/${buildingId}`),

  // Forecasting
  generateForecast: (buildingId: number, horizonHours: 6 | 12 | 24) =>
    request<ForecastBatch>('/forecast/generate', {
      method: 'POST',
      body: JSON.stringify({
        building_id: buildingId,
        horizon_hours: horizonHours,
      }),
    }),
  getLatestForecast: (buildingId: number, horizonHours?: number) =>
    request<ForecastBatch>(
      `/forecast/${buildingId}${horizonHours ? `?horizon_hours=${horizonHours}` : ''}`
    ),

  // Optimization
  runOptimization: (
    buildingId: number,
    controllerMode: ControllerMode,
    horizonHours?: number,
    applyToBuilding = true
  ) =>
    request<OptimizationRun>('/optimization/run', {
      method: 'POST',
      body: JSON.stringify({
        building_id: buildingId,
        controller_mode: controllerMode,
        horizon_hours: horizonHours,
        apply_to_building: applyToBuilding,
      }),
    }),
  getOptimizationHistory: (buildingId: number, limit = 20) =>
    request<OptimizationHistory>(`/optimization/history/${buildingId}?limit=${limit}`),

  // Analytics
  getAnalyticsSummary: (buildingId: number, periodHours = 24) =>
    request<AnalyticsSummary>(
      `/analytics/summary/${buildingId}?period_hours=${periodHours}`
    ),
  getEnergyAnalytics: (
    buildingId: number,
    params?: { start_date?: string; end_date?: string; controller?: string; limit?: number }
  ) => {
    const q = new URLSearchParams();
    if (params?.start_date) q.set('start_date', params.start_date);
    if (params?.end_date) q.set('end_date', params.end_date);
    if (params?.controller) q.set('controller', params.controller);
    if (params?.limit) q.set('limit', String(params.limit));
    const qs = q.toString();
    return request<AnalyticsSeries>(
      `/analytics/energy/${buildingId}${qs ? `?${qs}` : ''}`
    );
  },

  // Settings
  getSettings: (buildingId: number) =>
    request<BuildingSettings>(`/settings/${buildingId}`),
  updateSettings: (
    buildingId: number,
    payload: Partial<Omit<BuildingSettings, 'id' | 'building_id' | 'updated_at'>>
  ) =>
    request<BuildingSettings>(`/settings/${buildingId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  // Safety Alerts
  getAlerts: (buildingId: number, includeResolved = true) =>
    request<SystemAlert[]>(
      `/alerts/${buildingId}?include_resolved=${includeResolved}`
    ),
  resolveAlert: (alertId: number) =>
    request<SystemAlert>(`/alerts/${alertId}/resolve`, { method: 'POST' }),

  // Reinforcement Learning (SAC)
  getRLStatus: (buildingId: number) =>
    request<RLStatus>(`/rl/status?building_id=${buildingId}`),
  trainRL: (buildingId: number, totalTimesteps = 3000, seed = 42) =>
    request<RLStatus>('/rl/train', {
      method: 'POST',
      timeoutMs: 180000,
      body: JSON.stringify({
        building_id: buildingId,
        total_timesteps: totalTimesteps,
        seed,
      }),
    }),
  evaluateRL: (buildingId: number, episodes = 2, seed = 123) =>
    request<{
      building_id: number;
      episodes: number;
      mean_reward: number;
      std_reward: number;
      eval_mean_energy_kwh: number;
      eval_comfort_violations: number;
    }>('/rl/evaluate', {
      method: 'POST',
      body: JSON.stringify({ building_id: buildingId, episodes, seed }),
    }),

  // Events (Airport Flight Schedules & Hotel PMS)
  listEvents: (buildingId: number) =>
    request<BuildingEvent[]>(`/events/${buildingId}`),
  createEvent: (buildingId: number, payload: BuildingEventPayload) =>
    request<BuildingEvent>(`/events/${buildingId}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateEvent: (eventId: number, payload: Partial<BuildingEventPayload>) =>
    request<BuildingEvent>(`/events/${eventId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteEvent: (eventId: number) =>
    request<void>(`/events/${eventId}`, { method: 'DELETE' }),

  // Pre-Conditioning
  analyzePreconditioning: (
    buildingId: number,
    lookaheadHours = 12,
    mode?: PreconditioningMode
  ) =>
    request<PreconditioningPlan[]>('/preconditioning/analyze', {
      method: 'POST',
      body: JSON.stringify({
        building_id: buildingId,
        lookahead_hours: lookaheadHours,
        mode,
      }),
    }),
  recommendPreconditioning: (
    buildingId: number,
    lookaheadHours = 12,
    mode?: PreconditioningMode
  ) =>
    request<PreconditioningPlan[]>('/preconditioning/recommend', {
      method: 'POST',
      body: JSON.stringify({
        building_id: buildingId,
        lookahead_hours: lookaheadHours,
        mode,
      }),
    }),
  getPreconditioningHistory: (buildingId: number) =>
    request<PreconditioningPlan[]>(`/preconditioning/history/${buildingId}`),

  // Deterministic Safety Shield
  validateSafetyAction: (payload: {
    building_id: number;
    source_controller: string;
    proposed_setpoint_c: number;
    proposed_ventilation_pct: number;
  }) =>
    request<SafetyValidationLog>('/safety/validate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSafetyHistory: (buildingId: number, limit = 40) =>
    request<SafetyValidationLog[]>(`/safety/history/${buildingId}?limit=${limit}`),
  getSafetyStatus: (buildingId: number) =>
    request<SafetyStatusSummary>(`/safety/status/${buildingId}`),

  // Counterfactual Verification Twin
  runVerification: (
    buildingId: number,
    reportingController: 'MPC' | 'RL' | 'HYBRID' = 'HYBRID',
    durationHours = 24,
    seed = 42
  ) =>
    request<VerificationRun>('/verification/run', {
      method: 'POST',
      timeoutMs: 120000,
      body: JSON.stringify({
        building_id: buildingId,
        reporting_controller: reportingController,
        duration_hours: durationHours,
        seed,
      }),
    }),
  startVerificationJob: (
    buildingId: number,
    reportingController: 'MPC' | 'RL' | 'HYBRID' = 'HYBRID',
    durationHours = 24,
    seed = 42
  ) =>
    request<VerificationJobStatus>('/verification/jobs', {
      method: 'POST',
      timeoutMs: 15000,
      body: JSON.stringify({
        building_id: buildingId,
        reporting_controller: reportingController,
        duration_hours: durationHours,
        seed,
      }),
    }),
  getVerificationJob: (jobId: string) =>
    request<VerificationJobStatus>(`/verification/jobs/${jobId}`, {
      timeoutMs: 15000,
    }),
  getVerificationHistory: (buildingId: number) =>
    request<VerificationRun[]>(`/verification/history/${buildingId}`),

  // Human-in-the-Loop Approvals
  listApprovals: (buildingId?: number) =>
    request<ControlApprovalRequest[]>(
      `/approvals${buildingId ? `?building_id=${buildingId}` : ''}`
    ),
  approveRequest: (
    approvalId: number,
    overrideSetpointC?: number,
    decisionNotes?: string
  ) =>
    request<ControlApprovalRequest>(`/approvals/${approvalId}/approve`, {
      method: 'POST',
      body: JSON.stringify({
        override_setpoint_c: overrideSetpointC,
        decision_notes: decisionNotes,
      }),
    }),
  rejectRequest: (approvalId: number, decisionNotes?: string) =>
    request<ControlApprovalRequest>(`/approvals/${approvalId}/reject`, {
      method: 'POST',
      body: JSON.stringify({ decision_notes: decisionNotes }),
    }),

  // Performance Reports
  listReports: (buildingId: number) =>
    request<PerformanceReport[]>(`/reports/${buildingId}`),
  generateReport: (
    buildingId: number,
    payload: {
      controller_filter?: string;
      start_date?: string;
      end_date?: string;
      verification_run_id?: number;
    }
  ) =>
    request<PerformanceReport>(`/reports/${buildingId}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  downloadReportFile: async (
    reportId: number,
    format: 'csv' | 'pdf',
    canRetryAuth = true
  ): Promise<Blob> => {
    const token = getStoredToken();
    const controller = new AbortController();
    const timerId = globalThis.setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
    let res: Response;
    try {
      res = await fetch(
        `${API_BASE_URL}/reports/${reportId}/download?format=${format}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
          signal: controller.signal,
        }
      );
    } catch (err) {
      throw formatTransportError(err);
    } finally {
      globalThis.clearTimeout(timerId);
    }
    if (res.status === 401) {
      if (canRetryAuth && (await tryRefreshSession())) {
        return api.downloadReportFile(reportId, format, false);
      }
      handleExpiredSession();
    }
    if (!res.ok) {
      throw new ApiError(res.status, `Unable to download ${format.toUpperCase()} report.`);
    }
    return res.blob();
  },

  // External Integrations
  getIntegrationStatus: () =>
    request<{
      adapters: ExternalAdapterStatus[];
      public_dataset_schemas: Record<string, { name: string; required_columns: string[]; notes: string }>;
    }>('/integrations/status'),
  previewWeatherAdapter: (buildingId: number) =>
    request<{
      source: string;
      is_fallback: boolean;
      note?: string;
      points: Array<{ timestamp: string; outdoor_temp_c: number; humidity_pct: number }>;
    }>(`/integrations/weather/${buildingId}`),

  // Health
  health: () =>
    request<{
      status: string;
      database_connected: boolean;
      database_dialect: string;
      redis_connected: boolean;
    }>('/health'),
};
