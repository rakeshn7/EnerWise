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
  AnalyticsSeries,
  AnalyticsSummary,
  ForecastBatch,
  OptimizationHistory,
  SensorReading,
  SystemAlert,
} from '../types/api';
import {
  formatBuildingType,
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatShortTime,
} from '../utils/formatters';

export function DashboardPage() {
  const { selectedBuilding } = useBuildingContext();
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [series, setSeries] = useState<AnalyticsSeries | null>(null);
  const [sensors, setSensors] = useState<SensorReading[]>([]);
  const [forecast, setForecast] = useState<ForecastBatch | null>(null);
  const [optHistory, setOptHistory] = useState<OptimizationHistory | null>(null);
  const [alerts, setAlerts] = useState<SystemAlert[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [sumRes, seriesRes, sensorRes, optRes, alertRes] = await Promise.all([
        api.getAnalyticsSummary(selectedBuilding.id, 24),
        api.getEnergyAnalytics(selectedBuilding.id, { limit: 24 }),
        api.getMonitoringHistory(selectedBuilding.id, 24),
        api.getOptimizationHistory(selectedBuilding.id, 5),
        api.getAlerts(selectedBuilding.id, true),
      ]);
      setSummary(sumRes);
      setSeries(seriesRes);
      setSensors(sensorRes);
      setOptHistory(optRes);
      setAlerts(alertRes.slice(0, 4));
      try {
        const fcRes = await api.getLatestForecast(selectedBuilding.id);
        setForecast(fcRes);
      } catch {
        setForecast(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load dashboard data.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Add an Airport or Hotel environment on the Buildings page to view operational metrics."
      />
    );
  }

  if (loading && !summary) {
    return <LoadingState message="Loading facility overview..." />;
  }

  const combinedDemandData = [
    ...(series?.hourly_points.slice(-12).map((p) => ({
      time: formatShortTime(p.recorded_at),
      actualKw: Number(p.power_kw.toFixed(1)),
      rbcBaselineKw: Number(p.baseline_rbc_energy_kwh.toFixed(1)),
      predictedKw: null as number | null,
      costUsd: Number(p.energy_cost.toFixed(2)),
    })) ?? []),
    ...(forecast?.points.slice(0, 6).map((f) => ({
      time: formatShortTime(f.target_timestamp),
      actualKw: f.actual_kw !== null ? Number(f.actual_kw.toFixed(1)) : null,
      rbcBaselineKw: null as number | null,
      predictedKw: Number(f.predicted_kw.toFixed(1)),
      costUsd: null as number | null,
    })) ?? []),
  ];

  const envChartData = sensors.slice(-18).map((s) => ({
    time: formatShortTime(s.recorded_at),
    indoorTemp: Number(s.indoor_temp_c.toFixed(1)),
    outdoorTemp: Number(s.outdoor_temp_c.toFixed(1)),
    humidity: Number(s.humidity_pct.toFixed(0)),
    occupancy: s.occupancy_count,
  }));

  const latestAction = optHistory?.control_actions[0];
  const latestRun = optHistory?.runs[0];

  return (
    <div>
      <PageHeader
        title="Facility Energy Overview"
        description={`Real-time operational summary for ${selectedBuilding.name} (${formatBuildingType(
          selectedBuilding.building_type
        )}, ${selectedBuilding.location}).`}
        actions={
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary"
          >
            Refresh data
          </button>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadDashboard()} /> : null}

      {/* Top 5 Summary Metrics Strip */}
      {summary ? (
        <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-3 lg:grid-cols-5 lg:divide-x lg:divide-y-0">
          <div className="p-4">
            <p className="text-xs font-medium text-text-secondary">
              Current Energy Consumption
            </p>
            <p className="mt-1.5 text-2xl font-semibold tabular-nums text-text-primary">
              {formatNumber(summary.current_power_kw, 1)}{' '}
              <span className="text-xs font-normal text-text-secondary">kW</span>
            </p>
            <p className="mt-1 text-[11px] text-text-secondary">
              Peak (24h): {formatNumber(summary.peak_demand_kw, 1)} kW
            </p>
          </div>

          <div className="p-4">
            <p className="text-xs font-medium text-text-secondary">
              Predicted Energy Demand
            </p>
            <p className="mt-1.5 text-2xl font-semibold tabular-nums text-accent-primary">
              {formatNumber(summary.predicted_next_hour_kw, 1)}{' '}
              <span className="text-xs font-normal text-text-secondary">kW</span>
            </p>
            <p className="mt-1 text-[11px] text-text-secondary">
              Next-hour forecast
            </p>
          </div>

          <div className="p-4">
            <p className="text-xs font-medium text-text-secondary">
              Estimated 24h Energy Cost
            </p>
            <p className="mt-1.5 text-2xl font-semibold tabular-nums text-text-primary">
              {formatCurrency(summary.total_cost)}
            </p>
            <p className="mt-1 text-[11px] text-accent-success">
              {summary.cost_savings >= 0
                ? `${formatCurrency(summary.cost_savings)} saved vs RBC`
                : 'Baseline active'}
            </p>
          </div>

          <div className="p-4">
            <p className="text-xs font-medium text-text-secondary">
              Estimated CO₂ Emissions (24h)
            </p>
            <p className="mt-1.5 text-2xl font-semibold tabular-nums text-text-primary">
              {formatNumber(summary.total_co2_kg, 0)}{' '}
              <span className="text-xs font-normal text-text-secondary">kg</span>
            </p>
            <p className="mt-1 text-[11px] text-text-secondary">
              Factor: {summary.grid_emission_factor} kg CO₂/kWh
            </p>
          </div>

          <div className="p-4">
            <p className="text-xs font-medium text-text-secondary">
              Current Occupancy
            </p>
            <p className="mt-1.5 text-2xl font-semibold tabular-nums text-text-primary">
              {summary.current_occupancy.toLocaleString()}{' '}
              <span className="text-xs font-normal text-text-secondary">people</span>
            </p>
            <p className="mt-1 text-[11px] text-text-secondary">
              Capacity: {selectedBuilding.capacity.toLocaleString()}
            </p>
          </div>
        </div>
      ) : null}

      {/* Compact System Status Row */}
      {summary ? (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-md border border-border-subtle bg-bg-main px-5 py-3.5 text-xs">
          <div className="flex flex-wrap items-center gap-6">
            <div>
              <span className="text-text-secondary">Active Building: </span>
              <span className="font-semibold text-text-primary">
                {summary.building_name}
              </span>
            </div>
            <div>
              <span className="text-text-secondary">HVAC Status: </span>
              <StatusBadge tone="primary">{summary.hvac_status.replace('_', ' ')}</StatusBadge>
            </div>
            <div>
              <span className="text-text-secondary">Controller Mode: </span>
              <StatusBadge
                tone={summary.active_controller_mode === 'MPC' ? 'primary' : 'neutral'}
              >
                {summary.active_controller_mode === 'MPC'
                  ? 'Model Predictive Control (MPC)'
                  : 'Rule-Based Control (RBC)'}
              </StatusBadge>
            </div>
            <div>
              <span className="text-text-secondary">Safety Check: </span>
              <StatusBadge
                tone={summary.safety_status === 'PASSED' ? 'success' : 'warning'}
              >
                {summary.safety_status}
              </StatusBadge>
            </div>
          </div>
          <span className="text-[11px] text-text-secondary">
            Data Source: Simulated Building Telemetry
          </span>
        </div>
      ) : null}

      {/* Main Charts */}
      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Energy Consumption & Predicted Demand"
          subtitle="Measured power (kW), Rule-Based baseline (kW), and upcoming demand forecast (kW)"
        >
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={combinedDemandData} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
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
                  dataKey="actualKw"
                  name="Actual Power (kW)"
                  stroke="#202B3C"
                  strokeWidth={2}
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  isAnimationActive={false}
                  type="monotone"
                  dataKey="rbcBaselineKw"
                  name="RBC Baseline (kW)"
                  stroke="#667085"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  isAnimationActive={false}
                  type="monotone"
                  dataKey="predictedKw"
                  name="Predicted Demand (kW)"
                  stroke="#315E91"
                  strokeWidth={2}
                  dot={{ r: 2 }}
                  connectNulls={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="Indoor Temperature, Outdoor Temperature & Humidity"
          subtitle={`Comfort target range: ${selectedBuilding.comfort_temp_min_c}–${selectedBuilding.comfort_temp_max_c} °C`}
        >
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={envChartData} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis
                  dataKey="time"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                />
                <YAxis
                  yAxisId="temp"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Temp (°C)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <YAxis
                  yAxisId="hum"
                  orientation="right"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Humidity (%)', angle: 90, position: 'insideRight', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                <Line
                  isAnimationActive={false}
                  yAxisId="temp"
                  type="monotone"
                  dataKey="indoorTemp"
                  name="Indoor Temp (°C)"
                  stroke="#315E91"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  isAnimationActive={false}
                  yAxisId="temp"
                  type="monotone"
                  dataKey="outdoorTemp"
                  name="Outdoor Temp (°C)"
                  stroke="#667085"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                />
                <Line
                  isAnimationActive={false}
                  yAxisId="hum"
                  type="monotone"
                  dataKey="humidity"
                  name="Humidity (%)"
                  stroke="#32856A"
                  strokeWidth={1.5}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>
      </div>

      {/* Occupancy & Energy Cost Trend */}
      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Occupancy Trend"
          subtitle="Observed building occupant counts across operating hours"
        >
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={envChartData} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#667085' }} />
                <YAxis
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Occupants', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Line
                  isAnimationActive={false}
                  type="monotone"
                  dataKey="occupancy"
                  name="Occupancy (People)"
                  stroke="#315E91"
                  strokeWidth={2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="Hourly Energy Cost Trend"
          subtitle="Hourly electricity expenditure under time-of-use tariff (USD)"
        >
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={
                  series?.hourly_points.slice(-18).map((p) => ({
                    time: formatShortTime(p.recorded_at),
                    cost: Number(p.energy_cost.toFixed(2)),
                    rbcCost: Number(p.baseline_rbc_cost.toFixed(2)),
                  })) ?? []
                }
                margin={{ top: 8, right: 16, left: 4, bottom: 8 }}
              >
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#667085' }} />
                <YAxis
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Cost (USD)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Line
                  isAnimationActive={false}
                  type="monotone"
                  dataKey="cost"
                  name="Active Cost ($)"
                  stroke="#32856A"
                  strokeWidth={2}
                  dot={false}
                />
                <Line
                  isAnimationActive={false}
                  type="monotone"
                  dataKey="rbcCost"
                  name="RBC Baseline Cost ($)"
                  stroke="#667085"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>
      </div>

      {/* Recommendations, Alerts, and Control Architecture */}
      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Recent Optimization Recommendations"
          subtitle="Latest HVAC setpoint decisions and verified energy impact"
        >
          {latestAction ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border-subtle bg-bg-secondary px-3.5 py-2.5 text-xs">
                <div>
                  <span className="text-text-secondary">Recommended Temperature: </span>
                  <span className="font-semibold text-text-primary">
                    {latestAction.recommended_setpoint_c.toFixed(1)} °C
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge tone="primary">{latestAction.controller_type}</StatusBadge>
                  <StatusBadge
                    tone={latestAction.safety_status === 'PASSED' ? 'success' : 'warning'}
                  >
                    Safety Check: {latestAction.safety_status}
                  </StatusBadge>
                </div>
              </div>
              <p className="text-xs leading-relaxed text-text-secondary">
                {latestAction.reason}
              </p>
              {latestRun ? (
                <div className="grid grid-cols-3 gap-2 border-t border-border-subtle pt-3 text-xs">
                  <div>
                    <p className="text-text-secondary">Horizon</p>
                    <p className="font-medium text-text-primary">
                      {latestRun.horizon_hours} hours
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Energy Savings</p>
                    <p className="font-medium text-accent-success">
                      {formatNumber(latestRun.estimated_savings_kwh, 1)} kWh
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Cost Savings</p>
                    <p className="font-medium text-accent-success">
                      {formatCurrency(latestRun.estimated_savings_cost)}
                    </p>
                  </div>
                </div>
              ) : null}
            </div>
          ) : (
            <EmptyState
              title="No optimization actions recorded yet"
              description="Run an RBC or MPC optimization cycle from HVAC Optimization."
            />
          )}
        </SectionCard>

        <SectionCard
          title="Latest System Alerts"
          subtitle="Operational, comfort, ventilation, and demand notifications"
        >
          {alerts.length === 0 ? (
            <EmptyState
              title="No active alerts"
              description="All comfort and ventilation checks are operating within configured thresholds."
            />
          ) : (
            <ul className="divide-y divide-border-subtle">
              {alerts.map((alert) => (
                <li key={alert.id} className="py-2.5 first:pt-0 last:pb-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-text-primary">
                      {alert.title}
                    </span>
                    <StatusBadge
                      tone={
                        alert.severity === 'critical'
                          ? 'danger'
                          : alert.severity === 'warning'
                          ? 'warning'
                          : 'neutral'
                      }
                    >
                      {alert.is_resolved ? 'Resolved' : alert.severity}
                    </StatusBadge>
                  </div>
                  <p className="mt-1 text-xs text-text-secondary">{alert.message}</p>
                  <p className="mt-1 text-[11px] text-text-secondary">
                    {formatDateTime(alert.created_at)}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
      </div>

      <SectionCard
        title="Optimization & Safety Control Flow"
        subtitle="How sensor telemetry, demand forecasts, controllers, and safety checks connect"
      >
        <SystemArchitectureDiagram activeMode={summary?.active_controller_mode} />
      </SectionCard>
    </div>
  );
}
