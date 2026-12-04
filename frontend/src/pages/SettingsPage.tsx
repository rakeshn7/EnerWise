import React, { useCallback, useEffect, useState } from 'react';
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
  ControllerMode,
  ExternalAdapterStatus,
  PreconditioningMode,
} from '../types/api';

export function SettingsPage() {
  const { selectedBuilding, refreshBuildings } = useBuildingContext();
  const [settings, setSettings] = useState<BuildingSettings | null>(null);
  const [adapters, setAdapters] = useState<ExternalAdapterStatus[]>([]);
  const [weatherPreview, setWeatherPreview] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadSettings = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [res, intRes] = await Promise.all([
        api.getSettings(selectedBuilding.id),
        api.getIntegrationStatus(),
      ]);
      setSettings(res);
      setAdapters(intRes.adapters);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load building settings.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBuilding || !settings) return;
    setSaving(true);
    setSavedMsg(null);
    setError(null);
    try {
      const updated = await api.updateSettings(selectedBuilding.id, {
        temp_min_c: settings.temp_min_c,
        temp_max_c: settings.temp_max_c,
        humidity_min_pct: settings.humidity_min_pct,
        humidity_max_pct: settings.humidity_max_pct,
        ventilation_min_pct: settings.ventilation_min_pct,
        hvac_min_setpoint_c: settings.hvac_min_setpoint_c,
        hvac_max_setpoint_c: settings.hvac_max_setpoint_c,
        hvac_max_power_kw: settings.hvac_max_power_kw,
        electricity_tariff_per_kwh: settings.electricity_tariff_per_kwh,
        peak_tariff_per_kwh: settings.peak_tariff_per_kwh,
        off_peak_tariff_per_kwh: settings.off_peak_tariff_per_kwh,
        grid_emission_factor_kg_per_kwh: settings.grid_emission_factor_kg_per_kwh,
        active_controller_mode: settings.active_controller_mode,
        mpc_horizon_hours: settings.mpc_horizon_hours,
        simulation_speed: settings.simulation_speed,
        notify_comfort_breach: settings.notify_comfort_breach,
        notify_high_demand: settings.notify_high_demand,
        notify_safety_fallback: settings.notify_safety_fallback,
        high_demand_threshold_kw: settings.high_demand_threshold_kw,
        preconditioning_enabled: settings.preconditioning_enabled,
        preconditioning_mode: settings.preconditioning_mode,
        require_human_approval: settings.require_human_approval,
        max_setpoint_step_c: settings.max_setpoint_step_c,
      });
      setSettings(updated);
      setSavedMsg('Settings saved and applied to building optimization & safety checks.');
      toast.success('Settings updated', 'Comfort, tariff, and safety thresholds saved.');
      await refreshBuildings();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update settings.');
    } finally {
      setSaving(false);
    }
  };

  const handleTestWeather = async () => {
    if (!selectedBuilding) return;
    setError(null);
    try {
      const w = await api.previewWeatherAdapter(selectedBuilding.id);
      const p0 = w.points[0];
      setWeatherPreview(
        `Source: ${w.source} (${w.is_fallback ? 'Fallback' : 'Live'}) · Next hour: ${
          p0?.outdoor_temp_c ?? '—'
        } °C, ${p0?.humidity_pct ?? '—'}% RH. ${w.note ?? ''}`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Weather adapter preview failed.');
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to configure thermal limits, utility tariffs, safety bounds, and external adapters."
      />
    );
  }

  if (loading && !settings) {
    return <LoadingState message="Loading building configuration..." />;
  }

  if (!settings) return null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description={`Configure comfort limits, minimum ventilation, utility tariffs, safety bounds, pre-conditioning, and external integrations for ${selectedBuilding.name}.`}
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadSettings()} /> : null}
      {savedMsg ? (
        <div className="flex items-center justify-between rounded-md border border-[#C1E0D4] bg-[#EDF7F3] px-4 py-2.5 text-xs text-[#32856A]">
          <span>{savedMsg}</span>
          <StatusBadge tone="success">Saved</StatusBadge>
        </div>
      ) : null}

      <form onSubmit={handleSave} className="space-y-6">
        <SectionCard
          title="Thermal Comfort, Ventilation & Safety Shield Limits"
          subtitle="Hard boundaries enforced independently by the Deterministic Safety Shield"
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Min Comfort Temp (°C)
              </label>
              <input
                type="number"
                step="0.5"
                value={settings.temp_min_c}
                onChange={(e) =>
                  setSettings({ ...settings, temp_min_c: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Max Comfort Temp (°C)
              </label>
              <input
                type="number"
                step="0.5"
                value={settings.temp_max_c}
                onChange={(e) =>
                  setSettings({ ...settings, temp_max_c: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Min Humidity (%)
              </label>
              <input
                type="number"
                value={settings.humidity_min_pct}
                onChange={(e) =>
                  setSettings({ ...settings, humidity_min_pct: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Max Humidity (%)
              </label>
              <input
                type="number"
                value={settings.humidity_max_pct}
                onChange={(e) =>
                  setSettings({ ...settings, humidity_max_pct: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Min Ventilation (%)
              </label>
              <input
                type="number"
                value={settings.ventilation_min_pct}
                onChange={(e) =>
                  setSettings({ ...settings, ventilation_min_pct: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Max Setpoint Step (°C)
              </label>
              <input
                type="number"
                step="0.5"
                min={0.5}
                max={6.0}
                value={settings.max_setpoint_step_c}
                onChange={(e) =>
                  setSettings({ ...settings, max_setpoint_step_c: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Electricity Tariffs & Grid Emission Factor"
          subtitle="Time-of-use rates and carbon accounting parameters"
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Standard Tariff ($/kWh)
              </label>
              <input
                type="number"
                step="0.01"
                value={settings.electricity_tariff_per_kwh}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    electricity_tariff_per_kwh: Number(e.target.value),
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                On-Peak Tariff ($/kWh)
              </label>
              <input
                type="number"
                step="0.01"
                value={settings.peak_tariff_per_kwh}
                onChange={(e) =>
                  setSettings({ ...settings, peak_tariff_per_kwh: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Off-Peak Tariff ($/kWh)
              </label>
              <input
                type="number"
                step="0.01"
                value={settings.off_peak_tariff_per_kwh}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    off_peak_tariff_per_kwh: Number(e.target.value),
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Grid Emission Factor (kg CO₂/kWh)
              </label>
              <input
                type="number"
                step="0.01"
                value={settings.grid_emission_factor_kg_per_kwh}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    grid_emission_factor_kg_per_kwh: Number(e.target.value),
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Controller, Pre-Conditioning, Human Approval & Simulation"
          subtitle="Configure active AI strategy, surge pre-conditioning behavior, and operator approvals"
        >
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Active Controller Mode
              </label>
              <select
                value={settings.active_controller_mode}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    active_controller_mode: e.target.value as ControllerMode,
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              >
                <option value="HYBRID">Hybrid MPC + RL</option>
                <option value="MPC">Constrained MPC</option>
                <option value="RL">RL (SAC Policy)</option>
                <option value="RBC">Rule-Based Control (RBC)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Pre-Conditioning Mode
              </label>
              <select
                value={settings.preconditioning_mode}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    preconditioning_mode: e.target.value as PreconditioningMode,
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              >
                <option value="automatic">Automatic</option>
                <option value="manual_approval">Manual Approval</option>
                <option value="disabled">Disabled</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                MPC Horizon (h)
              </label>
              <input
                type="number"
                min={1}
                max={24}
                value={settings.mpc_horizon_hours}
                onChange={(e) =>
                  setSettings({ ...settings, mpc_horizon_hours: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                Simulation Speed (x)
              </label>
              <input
                type="number"
                step="0.5"
                min={0.5}
                max={60}
                value={settings.simulation_speed}
                onChange={(e) =>
                  setSettings({ ...settings, simulation_speed: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-text-primary">
                High Demand Alert (kW)
              </label>
              <input
                type="number"
                value={settings.high_demand_threshold_kw}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    high_demand_threshold_kw: Number(e.target.value),
                  })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="mt-5 flex flex-wrap gap-6 border-t border-border-subtle pt-4 text-xs">
            <label className="flex items-center gap-2 text-text-primary">
              <input
                type="checkbox"
                checked={settings.preconditioning_enabled}
                onChange={(e) =>
                  setSettings({ ...settings, preconditioning_enabled: e.target.checked })
                }
              />
              <span>Enable surge pre-conditioning</span>
            </label>
            <label className="flex items-center gap-2 text-text-primary">
              <input
                type="checkbox"
                checked={settings.require_human_approval}
                onChange={(e) =>
                  setSettings({ ...settings, require_human_approval: e.target.checked })
                }
              />
              <span>Require Human Approval for AI setpoint changes</span>
            </label>
            <label className="flex items-center gap-2 text-text-primary">
              <input
                type="checkbox"
                checked={settings.notify_comfort_breach}
                onChange={(e) =>
                  setSettings({ ...settings, notify_comfort_breach: e.target.checked })
                }
              />
              <span>Notify on thermal comfort breach</span>
            </label>
            <label className="flex items-center gap-2 text-text-primary">
              <input
                type="checkbox"
                checked={settings.notify_high_demand}
                onChange={(e) =>
                  setSettings({ ...settings, notify_high_demand: e.target.checked })
                }
              />
              <span>Notify on peak demand threshold</span>
            </label>
            <label className="flex items-center gap-2 text-text-primary">
              <input
                type="checkbox"
                checked={settings.notify_safety_fallback}
                onChange={(e) =>
                  setSettings({ ...settings, notify_safety_fallback: e.target.checked })
                }
              />
              <span>Notify on safety fallback</span>
            </label>
          </div>
        </SectionCard>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-accent-primary px-5 py-2 text-sm font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
          >
            {saving ? 'Saving settings...' : 'Save building settings'}
          </button>
        </div>
      </form>

      {/* External Data & Co-Simulation Adapters */}
      <SectionCard
        title="External Weather & Simulation Adapters"
        subtitle="Hardware-agnostic adapter status; local simulation stays operational when external tools are not installed"
        rightSlot={
          <button
            type="button"
            onClick={() => void handleTestWeather()}
            className="rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary"
          >
            Test Weather Adapter
          </button>
        }
      >
        {weatherPreview ? (
          <div className="mb-4 rounded border border-border-subtle bg-bg-secondary px-3.5 py-2 text-xs text-text-primary">
            {weatherPreview}
          </div>
        ) : null}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border-subtle text-text-secondary">
              <tr>
                <th className="py-2 pr-3 font-medium">Integration Adapter</th>
                <th className="py-2 pr-3 font-medium">Status</th>
                <th className="py-2 pr-3 font-medium">Description</th>
                <th className="py-2 font-medium">Setup / Fallback</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {adapters.map((a) => (
                <tr key={a.name}>
                  <td className="py-2.5 pr-3 font-medium text-text-primary">{a.name}</td>
                  <td className="py-2.5 pr-3">
                    <StatusBadge tone={a.available ? 'success' : 'neutral'}>
                      {a.status}
                    </StatusBadge>
                  </td>
                  <td className="py-2.5 pr-3 text-text-secondary">{a.description}</td>
                  <td className="py-2.5 text-text-secondary">{a.setup_instructions}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SectionCard>
    </div>
  );
}
