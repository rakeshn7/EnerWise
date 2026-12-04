import { useCallback, useEffect, useState } from 'react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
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
import type { ForecastBatch, SensorReading } from '../types/api';
import { formatDateTime, formatNumber, formatShortTime } from '../utils/formatters';

export function ForecastPage() {
  const { selectedBuilding } = useBuildingContext();
  const [horizon, setHorizon] = useState<6 | 12 | 24>(12);
  const [forecast, setForecast] = useState<ForecastBatch | null>(null);
  const [history, setHistory] = useState<SensorReading[]>([]);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadForecastData = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const hist = await api.getMonitoringHistory(selectedBuilding.id, 24);
      setHistory(hist);
      try {
        const fc = await api.getLatestForecast(selectedBuilding.id);
        setForecast(fc);
      } catch {
        setForecast(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load forecast data.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadForecastData();
  }, [loadForecastData]);

  const handleGenerate = async () => {
    if (!selectedBuilding) return;
    setGenerating(true);
    setError(null);
    try {
      const generated = await api.generateForecast(selectedBuilding.id, horizon);
      setForecast(generated);
      toast.success('Demand forecast updated', `Generated ${horizon}h predicted energy demand curve.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate demand forecast.');
    } finally {
      setGenerating(false);
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to forecast electricity demand."
      />
    );
  }

  if (loading && !forecast && history.length === 0) {
    return <LoadingState message="Loading energy demand forecasts..." />;
  }

  const chartData = [
    ...history.slice(-12).map((h) => ({
      time: formatShortTime(h.recorded_at),
      historicalKw: Number(h.total_power_kw.toFixed(1)),
      predictedKw: null as number | null,
      rangeKw: null as [number, number] | null,
    })),
    ...(forecast?.points.map((p) => ({
      time: formatShortTime(p.target_timestamp),
      historicalKw: p.actual_kw !== null ? Number(p.actual_kw.toFixed(1)) : null,
      predictedKw: Number(p.predicted_kw.toFixed(1)),
      rangeKw: [Number(p.lower_bound_kw.toFixed(1)), Number(p.upper_bound_kw.toFixed(1))] as [
        number,
        number,
      ],
    })) ?? []),
  ];

  return (
    <div>
      <PageHeader
        title="Energy Forecast"
        description="Predict upcoming building electricity demand using weather, occupancy schedules, tariffs, and historical power patterns."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={horizon}
              onChange={(e) => setHorizon(Number(e.target.value) as 6 | 12 | 24)}
              className="rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium"
            >
              <option value={6}>6-hour horizon</option>
              <option value={12}>12-hour horizon</option>
              <option value={24}>24-hour horizon</option>
            </select>
            <button
              type="button"
              disabled={generating}
              onClick={() => void handleGenerate()}
              className="rounded-md bg-accent-primary px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
            >
              {generating ? 'Forecasting...' : 'Generate forecast'}
            </button>
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadForecastData()} /> : null}

      {forecast ? (
        <>
          <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-4 lg:divide-x lg:divide-y-0">
            <div className="p-4">
              <p className="text-xs text-text-secondary">Forecast Horizon</p>
              <p className="mt-1 text-lg font-semibold tabular-nums">
                {forecast.horizon_hours} hours
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Model Engine</p>
              <p className="mt-1 text-sm font-semibold">
                {forecast.model_name === 'lightgbm_regressor'
                  ? 'LightGBM Regressor'
                  : forecast.model_name === 'hist_gradient_boosting'
                  ? 'Gradient Boosting Regressor'
                  : 'Physics-Aware Fallback'}
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Validation MAE / RMSE</p>
              <p className="mt-1 text-lg font-semibold tabular-nums">
                {forecast.mae_kw !== null
                  ? `${formatNumber(forecast.mae_kw, 1)} / ${formatNumber(forecast.rmse_kw, 1)} kW`
                  : 'Pending actuals'}
              </p>
            </div>
            <div className="p-4">
              <p className="text-xs text-text-secondary">Validation MAPE</p>
              <p className="mt-1 text-lg font-semibold tabular-nums">
                {forecast.mape_pct !== null ? `${formatNumber(forecast.mape_pct, 2)}%` : 'N/A'}
              </p>
            </div>
          </div>

          <SectionCard
            title="Predicted Energy Demand vs Historical Consumption"
            subtitle="Solid dark line shows recent measured load; blue line and band show Predicted Energy Demand (kW)"
            rightSlot={
              <StatusBadge tone="primary">
                Generated {formatDateTime(forecast.generated_at)}
              </StatusBadge>
            }
            className="mb-6"
          >
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                  <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                  <XAxis
                    dataKey="time"
                    tick={{ fontSize: 11, fill: '#667085' }}
                    label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: '#667085' }}
                    label={{ value: 'Demand (kW)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                  />
                  <Tooltip />
                  <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                  <Area
                    isAnimationActive={false}
                    type="monotone"
                    dataKey="rangeKw"
                    name="Expected Interval (kW)"
                    stroke="none"
                    fill="#315E91"
                    fillOpacity={0.14}
                  />
                  <Line
                    isAnimationActive={false}
                    type="monotone"
                    dataKey="historicalKw"
                    name="Measured Load (kW)"
                    stroke="#202B3C"
                    strokeWidth={2}
                    dot={false}
                    connectNulls={false}
                  />
                  <Line
                    isAnimationActive={false}
                    type="monotone"
                    dataKey="predictedKw"
                    name="Predicted Energy Demand (kW)"
                    stroke="#315E91"
                    strokeWidth={2}
                    dot={{ r: 2.5 }}
                    connectNulls={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </SectionCard>

          <SectionCard
            title="Hourly Forecast Schedule & Input Drivers"
            subtitle="Technical details: Demand Forecasting Model combines lagged consumption, time-of-day encodings, weather, occupancy, and tariffs"
          >
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border-subtle text-text-secondary">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Target Time (UTC)</th>
                    <th className="py-2 pr-3 font-medium">Predicted Demand</th>
                    <th className="py-2 pr-3 font-medium">Confidence Range</th>
                    <th className="py-2 pr-3 font-medium">Observed Actual</th>
                    <th className="py-2 pr-3 font-medium">Outdoor Temp</th>
                    <th className="py-2 pr-3 font-medium">Upcoming Occupancy</th>
                    <th className="py-2 font-medium">Tariff</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle">
                  {forecast.points.map((pt) => (
                    <tr key={pt.id}>
                      <td className="py-2 pr-3 tabular-nums">
                        {formatDateTime(pt.target_timestamp)}
                      </td>
                      <td className="py-2 pr-3 font-semibold tabular-nums text-accent-primary">
                        {pt.predicted_kw.toFixed(1)} kW
                      </td>
                      <td className="py-2 pr-3 tabular-nums text-text-secondary">
                        {pt.lower_bound_kw.toFixed(1)} – {pt.upper_bound_kw.toFixed(1)} kW
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {pt.actual_kw !== null ? `${pt.actual_kw.toFixed(1)} kW` : '—'}
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {pt.predicted_outdoor_temp_c.toFixed(1)} °C
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {pt.predicted_occupancy.toLocaleString()}
                      </td>
                      <td className="py-2 tabular-nums">${pt.tariff_per_kwh.toFixed(2)}/kWh</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </SectionCard>
        </>
      ) : (
        <EmptyState
          title="No demand forecast generated yet"
          description="Select a 6-hour, 12-hour, or 24-hour horizon and click Generate forecast."
          action={
            <button
              type="button"
              onClick={() => void handleGenerate()}
              className="rounded-md bg-accent-primary px-3.5 py-2 text-xs font-medium text-white"
            >
              Generate forecast
            </button>
          }
        />
      )}
    </div>
  );
}
