import { useCallback, useEffect, useState } from 'react';
import {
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
  SystemArchitectureDiagram,
} from '../components/UI';
import { useBuildingContext } from '../hooks/useBuildingContext';
import { api } from '../services/api';
import type {
  ControlApprovalRequest,
  ControllerMode,
  OptimizationHistory,
  OptimizationRun,
  RLStatus,
} from '../types/api';
import {
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatShortTime,
} from '../utils/formatters';

type OptTab = 'center' | 'rl' | 'approvals';

export function OptimizationPage() {
  const { selectedBuilding } = useBuildingContext();
  const [tab, setTab] = useState<OptTab>('center');
  const [mode, setMode] = useState<ControllerMode>('MPC');
  const [horizon, setHorizon] = useState<number>(6);
  const [history, setHistory] = useState<OptimizationHistory | null>(null);
  const [activeRun, setActiveRun] = useState<OptimizationRun | null>(null);
  const [rlStatus, setRlStatus] = useState<RLStatus | null>(null);
  const [approvals, setApprovals] = useState<ControlApprovalRequest[]>([]);
  const [timesteps, setTimesteps] = useState<number>(2000);
  const [seed, setSeed] = useState<number>(42);
  const [evalMessage, setEvalMessage] = useState<string | null>(null);
  const [overrideInput, setOverrideInput] = useState<Record<number, string>>({});
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadOptimization = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [hist, settings, rl, appList] = await Promise.all([
        api.getOptimizationHistory(selectedBuilding.id, 15),
        api.getSettings(selectedBuilding.id),
        api.getRLStatus(selectedBuilding.id),
        api.listApprovals(selectedBuilding.id),
      ]);
      setHistory(hist);
      setMode(settings.active_controller_mode);
      setHorizon(settings.mpc_horizon_hours);
      setActiveRun(hist.runs[0] ?? null);
      setRlStatus(rl);
      setApprovals(appList);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load HVAC optimization.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadOptimization();
  }, [loadOptimization]);

  const handleRun = async (chosenMode: ControllerMode) => {
    if (!selectedBuilding) return;
    setRunning(true);
    setError(null);
    try {
      const run = await api.runOptimization(
        selectedBuilding.id,
        chosenMode,
        horizon,
        true
      );
      setMode(chosenMode);
      setActiveRun(run);
      const appList = await api.listApprovals(selectedBuilding.id);
      setHistory((prev) =>
        prev
          ? {
              ...prev,
              runs: [run, ...prev.runs.filter((r) => r.id !== run.id)].slice(0, 15),
            }
          : {
              building_id: selectedBuilding.id,
              runs: [run],
              control_actions: [],
            }
      );
      setApprovals(appList);
      if (run.fallback_triggered) {
        toast.warning(
          `${chosenMode} Safety Fallback`,
          run.fallback_reason || 'Controller fell back safely to Rule-Based Control.'
        );
      } else {
        toast.success(
          `${run.actual_mode} Optimization Complete`,
          `Recommended setpoint ${run.recommended_setpoint_c.toFixed(1)} °C (${run.safety_status}).`
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Optimization failed.');
    } finally {
      setRunning(false);
    }
  };

  const handleTrainRL = async () => {
    if (!selectedBuilding) return;
    setTraining(true);
    setError(null);
    setEvalMessage(null);
    try {
      const status = await api.trainRL(selectedBuilding.id, timesteps, seed);
      setRlStatus(status);
      toast.success(
        'SAC Policy Trained',
        `Saved policy (${timesteps} steps) for ${selectedBuilding.name}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'RL training failed.');
    } finally {
      setTraining(false);
    }
  };

  const handleEvaluateRL = async () => {
    if (!selectedBuilding) return;
    setError(null);
    try {
      const evalRes = await api.evaluateRL(selectedBuilding.id, 2, seed + 50);
      setEvalMessage(
        `Evaluated over ${evalRes.episodes} episodes: mean reward ${evalRes.mean_reward.toFixed(
          2
        )} (±${evalRes.std_reward.toFixed(2)}), mean 24h energy ${
          evalRes.eval_mean_energy_kwh
        } kWh, comfort violations: ${evalRes.eval_comfort_violations}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'RL evaluation failed.');
    }
  };

  const handleApproval = async (
    id: number,
    action: 'approve' | 'override' | 'reject'
  ) => {
    setError(null);
    try {
      if (action === 'reject') {
        await api.rejectRequest(id, 'Rejected by facility operator.');
        toast.info('Action rejected', 'HVAC recommendation rejected.');
      } else if (action === 'override') {
        const val = Number(overrideInput[id]);
        if (Number.isNaN(val)) {
          setError('Enter a numeric setpoint (°C) for manual override.');
          return;
        }
        await api.approveRequest(id, val, 'Operator safety-bounded manual override.');
        toast.success('Override validated & applied', `Applied safety-bounded ${val.toFixed(1)} °C.`);
      } else {
        await api.approveRequest(id, undefined, 'Approved by facility operator.');
        toast.success('Recommendation approved', 'Recommended HVAC control action applied.');
      }
      if (selectedBuilding) {
        const [hist, appList] = await Promise.all([
          api.getOptimizationHistory(selectedBuilding.id, 15),
          api.listApprovals(selectedBuilding.id),
        ]);
        setHistory(hist);
        setApprovals(appList);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to process approval.');
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to run Rule-Based Control, MPC, Reinforcement Learning, or Hybrid optimization."
      />
    );
  }

  if (loading && !history) {
    return <LoadingState message="Loading AI optimization center..." />;
  }

  const latestAction = history?.control_actions[0];
  const pendingCount = approvals.filter((a) => a.status === 'pending').length;
  const trajData =
    activeRun?.trajectory.map((t) => ({
      time: formatShortTime(t.timestamp),
      rbcPowerKw: Number(t.rbc_power_kw.toFixed(1)),
      mpcPowerKw: Number(t.mpc_power_kw.toFixed(1)),
      rbcTemp: Number(t.rbc_indoor_temp_c.toFixed(2)),
      mpcTemp: Number(t.mpc_indoor_temp_c.toFixed(2)),
      mpcSetpoint: Number(t.mpc_setpoint_c.toFixed(1)),
    })) ?? [];

  return (
    <div>
      <PageHeader
        title="HVAC Optimization"
        description="AI Optimization Center combining Constrained MPC, Soft Actor-Critic (SAC) Reinforcement Learning, Deterministic Safety Shield, and Human Approval."
        actions={
          <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
            <select
              value={horizon}
              onChange={(e) => setHorizon(Number(e.target.value))}
              className="whitespace-nowrap rounded-md border border-border-subtle bg-bg-main px-2.5 py-1.5 text-xs font-medium"
            >
              <option value={6}>6h horizon</option>
              <option value={12}>12h horizon</option>
              <option value={24}>24h horizon</option>
            </select>
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRun('RBC')}
              className={`whitespace-nowrap rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                mode === 'RBC'
                  ? 'border-accent-primary bg-[#EEF4FA] text-accent-primary'
                  : 'border-border-subtle bg-bg-main text-text-primary hover:bg-bg-secondary'
              }`}
            >
              RBC
            </button>
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRun('MPC')}
              className={`whitespace-nowrap rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                mode === 'MPC'
                  ? 'border-accent-primary bg-[#EEF4FA] text-accent-primary'
                  : 'border-border-subtle bg-bg-main text-text-primary hover:bg-bg-secondary'
              }`}
            >
              MPC
            </button>
            <button
              type="button"
              disabled={running || !rlStatus?.is_trained}
              title={
                rlStatus?.is_trained
                  ? 'Run trained SAC RL policy'
                  : 'Train the SAC RL policy first before running standalone RL'
              }
              onClick={() => void handleRun('RL')}
              className={`whitespace-nowrap rounded-md border px-2.5 py-1.5 text-xs font-medium disabled:opacity-50 ${
                mode === 'RL'
                  ? 'border-accent-primary bg-[#EEF4FA] text-accent-primary'
                  : 'border-border-subtle bg-bg-main text-text-primary hover:bg-bg-secondary'
              }`}
            >
              RL (SAC)
            </button>
            <button
              type="button"
              disabled={running}
              onClick={() => void handleRun('HYBRID')}
              className="whitespace-nowrap rounded-md bg-accent-primary px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
            >
              {running ? 'Optimizing...' : 'Run Hybrid MPC + RL'}
            </button>
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadOptimization()} /> : null}

      {/* Section Tabs */}
      <div className="mb-6 flex flex-wrap gap-2 border-b border-border-subtle pb-3">
        <button
          type="button"
          onClick={() => setTab('center')}
          className={`rounded-md px-3.5 py-1.5 text-xs font-medium ${
            tab === 'center'
              ? 'bg-[#EEF4FA] text-accent-primary'
              : 'text-text-secondary hover:bg-bg-main'
          }`}
        >
          AI Optimization Center
        </button>
        <button
          type="button"
          onClick={() => setTab('rl')}
          className={`rounded-md px-3.5 py-1.5 text-xs font-medium ${
            tab === 'rl'
              ? 'bg-[#EEF4FA] text-accent-primary'
              : 'text-text-secondary hover:bg-bg-main'
          }`}
        >
          Reinforcement Learning Training ({rlStatus?.is_trained ? 'Trained' : 'Not Trained'})
        </button>
        <button
          type="button"
          onClick={() => setTab('approvals')}
          className={`rounded-md px-3.5 py-1.5 text-xs font-medium ${
            tab === 'approvals'
              ? 'bg-[#EEF4FA] text-accent-primary'
              : 'text-text-secondary hover:bg-bg-main'
          }`}
        >
          Human Approval Center ({pendingCount} Pending)
        </button>
      </div>

      {tab === 'center' ? (
        <>
          {activeRun ? (
            <>
              <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-y-0">
                <div className="p-4">
                  <p className="text-xs text-text-secondary">Active Controller</p>
                  <div className="mt-1.5">
                    <StatusBadge
                      tone={
                        activeRun.fallback_triggered
                          ? 'warning'
                          : activeRun.actual_mode === 'HYBRID' || activeRun.actual_mode === 'MPC'
                          ? 'primary'
                          : 'neutral'
                      }
                    >
                      {activeRun.actual_mode}
                    </StatusBadge>
                  </div>
                </div>

                <div className="p-4">
                  <p className="text-xs text-text-secondary">Current Setpoint</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums">
                    {activeRun.current_setpoint_c.toFixed(1)} °C
                  </p>
                </div>

                <div className="p-4">
                  <p className="text-xs text-text-secondary">Recommended Temperature</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-accent-primary">
                    {activeRun.recommended_setpoint_c.toFixed(1)} °C
                  </p>
                </div>

                <div className="p-4">
                  <p className="text-xs text-text-secondary">
                    Predicted Demand ({activeRun.horizon_hours}h)
                  </p>
                  <p className="mt-1 text-lg font-semibold tabular-nums">
                    {formatNumber(activeRun.predicted_energy_kwh, 1)} kWh
                  </p>
                </div>

                <div className="p-4">
                  <p className="text-xs text-text-secondary">Estimated Cost</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums">
                    {formatCurrency(activeRun.estimated_cost)}
                  </p>
                </div>

                <div className="p-4">
                  <p className="text-xs text-text-secondary">Safety Check</p>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    <StatusBadge
                      tone={activeRun.comfort_constraint_ok ? 'success' : 'warning'}
                    >
                      Comfort {activeRun.comfort_constraint_ok ? 'OK' : 'Alert'}
                    </StatusBadge>
                    <StatusBadge
                      tone={activeRun.ventilation_constraint_ok ? 'success' : 'warning'}
                    >
                      Ventilation {activeRun.ventilation_constraint_ok ? 'OK' : 'Low'}
                    </StatusBadge>
                  </div>
                </div>
              </div>

              <SectionCard
                title="Controller Decision & Reasoning"
                subtitle={`Solver: ${activeRun.solver_status}${
                  latestAction ? ` · Ventilation: ${latestAction.ventilation_pct}%` : ''
                }`}
                className="mb-6"
              >
                <p className="text-sm leading-relaxed text-text-primary">
                  {activeRun.explanation}
                </p>
                <div className="mt-4 grid grid-cols-1 gap-4 border-t border-border-subtle pt-4 text-xs sm:grid-cols-3">
                  <div>
                    <span className="text-text-secondary">Energy Savings vs RBC: </span>
                    <strong className="text-accent-success">
                      {formatNumber(activeRun.estimated_savings_kwh, 1)} kWh
                    </strong>
                  </div>
                  <div>
                    <span className="text-text-secondary">Cost Savings vs RBC: </span>
                    <strong className="text-accent-success">
                      {formatCurrency(activeRun.estimated_savings_cost)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-text-secondary">Avoided CO₂ Emissions: </span>
                    <strong className="text-accent-success">
                      {formatNumber(activeRun.estimated_co2_saved_kg, 1)} kg CO₂e
                    </strong>
                  </div>
                </div>
              </SectionCard>

              <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
                <SectionCard
                  title="Planned Power Trajectory: AI vs RBC"
                  subtitle="Hourly electrical demand (kW) across rolling horizon"
                >
                  <div className="h-64 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart
                        data={trajData}
                        margin={{ top: 8, right: 16, left: 4, bottom: 20 }}
                      >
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
                          dataKey="rbcPowerKw"
                          name="Rule-Based (RBC) Power (kW)"
                          stroke="#667085"
                          strokeWidth={1.5}
                          strokeDasharray="4 4"
                          dot={false}
                        />
                        <Line
                          isAnimationActive={false}
                          type="monotone"
                          dataKey="mpcPowerKw"
                          name="AI Controller Power (kW)"
                          stroke="#315E91"
                          strokeWidth={2}
                          dot={{ r: 2 }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </SectionCard>

                <SectionCard
                  title="Projected Indoor Temperature & Setpoints"
                  subtitle={`Comfort band: ${selectedBuilding.comfort_temp_min_c}–${selectedBuilding.comfort_temp_max_c} °C`}
                >
                  <div className="h-64 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart
                        data={trajData}
                        margin={{ top: 8, right: 16, left: 4, bottom: 20 }}
                      >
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
                          name="RBC Temp (°C)"
                          stroke="#667085"
                          strokeWidth={1.5}
                          strokeDasharray="4 4"
                          dot={false}
                        />
                        <Line
                          isAnimationActive={false}
                          type="monotone"
                          dataKey="mpcTemp"
                          name="AI Temp (°C)"
                          stroke="#315E91"
                          strokeWidth={2}
                          dot={{ r: 2 }}
                        />
                        <Line
                          isAnimationActive={false}
                          type="monotone"
                          dataKey="mpcSetpoint"
                          name="Recommended Setpoint (°C)"
                          stroke="#32856A"
                          strokeWidth={1.5}
                          dot={false}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </SectionCard>
              </div>
            </>
          ) : (
            <EmptyState
              title="No optimization runs found"
              description="Run RBC, MPC, or Hybrid MPC + RL optimization above."
            />
          )}

          <SectionCard
            title="Controller Decision History"
            subtitle="Every control proposal, final applied setpoint after safety validation, and timestamp"
            className="mb-6"
          >
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border-subtle text-text-secondary">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Timestamp (UTC)</th>
                    <th className="py-2 pr-3 font-medium">Controller</th>
                    <th className="py-2 pr-3 font-medium">Recommended Temp</th>
                    <th className="py-2 pr-3 font-medium">Ventilation</th>
                    <th className="py-2 pr-3 font-medium">Safety Check</th>
                    <th className="py-2 font-medium">Reasoning</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {(history?.control_actions ?? []).map((act) => (
                    <tr key={act.id}>
                      <td className="py-2.5 pr-3 tabular-nums whitespace-nowrap">
                        {formatDateTime(act.created_at)}
                      </td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge
                          tone={
                            act.controller_type === 'HYBRID' || act.controller_type === 'MPC'
                              ? 'primary'
                              : 'neutral'
                          }
                        >
                          {act.controller_type}
                        </StatusBadge>
                      </td>
                      <td className="py-2.5 pr-3 font-medium tabular-nums">
                        {act.applied_setpoint_c.toFixed(1)} °C
                      </td>
                      <td className="py-2.5 pr-3 tabular-nums">{act.ventilation_pct}%</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge
                          tone={act.safety_status === 'PASSED' || act.safety_status === 'PERMITTED' ? 'success' : 'warning'}
                        >
                          {act.safety_status}
                        </StatusBadge>
                      </td>
                      <td className="py-2.5 text-text-secondary">{act.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </SectionCard>

          <SectionCard
            title="Hybrid Control & Safety Architecture"
            subtitle="Flow from forecasts and occupancy surges through Hybrid MPC + RL and the independent Safety Shield"
          >
            <SystemArchitectureDiagram activeMode={mode} />
          </SectionCard>
        </>
      ) : null}

      {tab === 'rl' ? (
        <div className="space-y-6">
          <SectionCard
            title="Soft Actor-Critic (SAC) Reinforcement Learning Pipeline"
            subtitle="Trains a continuous control policy in BuildingHVACGymEnv (Gymnasium + Stable-Baselines3) with fixed random seed"
            rightSlot={
              <StatusBadge tone={rlStatus?.is_trained ? 'success' : 'warning'}>
                {rlStatus?.is_trained ? 'Policy Trained' : 'Not Yet Trained'}
              </StatusBadge>
            }
          >
            <div className="mb-4 flex flex-wrap items-end gap-4 text-xs">
              <div>
                <label className="block font-medium text-text-secondary">
                  Training Timesteps
                </label>
                <input
                  type="number"
                  min={500}
                  max={50000}
                  step={500}
                  value={timesteps}
                  onChange={(e) => setTimesteps(Number(e.target.value))}
                  className="mt-1 rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block font-medium text-text-secondary">
                  Fixed Random Seed
                </label>
                <input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value))}
                  className="mt-1 rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                />
              </div>
              <button
                type="button"
                disabled={training}
                onClick={() => void handleTrainRL()}
                className="rounded-md bg-accent-primary px-4 py-2 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
              >
                {training ? 'Training SAC Policy...' : 'Train SAC Policy'}
              </button>
              <button
                type="button"
                disabled={training || !rlStatus?.is_trained}
                onClick={() => void handleEvaluateRL()}
                className="rounded-md border border-border-subtle bg-bg-main px-4 py-2 text-xs font-medium text-text-primary hover:bg-bg-secondary disabled:opacity-50"
              >
                Evaluate Policy
              </button>
            </div>

            {evalMessage ? (
              <div className="mb-4 rounded border border-[#C1E0D4] bg-[#EDF7F3] px-3.5 py-2 text-xs text-[#32856A]">
                {evalMessage}
              </div>
            ) : null}

            <div className="grid grid-cols-2 gap-4 border-t border-border-subtle pt-4 text-xs sm:grid-cols-4">
              <div>
                <p className="text-text-secondary">Dependencies</p>
                <p className="mt-0.5 font-semibold text-text-primary">
                  {rlStatus?.dependencies_available
                    ? 'Gymnasium + SB3 Ready'
                    : 'Not Installed'}
                </p>
              </div>
              <div>
                <p className="text-text-secondary">Evaluation Mean Reward</p>
                <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
                  {rlStatus?.mean_reward !== null && rlStatus?.mean_reward !== undefined
                    ? `${rlStatus.mean_reward.toFixed(2)} (±${(
                        rlStatus.std_reward ?? 0
                      ).toFixed(2)})`
                    : 'Not evaluated'}
                </p>
              </div>
              <div>
                <p className="text-text-secondary">Eval 24h Energy</p>
                <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
                  {rlStatus?.eval_mean_energy_kwh
                    ? `${rlStatus.eval_mean_energy_kwh.toFixed(1)} kWh`
                    : '—'}
                </p>
              </div>
              <div>
                <p className="text-text-secondary">Comfort Violations</p>
                <p className="mt-0.5 font-semibold tabular-nums text-text-primary">
                  {rlStatus?.eval_comfort_violations ?? '—'}
                </p>
              </div>
            </div>
          </SectionCard>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <SectionCard
              title="SAC Training Episodic Reward History"
              subtitle="Recorded episode returns during training (never fabricated)"
            >
              {rlStatus && rlStatus.reward_history.length > 0 ? (
                <div className="h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart
                      data={rlStatus.reward_history}
                      margin={{ top: 8, right: 16, left: 4, bottom: 20 }}
                    >
                      <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                      <XAxis
                        dataKey="episode"
                        tick={{ fontSize: 11, fill: '#667085' }}
                        label={{ value: 'Training Episode', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                      />
                      <YAxis
                        tick={{ fontSize: 11, fill: '#667085' }}
                        label={{ value: 'Episode Reward', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                      />
                      <Tooltip />
                      <Line
                        isAnimationActive={false}
                        type="monotone"
                        dataKey="reward"
                        name="Episode Reward"
                        stroke="#315E91"
                        strokeWidth={2}
                        dot={{ r: 2 }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState
                  title="RL policy not trained yet"
                  description="Click Train SAC Policy above to train and save an adaptive policy for this building. Constrained MPC remains active in the meantime."
                />
              )}
            </SectionCard>

            <SectionCard
              title="Training & Checkpoint Log"
              subtitle="Saved model path and reproducible experiment summary"
            >
              <pre className="whitespace-pre-wrap rounded border border-border-subtle bg-bg-secondary p-3.5 text-xs text-text-primary">
                {rlStatus?.training_log ||
                  'No SAC training log recorded yet for this building.'}
              </pre>
              {rlStatus?.model_path ? (
                <p className="mt-2 text-[11px] text-text-secondary">
                  Saved checkpoint: <code>{rlStatus.model_path}</code>
                </p>
              ) : null}
            </SectionCard>
          </div>
        </div>
      ) : null}

      {tab === 'approvals' ? (
        <SectionCard
          title="Human-in-the-Loop Control Approval Center"
          subtitle="Review significant HVAC adjustments or pre-conditioning schedules. Even manual overrides pass through the Deterministic Safety Shield."
        >
          {approvals.length === 0 ? (
            <EmptyState
              title="No control approval requests"
              description="Enable Require Human Approval in Settings or run Pre-Conditioning in manual approval mode to queue recommendations here."
            />
          ) : (
            <div className="divide-y divide-border-subtle">
              {approvals.map((req) => (
                <div key={req.id} className="py-4 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-text-primary">
                        {req.proposed_by_controller} · Proposed{' '}
                        {req.proposed_setpoint_c.toFixed(1)} °C
                      </span>
                      <StatusBadge
                        tone={
                          req.status === 'pending'
                            ? 'warning'
                            : req.status === 'rejected'
                            ? 'danger'
                            : 'success'
                        }
                      >
                        {req.status}
                      </StatusBadge>
                      <StatusBadge tone="primary">
                        Safety Shield: {req.safety_decision}
                      </StatusBadge>
                    </div>
                    <span className="text-xs text-text-secondary">
                      {formatDateTime(req.created_at)}
                    </span>
                  </div>

                  <p className="mt-1.5 text-xs text-text-secondary">
                    {req.explanation}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-6 text-xs text-text-secondary">
                    <span>
                      Current: <strong className="text-text-primary">{req.current_setpoint_c.toFixed(1)} °C</strong>
                    </span>
                    <span>
                      Energy Impact:{' '}
                      <strong className="text-accent-success">
                        {req.predicted_energy_impact_kwh.toFixed(1)} kWh
                      </strong>
                    </span>
                    <span>
                      Cost Impact:{' '}
                      <strong className="text-accent-success">
                        {formatCurrency(req.predicted_cost_impact)}
                      </strong>
                    </span>
                    <span>Comfort: {req.comfort_impact_notes}</span>
                  </div>

                  {req.status === 'pending' ? (
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void handleApproval(req.id, 'approve')}
                        className="rounded-md bg-accent-success px-3 py-1.5 text-xs font-medium text-white hover:opacity-90"
                      >
                        Approve
                      </button>
                      <input
                        type="number"
                        step="0.5"
                        placeholder="Override °C"
                        value={overrideInput[req.id] ?? ''}
                        onChange={(e) =>
                          setOverrideInput({
                            ...overrideInput,
                            [req.id]: e.target.value,
                          })
                        }
                        className="w-28 rounded-md border border-border-subtle px-2.5 py-1 text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => void handleApproval(req.id, 'override')}
                        className="rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary"
                      >
                        Apply Safe Override
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleApproval(req.id, 'reject')}
                        className="rounded-md border border-[#F2C3C0] bg-bg-main px-3 py-1.5 text-xs font-medium text-[#B42318] hover:bg-[#FEF2F2]"
                      >
                        Reject
                      </button>
                    </div>
                  ) : (
                    <p className="mt-2 text-xs text-text-secondary">
                      Reviewed by {req.reviewer_email || 'operator'}
                      {req.override_setpoint_c !== null
                        ? ` · Applied safe override setpoint: ${req.override_setpoint_c.toFixed(
                            1
                          )} °C`
                        : ''}
                      {req.decision_notes ? ` · ${req.decision_notes}` : ''}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      ) : null}
    </div>
  );
}
