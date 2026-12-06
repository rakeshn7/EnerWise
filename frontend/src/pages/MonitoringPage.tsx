import { useCallback, useEffect, useRef, useState } from 'react';
import { Play, Square, StepForward } from 'lucide-react';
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
} from '../components/UI';
import { useBuildingContext } from '../hooks/useBuildingContext';
import { api } from '../services/api';
import type { MonitoringCurrent, SensorReading } from '../types/api';
import {
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatShortTime,
} from '../utils/formatters';

export function MonitoringPage() {
  const { selectedBuilding } = useBuildingContext();
  const [current, setCurrent] = useState<MonitoringCurrent | null>(null);
  const [history, setHistory] = useState<SensorReading[]>([]);
  const [speed, setSpeed] = useState<number>(1);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tickInFlightRef = useRef(false);

  const loadMonitoring = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [currRes, histRes] = await Promise.all([
        api.getMonitoringCurrent(selectedBuilding.id),
        api.getMonitoringHistory(selectedBuilding.id, 24),
      ]);
      setCurrent(currRes);
      setHistory(histRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load sensor readings.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadMonitoring();
  }, [loadMonitoring]);

  // Auto-advance polling when simulation session status is running
  useEffect(() => {
    if (!selectedBuilding || current?.simulation_status !== 'running') return;
    const intervalMs = Math.max(2000, Math.round(6000 / speed));
    const timer = window.setInterval(() => {
      if (tickInFlightRef.current) return;
      tickInFlightRef.current = true;
      void api
        .startSimulation(selectedBuilding.id, speed, 1)
        .then(() => loadMonitoring())
        .catch(() => undefined)
        .finally(() => {
          tickInFlightRef.current = false;
        });
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [selectedBuilding, current?.simulation_status, speed, loadMonitoring]);

  const handleStart = async (steps = 1) => {
    if (!selectedBuilding) return;
    setBusy(true);
    setError(null);
    try {
      await api.startSimulation(selectedBuilding.id, speed, steps);
      await loadMonitoring();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to advance simulation.');
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    if (!selectedBuilding) return;
    setBusy(true);
    setError(null);
    try {
      await api.stopSimulation(selectedBuilding.id);
      await loadMonitoring();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to stop simulation.');
    } finally {
      setBusy(false);
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to inspect live or simulated sensor telemetry."
      />
    );
  }

  if (loading && !current) {
    return <LoadingState message="Loading live sensor readings..." />;
  }

  const r = current?.current_reading;

  return (
    <div>
      <PageHeader
        title="Live Monitoring"
        description="Inspect current indoor conditions, HVAC operating status, occupancy, and simulated sensor telemetry."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-text-secondary">Speed</label>
            <select
              value={speed}
              onChange={(e) => setSpeed(Number(e.target.value))}
              className="rounded-md border border-border-subtle bg-bg-main px-2.5 py-1.5 text-xs font-medium"
            >
              <option value={1}>1x</option>
              <option value={2}>2x</option>
              <option value={5}>5x</option>
              <option value={10}>10x</option>
            </select>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStart(1)}
              className="inline-flex items-center gap-1.5 rounded-md bg-accent-primary px-3 py-1.5 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
            >
              <Play className="h-3.5 w-3.5" />
              <span>Start / Step +1h</span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStart(6)}
              className="inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary disabled:opacity-60"
            >
              <StepForward className="h-3.5 w-3.5" />
              <span>Advance +6h</span>
            </button>
            <button
              type="button"
              disabled={busy || current?.simulation_status !== 'running'}
              onClick={() => void handleStop()}
              className="inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              <span>Stop</span>
            </button>
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadMonitoring()} /> : null}

      {current ? (
        <div className="mb-6 flex flex-wrap items-center justify-between gap-2 rounded-md border border-border-subtle bg-bg-main px-4 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <StatusBadge tone="neutral">{current.data_source_label}</StatusBadge>
            <StatusBadge
              tone={current.simulation_status === 'running' ? 'success' : 'neutral'}
            >
              Simulation: {current.simulation_status}
            </StatusBadge>
            {current.latest_event_label ? (
              <span className="text-text-secondary">
                Schedule context:{' '}
                <strong className="font-medium text-text-primary">
                  {current.latest_event_label}
                </strong>
              </span>
            ) : null}
          </div>
          {r ? (
            <span className="text-text-secondary">
              Latest timestamp: {formatDateTime(r.recorded_at)}
            </span>
          ) : null}
        </div>
      ) : null}

      {r ? (
        <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-4 lg:grid-cols-7 lg:divide-x lg:divide-y-0">
          <div className="p-4">
            <p className="text-xs text-text-secondary">Indoor Temp</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatNumber(r.indoor_temp_c, 1)} °C
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Outdoor Temp</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatNumber(r.outdoor_temp_c, 1)} °C
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Humidity</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatNumber(r.humidity_pct, 0)}%
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Occupancy</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {r.occupancy_count.toLocaleString()}
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Total Power</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-accent-primary">
              {formatNumber(r.total_power_kw, 1)} kW
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">HVAC Status</p>
            <p className="mt-1 text-sm font-semibold capitalize">
              {r.hvac_status.replace('_', ' ')} ({r.hvac_setpoint_c.toFixed(1)} °C)
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Current Tariff</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatCurrency(r.tariff_per_kwh)}/kWh
            </p>
          </div>
        </div>
      ) : null}

      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Recent Temperature & Power Telemetry"
          subtitle="Simulated building thermal response over the last 24 readings"
        >
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={history.map((h) => ({
                  time: formatShortTime(h.recorded_at),
                  indoorTemp: Number(h.indoor_temp_c.toFixed(1)),
                  setpoint: Number(h.hvac_setpoint_c.toFixed(1)),
                  powerKw: Number(h.total_power_kw.toFixed(1)),
                }))}
                margin={{ top: 8, right: 16, left: 4, bottom: 8 }}
              >
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#667085' }} />
                <YAxis
                  yAxisId="temp"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Temp (°C)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <YAxis
                  yAxisId="kw"
                  orientation="right"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Power (kW)', angle: 90, position: 'insideRight', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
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
                  dataKey="setpoint"
                  name="HVAC Setpoint (°C)"
                  stroke="#32856A"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                />
                <Line
                  isAnimationActive={false}
                  yAxisId="kw"
                  type="monotone"
                  dataKey="powerKw"
                  name="Total Power (kW)"
                  stroke="#202B3C"
                  strokeWidth={1.5}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="Zone-Level Telemetry Snapshot"
          subtitle="Simulated distribution across building thermal zones"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border-subtle text-text-secondary">
                <tr>
                  <th className="py-2 pr-3 font-medium">Zone</th>
                  <th className="py-2 pr-3 font-medium">Temp (°C)</th>
                  <th className="py-2 pr-3 font-medium">Occupants</th>
                  <th className="py-2 pr-3 font-medium">Ventilation</th>
                  <th className="py-2 font-medium">HVAC Load</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {(current?.zone_breakdown ?? []).map((z) => (
                  <tr key={z.zone_code}>
                    <td className="py-2.5 pr-3 font-medium text-text-primary">
                      {z.zone_name}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {z.indoor_temp_c.toFixed(1)} °C
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {z.occupancy_count.toLocaleString()}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">{z.ventilation_pct}%</td>
                    <td className="py-2.5 tabular-nums">{z.hvac_power_kw.toFixed(1)} kW</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>
      </div>

      <SectionCard
        title="Recent Sensor Readings Log"
        subtitle="Timestamped telemetry stored in the relational time-series database (Simulated)"
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border-subtle text-text-secondary">
              <tr>
                <th className="py-2 pr-3 font-medium">Timestamp (UTC)</th>
                <th className="py-2 pr-3 font-medium">Indoor</th>
                <th className="py-2 pr-3 font-medium">Outdoor</th>
                <th className="py-2 pr-3 font-medium">Humidity</th>
                <th className="py-2 pr-3 font-medium">Occupancy</th>
                <th className="py-2 pr-3 font-medium">Setpoint</th>
                <th className="py-2 pr-3 font-medium">Power</th>
                <th className="py-2 pr-3 font-medium">Tariff</th>
                <th className="py-2 font-medium">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {[...history].reverse().slice(0, 12).map((row) => (
                <tr key={row.id}>
                  <td className="py-2 pr-3 tabular-nums">{formatDateTime(row.recorded_at)}</td>
                  <td className="py-2 pr-3 tabular-nums">{row.indoor_temp_c.toFixed(1)} °C</td>
                  <td className="py-2 pr-3 tabular-nums">{row.outdoor_temp_c.toFixed(1)} °C</td>
                  <td className="py-2 pr-3 tabular-nums">{row.humidity_pct.toFixed(0)}%</td>
                  <td className="py-2 pr-3 tabular-nums">{row.occupancy_count}</td>
                  <td className="py-2 pr-3 tabular-nums">{row.hvac_setpoint_c.toFixed(1)} °C</td>
                  <td className="py-2 pr-3 tabular-nums font-medium">
                    {row.total_power_kw.toFixed(1)} kW
                  </td>
                  <td className="py-2 pr-3 tabular-nums">${row.tariff_per_kwh.toFixed(2)}</td>
                  <td className="py-2">
                    <StatusBadge tone="neutral">
                      {row.is_simulated ? 'Simulated' : 'Sensor'}
                    </StatusBadge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SectionCard>
    </div>
  );
}
