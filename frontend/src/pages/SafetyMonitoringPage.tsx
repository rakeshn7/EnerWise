import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { useToast } from '../components/Toast';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  PageHeader,
  SectionCard,
  StatusBadge,
} from '../components/UI';
import { useBuildingContext } from '../hooks/useBuildingContext';
import { api } from '../services/api';
import type {
  BuildingSettings,
  MonitoringCurrent,
  SafetyStatusSummary,
  SafetyValidationLog,
  SystemAlert,
} from '../types/api';
import { formatDateTime } from '../utils/formatters';

export function SafetyMonitoringPage() {
  const { selectedBuilding } = useBuildingContext();
  const [settings, setSettings] = useState<BuildingSettings | null>(null);
  const [monitoring, setMonitoring] = useState<MonitoringCurrent | null>(null);
  const [safetySummary, setSafetySummary] = useState<SafetyStatusSummary | null>(null);
  const [safetyLogs, setSafetyLogs] = useState<SafetyValidationLog[]>([]);
  const [alerts, setAlerts] = useState<SystemAlert[]>([]);

  // Interactive Safety Shield Test Tool
  const [testController, setTestController] = useState('RL');
  const [testSetpoint, setTestSetpoint] = useState(14.5);
  const [testVent, setTestVent] = useState(15);
  const [testResult, setTestResult] = useState<SafetyValidationLog | null>(null);

  const [loading, setLoading] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadSafety = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [setRes, monRes, sStatus, sHist, alertRes] = await Promise.all([
        api.getSettings(selectedBuilding.id),
        api.getMonitoringCurrent(selectedBuilding.id),
        api.getSafetyStatus(selectedBuilding.id),
        api.getSafetyHistory(selectedBuilding.id, 30),
        api.getAlerts(selectedBuilding.id, true),
      ]);
      setSettings(setRes);
      setMonitoring(monRes);
      setSafetySummary(sStatus);
      setSafetyLogs(sHist);
      setAlerts(alertRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load safety checks.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadSafety();
  }, [loadSafety]);

  const handleTestShield = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBuilding) return;
    setTesting(true);
    setError(null);
    try {
      const res = await api.validateSafetyAction({
        building_id: selectedBuilding.id,
        source_controller: testController,
        proposed_setpoint_c: testSetpoint,
        proposed_ventilation_pct: testVent,
      });
      setTestResult(res);
      if (res.decision === 'PERMITTED') {
        toast.success('Safety Check Passed', res.reason);
      } else {
        toast.warning(`Safety Shield: ${res.decision}`, res.reason);
      }
      await loadSafety();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Safety validation failed.');
    } finally {
      setTesting(false);
    }
  };

  const handleResolve = async (alertId: number) => {
    try {
      await api.resolveAlert(alertId);
      toast.success('Alert resolved', 'System alert marked as acknowledged.');
      await loadSafety();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to resolve alert.');
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to inspect Safety Check metrics, shield audit logs, and alerts."
      />
    );
  }

  if (loading && !settings) {
    return <LoadingState message="Loading Deterministic Safety Shield monitoring..." />;
  }

  const r = monitoring?.current_reading;
  const tempOk =
    r && settings
      ? r.indoor_temp_c >= settings.temp_min_c - 0.3 &&
        r.indoor_temp_c <= settings.temp_max_c + 0.3
      : true;

  return (
    <div>
      <PageHeader
        title="Safety Monitoring"
        description="Independent Deterministic Safety Shield monitoring thermal comfort, fresh-air ventilation minimums, setpoint step bounds, and fallback activity."
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadSafety()} /> : null}

      {safetySummary ? (
        <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-4 lg:divide-x lg:divide-y-0">
          <div className="p-4">
            <p className="text-xs text-text-secondary">Total Safety Checks</p>
            <p className="mt-1 text-xl font-semibold tabular-nums">
              {safetySummary.total_checks}
            </p>
            <p className="mt-1 text-[11px] text-text-secondary">
              Latest: {safetySummary.latest_decision}
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Actions Permitted</p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-accent-success">
              {safetySummary.permitted_count}
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Actions Corrected (Clamped)</p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-accent-primary">
              {safetySummary.corrected_count}
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Rejected / RBC Fallbacks</p>
            <p className="mt-1 text-xl font-semibold tabular-nums">
              {safetySummary.rejected_or_fallback_count}
            </p>
          </div>
        </div>
      ) : null}

      {settings && r ? (
        <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
          <SectionCard title="Thermal Comfort Band" subtitle="Configured indoor limits">
            <div className="flex items-center justify-between">
              <span className="text-lg font-semibold tabular-nums">
                {r.indoor_temp_c.toFixed(1)} °C
              </span>
              <StatusBadge tone={tempOk ? 'success' : 'warning'}>
                {tempOk ? 'Within Limits' : 'Out of Range'}
              </StatusBadge>
            </div>
            <p className="mt-1.5 text-xs text-text-secondary">
              Allowed: {settings.temp_min_c}–{settings.temp_max_c} °C · Max step ±
              {settings.max_setpoint_step_c} °C
            </p>
          </SectionCard>

          <SectionCard title="Minimum Ventilation" subtitle="Fresh-air requirement">
            <div className="flex items-center justify-between">
              <span className="text-lg font-semibold tabular-nums">
                {settings.ventilation_min_pct}% min
              </span>
              <StatusBadge tone="success">Enforced</StatusBadge>
            </div>
            <p className="mt-1.5 text-xs text-text-secondary">
              Shield clamps any action below {settings.ventilation_min_pct}%.
            </p>
          </SectionCard>

          <SectionCard title="Equipment Power & Setpoints" subtitle="Hardware bounds">
            <div className="flex items-center justify-between">
              <span className="text-lg font-semibold tabular-nums">
                {r.hvac_power_kw.toFixed(0)} / {settings.hvac_max_power_kw.toFixed(0)} kW
              </span>
              <StatusBadge tone="success">Safe Bounds</StatusBadge>
            </div>
            <p className="mt-1.5 text-xs text-text-secondary">
              Allowed: {settings.hvac_min_setpoint_c}–{settings.hvac_max_setpoint_c} °C
            </p>
          </SectionCard>
        </div>
      ) : null}

      {/* Interactive Safety Shield Test Console */}
      <SectionCard
        title="Test Deterministic Safety Shield"
        subtitle="Propose a candidate setpoint and ventilation rate (e.g., an unsafe 14.5 °C from RL) to verify deterministic projection and audit logging"
        className="mb-6"
      >
        <form onSubmit={handleTestShield} className="flex flex-wrap items-end gap-4 text-xs">
          <div>
            <label className="block font-medium text-text-secondary">Source Controller</label>
            <select
              value={testController}
              onChange={(e) => setTestController(e.target.value)}
              className="mt-1 rounded-md border border-border-subtle px-3 py-1.5 text-sm"
            >
              <option value="RL">RL (SAC)</option>
              <option value="MPC">MPC</option>
              <option value="HYBRID">HYBRID</option>
              <option value="HUMAN_OVERRIDE">HUMAN_OVERRIDE</option>
            </select>
          </div>
          <div>
            <label className="block font-medium text-text-secondary">Proposed Setpoint (°C)</label>
            <input
              type="number"
              step="0.5"
              value={testSetpoint}
              onChange={(e) => setTestSetpoint(Number(e.target.value))}
              className="mt-1 w-32 rounded-md border border-border-subtle px-3 py-1.5 text-sm"
            />
          </div>
          <div>
            <label className="block font-medium text-text-secondary">Proposed Ventilation (%)</label>
            <input
              type="number"
              value={testVent}
              onChange={(e) => setTestVent(Number(e.target.value))}
              className="mt-1 w-32 rounded-md border border-border-subtle px-3 py-1.5 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={testing}
            className="rounded-md bg-accent-primary px-4 py-2 text-xs font-medium text-white hover:bg-[#264C76]"
          >
            {testing ? 'Validating...' : 'Run Safety Check'}
          </button>
        </form>

        {testResult ? (
          <div className="mt-4 rounded border border-border-subtle bg-bg-secondary p-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge
                tone={
                  testResult.decision === 'PERMITTED'
                    ? 'success'
                    : testResult.decision === 'CORRECTED'
                    ? 'warning'
                    : 'danger'
                }
              >
                {testResult.decision}
              </StatusBadge>
              <span>
                Proposed: {testResult.proposed_setpoint_c.toFixed(1)} °C /{' '}
                {testResult.proposed_ventilation_pct}% → Final Applied:{' '}
                <strong>
                  {testResult.final_setpoint_c.toFixed(1)} °C /{' '}
                  {testResult.final_ventilation_pct}%
                </strong>
              </span>
            </div>
            <p className="mt-1.5 text-text-secondary">{testResult.reason}</p>
          </div>
        ) : null}
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Safety Shield Audit Log"
          subtitle="Every permitted, corrected, or rejected action reaching the simulated actuator"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border-subtle text-text-secondary">
                <tr>
                  <th className="py-2 pr-2 font-medium">Time</th>
                  <th className="py-2 pr-2 font-medium">Source</th>
                  <th className="py-2 pr-2 font-medium">Decision</th>
                  <th className="py-2 pr-2 font-medium">Setpoint</th>
                  <th className="py-2 font-medium">Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {safetyLogs.slice(0, 12).map((log) => (
                  <tr key={log.id}>
                    <td className="py-2 pr-2 tabular-nums whitespace-nowrap">
                      {formatDateTime(log.created_at)}
                    </td>
                    <td className="py-2 pr-2">{log.source_controller}</td>
                    <td className="py-2 pr-2">
                      <StatusBadge
                        tone={
                          log.decision === 'PERMITTED'
                            ? 'success'
                            : log.decision === 'CORRECTED'
                            ? 'warning'
                            : 'danger'
                        }
                      >
                        {log.decision}
                      </StatusBadge>
                    </td>
                    <td className="py-2 pr-2 tabular-nums whitespace-nowrap">
                      {log.proposed_setpoint_c.toFixed(1)} → {log.final_setpoint_c.toFixed(1)} °C
                    </td>
                    <td className="py-2 text-text-secondary">{log.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>

        <SectionCard
          title="System Alerts"
          subtitle="Comfort, high-demand, and fallback alerts"
        >
          {alerts.length === 0 ? (
            <EmptyState
              title="No alerts logged"
              description="All comfort and safety boundaries are clear."
            />
          ) : (
            <div className="divide-y divide-border-subtle">
              {alerts.map((a) => (
                <div
                  key={a.id}
                  className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-text-primary">
                        {a.title}
                      </span>
                      <StatusBadge tone={a.severity === 'warning' ? 'warning' : 'neutral'}>
                        {a.severity}
                      </StatusBadge>
                    </div>
                    <p className="mt-1 text-xs text-text-secondary">{a.message}</p>
                  </div>
                  {a.is_resolved ? (
                    <StatusBadge tone="success">
                      <CheckCircle2 className="h-3 w-3" />
                      <span>Resolved</span>
                    </StatusBadge>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void handleResolve(a.id)}
                      className="shrink-0 rounded border border-border-subtle px-2.5 py-1 text-xs hover:bg-bg-secondary"
                    >
                      Mark resolved
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      </div>
    </div>
  );
}
