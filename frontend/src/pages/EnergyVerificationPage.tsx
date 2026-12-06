import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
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
import type { VerificationJobStatus, VerificationRun } from '../types/api';
import {
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatShortTime,
} from '../utils/formatters';

export function EnergyVerificationPage() {
  const { selectedBuilding } = useBuildingContext();
  const [runs, setRuns] = useState<VerificationRun[]>([]);
  const [activeRun, setActiveRun] = useState<VerificationRun | null>(null);
  const [controller, setController] = useState<'HYBRID' | 'MPC' | 'RL'>('HYBRID');
  const [duration, setDuration] = useState<number>(24);
  const [seed, setSeed] = useState<number>(42);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [jobStatus, setJobStatus] = useState<VerificationJobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const submitLockRef = useRef(false);
  const pollTimerRef = useRef<number | null>(null);
  const activePollTokenRef = useRef<number>(0);
  const toast = useToast();

  const stopPolling = useCallback(() => {
    activePollTokenRef.current += 1;
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  useEffect(() => stopPolling, [stopPolling]);

  const loadVerification = useCallback(async () => {
    if (!selectedBuilding) return;
    stopPolling();
    submitLockRef.current = false;
    setRunning(false);
    setJobStatus(null);
    setLoading(true);
    setError(null);
    try {
      const list = await api.getVerificationHistory(selectedBuilding.id);
      setRuns(list);
      setActiveRun(list[0] ?? null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to load counterfactual verification runs.'
      );
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding, stopPolling]);

  useEffect(() => {
    void loadVerification();
  }, [loadVerification]);

  const handleRunTwin = async () => {
    if (!selectedBuilding || submitLockRef.current) return;
    submitLockRef.current = true;
    stopPolling();
    const pollToken = activePollTokenRef.current;
    const buildingId = selectedBuilding.id;

    setRunning(true);
    setError(null);
    setJobStatus(null);

    const finalize = () => {
      if (activePollTokenRef.current === pollToken) {
        submitLockRef.current = false;
        setRunning(false);
      }
    };

    try {
      const submitted = await api.startVerificationJob(
        buildingId,
        controller,
        duration,
        seed
      );
      if (activePollTokenRef.current !== pollToken) return;
      setJobStatus(submitted);

      const handleTerminal = (terminal: VerificationJobStatus) => {
        if (activePollTokenRef.current !== pollToken) return;
        setJobStatus(terminal);
        if (terminal.status === 'completed' && terminal.result) {
          const completedRun = terminal.result;
          setActiveRun(completedRun);
          setRuns((prev) => [completedRun, ...prev.filter((r) => r.id !== completedRun.id)]);
          toast.success(
            'Verification twin completed',
            `${terminal.reporting_controller} vs RBC: ${completedRun.energy_savings_kwh.toFixed(
              1
            )} kWh savings verified.`
          );
          finalize();
        } else if (terminal.status === 'failed') {
          setError(terminal.error_message || 'Verification twin job failed.');
          finalize();
        } else {
          setError(
            terminal.error_message ||
              'Verification job finished without returning a result payload. Please reload or run again.'
          );
          finalize();
        }
      };

      if (submitted.status === 'completed' || submitted.status === 'failed') {
        handleTerminal(submitted);
        return;
      }

      let transientPollFailures = 0;
      const pollOnce = async () => {
        if (activePollTokenRef.current !== pollToken) return;
        try {
          const latest = await api.getVerificationJob(submitted.job_id);
          if (activePollTokenRef.current !== pollToken) return;
          transientPollFailures = 0;

          if (latest.status === 'completed' || latest.status === 'failed') {
            handleTerminal(latest);
            return;
          }
          setJobStatus(latest);
          pollTimerRef.current = window.setTimeout(() => {
            void pollOnce();
          }, 500);
        } catch (err) {
          if (activePollTokenRef.current !== pollToken) return;
          transientPollFailures += 1;
          if (transientPollFailures < 3) {
            pollTimerRef.current = window.setTimeout(() => {
              void pollOnce();
            }, 1000);
            return;
          }
          setError(
            err instanceof Error
              ? err.message
              : 'Lost connection while polling verification job progress.'
          );
          finalize();
        }
      };

      pollTimerRef.current = window.setTimeout(() => {
        void pollOnce();
      }, 350);
    } catch (err) {
      if (activePollTokenRef.current === pollToken) {
        setError(err instanceof Error ? err.message : 'Verification twin failed.');
        finalize();
      }
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to run the IPMVP-inspired Counterfactual Verification Twin."
      />
    );
  }

  if (loading && !activeRun) {
    return <LoadingState message="Loading counterfactual verification twin..." />;
  }

  const hourlyChart =
    activeRun?.hourly_comparison.map((h) => ({
      time: formatShortTime(h.timestamp),
      rbcKw: Number(h.rbc_power_kw.toFixed(1)),
      aiKw: Number(h.ai_power_kw.toFixed(1)),
      rbcCost: Number(h.rbc_cost.toFixed(2)),
      aiCost: Number(h.ai_cost.toFixed(2)),
      rbcTemp: Number(h.rbc_indoor_temp_c.toFixed(2)),
      aiTemp: Number(h.ai_indoor_temp_c.toFixed(2)),
    })) ?? [];

  const summaryBarData = activeRun
    ? [
        {
          metric: 'Energy (kWh)',
          RBC: activeRun.rbc_energy_kwh,
          AI: activeRun.ai_energy_kwh,
        },
        {
          metric: 'Peak (kW)',
          RBC: activeRun.rbc_peak_kw,
          AI: activeRun.ai_peak_kw,
        },
        {
          metric: 'CO₂ (kg)',
          RBC: activeRun.rbc_co2_kg,
          AI: activeRun.ai_co2_kg,
        },
      ]
    : [];

  return (
    <div>
      <PageHeader
        title="Energy Verification"
        description="IPMVP-style Counterfactual Dual-Simulation Twin running Conventional RBC and AI Control side-by-side under identical weather, occupancy, events, and tariffs."
        actions={
          <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
            <select
              value={controller}
              onChange={(e) => setController(e.target.value as 'HYBRID' | 'MPC' | 'RL')}
              className="whitespace-nowrap rounded-md border border-border-subtle bg-bg-main px-2.5 py-1.5 text-xs font-medium"
            >
              <option value="HYBRID">Twin B: Hybrid MPC + RL</option>
              <option value="MPC">Twin B: Constrained MPC</option>
              <option value="RL">Twin B: RL (SAC)</option>
            </select>
            <select
              value={duration}
              onChange={(e) => setDuration(Number(e.target.value))}
              className="whitespace-nowrap rounded-md border border-border-subtle bg-bg-main px-2.5 py-1.5 text-xs font-medium"
            >
              <option value={12}>12 hours</option>
              <option value={24}>24 hours</option>
              <option value={48}>48 hours</option>
            </select>
            <label
              htmlFor="verification-seed-input"
              className="whitespace-nowrap text-xs text-text-secondary"
            >
              Seed
            </label>
            <input
              id="verification-seed-input"
              type="number"
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value))}
              title="Random Seed"
              className="w-16 rounded-md border border-border-subtle bg-bg-main px-2 py-1.5 text-xs"
            />
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRunTwin()}
              className="whitespace-nowrap rounded-md bg-accent-primary px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
            >
              {running ? 'Running Dual Twin...' : 'Run Verification Twin'}
            </button>
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadVerification()} /> : null}

      {running && jobStatus ? (
        <div
          role="status"
          aria-live="polite"
          className="mb-4 rounded-md border border-border-subtle bg-bg-main px-4 py-3 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <StatusBadge tone="primary">
                {jobStatus.status === 'queued' ? 'Queued' : 'Running Twin'}
              </StatusBadge>
              <span className="font-medium text-text-primary">
                {jobStatus.reporting_controller} vs RBC ({jobStatus.completed_steps} /{' '}
                {jobStatus.total_steps} hours)
              </span>
              {jobStatus.deduplicated ? (
                <span className="text-text-secondary">· Attached to active job</span>
              ) : null}
            </div>
            <span className="tabular-nums font-medium text-accent-primary">
              {jobStatus.progress_pct}%
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-bg-secondary">
            <div
              className="h-full bg-accent-primary transition-all duration-300"
              style={{ width: `${Math.max(5, jobStatus.progress_pct)}%` }}
            />
          </div>
        </div>
      ) : null}

      {activeRun ? (
        <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-md border border-border-subtle bg-bg-main px-4 py-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge tone={activeRun.comparable ? 'success' : 'danger'}>
                {activeRun.comparable ? 'Fair Comparison Verified' : 'Incomparable Runs'}
              </StatusBadge>
              <span className="text-text-secondary">{activeRun.comparability_notes}</span>
            </div>
            <span className="text-text-secondary">
              Run #{activeRun.id} · {formatDateTime(activeRun.created_at)}
            </span>
          </div>

          {/* 6 KPI Summary Strip */}
          <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-y-0">
            <div className="p-4">
              <p className="text-xs text-text-secondary">Baseline Energy (RBC)</p>
              <p className="mt-1 text-lg font-semibold tabular-nums">
                {formatNumber(activeRun.rbc_energy_kwh, 1)} kWh
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">
                AI Energy ({activeRun.reporting_controller})
              </p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-accent-primary">
                {formatNumber(activeRun.ai_energy_kwh, 1)} kWh
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Energy Savings</p>
              <p
                className={`mt-1 text-lg font-semibold tabular-nums ${
                  activeRun.energy_savings_kwh >= 0 ? 'text-accent-success' : 'text-[#B42318]'
                }`}
              >
                {formatNumber(activeRun.energy_savings_kwh, 1)} kWh ({activeRun.energy_savings_pct.toFixed(1)}%)
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Cost Savings</p>
              <p
                className={`mt-1 text-lg font-semibold tabular-nums ${
                  activeRun.cost_savings >= 0 ? 'text-accent-success' : 'text-[#B42318]'
                }`}
              >
                {formatCurrency(activeRun.cost_savings)}
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Peak Demand Reduction</p>
              <p
                className={`mt-1 text-lg font-semibold tabular-nums ${
                  activeRun.peak_demand_reduction_kw >= 0
                    ? 'text-accent-success'
                    : 'text-[#B42318]'
                }`}
              >
                {formatNumber(activeRun.peak_demand_reduction_kw, 1)} kW
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Estimated CO₂ Reduction</p>
              <p
                className={`mt-1 text-lg font-semibold tabular-nums ${
                  activeRun.co2_reduction_kg >= 0 ? 'text-accent-success' : 'text-[#B42318]'
                }`}
              >
                {formatNumber(activeRun.co2_reduction_kg, 1)} kg
              </p>
            </div>
          </div>

          {/* Twin Charts */}
          <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
            <SectionCard
              title="Hourly Power Consumption: RBC vs AI"
              subtitle="Independent dual simulation under identical disturbances (kW)"
            >
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={hourlyChart} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                    <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="time"
                      tick={{ fontSize: 11, fill: '#667085' }}
                      label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#667085' }}
                      label={{ value: 'Power (kW)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                    />
                    <Tooltip />
                    <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                    <Line
                      isAnimationActive={false}
                      type="monotone"
                      dataKey="rbcKw"
                      name="RBC Baseline (kW)"
                      stroke="#667085"
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                      dot={false}
                    />
                    <Line
                      isAnimationActive={false}
                      type="monotone"
                      dataKey="aiKw"
                      name={`AI (${activeRun.reporting_controller}) (kW)`}
                      stroke="#315E91"
                      strokeWidth={2}
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </SectionCard>

            <SectionCard
              title="Indoor Temperature Trajectory Comparison"
              subtitle={`Comfort range: ${selectedBuilding.comfort_temp_min_c}–${selectedBuilding.comfort_temp_max_c} °C`}
            >
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={hourlyChart} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                    <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="time"
                      tick={{ fontSize: 11, fill: '#667085' }}
                      label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                    />
                    <YAxis
                      domain={['auto', 'auto']}
                      tick={{ fontSize: 11, fill: '#667085' }}
                      label={{ value: 'Temperature (°C)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                    />
                    <Tooltip />
                    <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                    <Line
                      isAnimationActive={false}
                      type="monotone"
                      dataKey="rbcTemp"
                      name="RBC Indoor Temp (°C)"
                      stroke="#667085"
                      strokeWidth={1.5}
                      strokeDasharray="4 4"
                      dot={false}
                    />
                    <Line
                      isAnimationActive={false}
                      type="monotone"
                      dataKey="aiTemp"
                      name="AI Indoor Temp (°C)"
                      stroke="#315E91"
                      strokeWidth={2}
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </SectionCard>
          </div>

          <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
            <SectionCard
              title="Controller Performance Comparison Table"
              subtitle="All 9 counterfactual verification metrics computed identically for Twin A and Twin B"
            >
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border-subtle text-text-secondary">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Metric</th>
                      <th className="py-2 pr-3 font-medium">RBC Baseline</th>
                      <th className="py-2 pr-3 font-medium">
                        AI ({activeRun.reporting_controller})
                      </th>
                      <th className="py-2 font-medium">Difference</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    <tr>
                      <td className="py-2 pr-3">Total Electricity (kWh)</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_energy_kwh.toFixed(1)}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_energy_kwh.toFixed(1)}</td>
                      <td className="py-2 tabular-nums font-medium">
                        {activeRun.energy_savings_kwh.toFixed(1)} kWh saved
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Peak Demand (kW)</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_peak_kw.toFixed(1)}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_peak_kw.toFixed(1)}</td>
                      <td className="py-2 tabular-nums">
                        {activeRun.peak_demand_reduction_kw.toFixed(1)} kW
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Operating Cost (USD)</td>
                      <td className="py-2 pr-3 tabular-nums">{formatCurrency(activeRun.rbc_cost)}</td>
                      <td className="py-2 pr-3 tabular-nums">{formatCurrency(activeRun.ai_cost)}</td>
                      <td className="py-2 tabular-nums">{formatCurrency(activeRun.cost_savings)}</td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Estimated CO₂ (kg)</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_co2_kg.toFixed(1)}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_co2_kg.toFixed(1)}</td>
                      <td className="py-2 tabular-nums">{activeRun.co2_reduction_kg.toFixed(1)} kg</td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Average Indoor Temp (°C)</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_avg_temp_c.toFixed(2)}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_avg_temp_c.toFixed(2)}</td>
                      <td className="py-2 tabular-nums">
                        {(activeRun.ai_avg_temp_c - activeRun.rbc_avg_temp_c).toFixed(2)} °C
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Thermal Comfort Violations</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_comfort_violations}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_comfort_violations}</td>
                      <td className="py-2 tabular-nums">
                        {activeRun.rbc_comfort_violations - activeRun.ai_comfort_violations}
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Ventilation Violations</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_vent_violations}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_vent_violations}</td>
                      <td className="py-2 tabular-nums">0</td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">HVAC Cycling Score (°C Δ)</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.rbc_cycling_score.toFixed(2)}</td>
                      <td className="py-2 pr-3 tabular-nums">{activeRun.ai_cycling_score.toFixed(2)}</td>
                      <td className="py-2 tabular-nums">
                        {(activeRun.rbc_cycling_score - activeRun.ai_cycling_score).toFixed(2)}
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 pr-3">Forecast Validation MAE</td>
                      <td className="py-2 pr-3">—</td>
                      <td className="py-2 pr-3 tabular-nums">
                        {activeRun.forecast_mae_kw !== null
                          ? `${activeRun.forecast_mae_kw.toFixed(1)} kW`
                          : 'N/A'}
                      </td>
                      <td className="py-2">—</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </SectionCard>

            <SectionCard
              title="RBC vs AI Cumulative Totals"
              subtitle="Direct side-by-side comparison of energy, peak demand, and CO₂"
            >
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={summaryBarData} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
                    <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                    <XAxis dataKey="metric" tick={{ fontSize: 11, fill: '#667085' }} />
                    <YAxis tick={{ fontSize: 11, fill: '#667085' }} />
                    <Tooltip />
                    <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                    <Bar isAnimationActive={false} dataKey="RBC" name="RBC Baseline" fill="#667085" radius={[3, 3, 0, 0]} />
                    <Bar isAnimationActive={false} dataKey="AI" name="AI Controller" fill="#315E91" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </SectionCard>
          </div>

          <SectionCard
            title="IPMVP-Inspired Verification Methodology & History"
            subtitle="Simulation-based counterfactual measurement and verification (not formal IPMVP certification)"
          >
            <p className="mb-4 text-xs leading-relaxed text-text-secondary">
              {activeRun.methodology_notes}
            </p>
            {runs.length > 1 ? (
              <div className="flex flex-wrap gap-2 border-t border-border-subtle pt-3">
                {runs.slice(0, 8).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => setActiveRun(r)}
                    className={`rounded border px-2.5 py-1 text-xs ${
                      r.id === activeRun.id
                        ? 'border-accent-primary bg-[#EEF4FA] font-medium text-accent-primary'
                        : 'border-border-subtle text-text-secondary hover:bg-bg-secondary'
                    }`}
                  >
                    Run #{r.id} ({r.reporting_controller}, {r.duration_hours}h):{' '}
                    {r.energy_savings_pct.toFixed(1)}%
                  </button>
                ))}
              </div>
            ) : null}
          </SectionCard>
        </>
      ) : (
        <EmptyState
          title="No counterfactual verification runs yet"
          description="Click Run Verification Twin above to evaluate RBC vs AI under identical conditions."
        />
      )}
    </div>
  );
}
