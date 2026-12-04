import { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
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
import type {
  AnalyticsSeries,
  AnalyticsSummary,
  ForecastBatch,
  PerformanceReport,
  SafetyStatusSummary,
  SensorReading,
  VerificationRun,
} from '../types/api';
import {
  formatCurrency,
  formatDateTime,
  formatNumber,
  formatShortTime,
} from '../utils/formatters';

export function AnalyticsPage() {
  const { buildings, selectedBuilding, setSelectedBuildingId } = useBuildingContext();
  const [periodHours, setPeriodHours] = useState<number>(72);
  const [controllerFilter, setControllerFilter] = useState<string>('ALL');
  const [startDate, setStartDate] = useState<string>('');
  const [endDate, setEndDate] = useState<string>('');
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [series, setSeries] = useState<AnalyticsSeries | null>(null);
  const [sensors, setSensors] = useState<SensorReading[]>([]);
  const [forecast, setForecast] = useState<ForecastBatch | null>(null);
  const [verRun, setVerRun] = useState<VerificationRun | null>(null);
  const [safetySummary, setSafetySummary] = useState<SafetyStatusSummary | null>(null);
  const [reports, setReports] = useState<PerformanceReport[]>([]);
  const [generatingReport, setGeneratingReport] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadAnalytics = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [sumRes, serRes, sensRes, verRes, safRes, repRes] = await Promise.all([
        api.getAnalyticsSummary(selectedBuilding.id, periodHours),
        api.getEnergyAnalytics(selectedBuilding.id, {
          limit: periodHours,
          controller: controllerFilter === 'ALL' ? undefined : controllerFilter,
          start_date: startDate ? new Date(startDate).toISOString() : undefined,
          end_date: endDate ? new Date(`${endDate}T23:59:59Z`).toISOString() : undefined,
        }),
        api.getMonitoringHistory(selectedBuilding.id, 48),
        api.getVerificationHistory(selectedBuilding.id),
        api.getSafetyStatus(selectedBuilding.id),
        api.listReports(selectedBuilding.id),
      ]);
      setSummary(sumRes);
      setSeries(serRes);
      setSensors(sensRes);
      setVerRun(verRes[0] ?? null);
      setSafetySummary(safRes);
      setReports(repRes);
      try {
        setForecast(await api.getLatestForecast(selectedBuilding.id));
      } catch {
        setForecast(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load analytics.');
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding, periodHours, controllerFilter, startDate, endDate]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  const handleGenerateReport = async () => {
    if (!selectedBuilding) return;
    setGeneratingReport(true);
    setError(null);
    try {
      const rep = await api.generateReport(selectedBuilding.id, {
        controller_filter: controllerFilter,
        start_date: startDate ? new Date(startDate).toISOString() : undefined,
        end_date: endDate ? new Date(`${endDate}T23:59:59Z`).toISOString() : undefined,
        verification_run_id: verRun?.id,
      });
      setReports((prev) => [rep, ...prev]);
      toast.success('Report generated', `${rep.title} is ready for CSV or PDF download.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to generate report.');
    } finally {
      setGeneratingReport(false);
    }
  };

  const handleDownload = async (reportId: number, format: 'csv' | 'pdf') => {
    setError(null);
    try {
      const blob = await api.downloadReportFile(reportId, format);
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `enerwise_report_${reportId}.${format}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      toast.success(
        `${format.toUpperCase()} downloaded`,
        `Saved enerwise_report_${reportId}.${format}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to download ${format.toUpperCase()}.`);
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select a building to inspect AI performance analytics and downloadable reports."
      />
    );
  }

  if (loading && !summary) {
    return <LoadingState message="Loading AI performance analytics and reports..." />;
  }

  const hourlyChart =
    series?.hourly_points.map((p) => ({
      time: formatShortTime(p.recorded_at),
      energyKwh: Number(p.energy_kwh.toFixed(1)),
      rbcKwh: Number(p.baseline_rbc_energy_kwh.toFixed(1)),
      costUsd: Number(p.energy_cost.toFixed(2)),
      rbcCostUsd: Number(p.baseline_rbc_cost.toFixed(2)),
      co2Kg: Number(p.co2_emissions_kg.toFixed(1)),
      rbcCo2Kg: Number(p.baseline_rbc_co2_kg.toFixed(1)),
    })) ?? [];

  const occVsPower = sensors.map((s) => ({
    occupancy: s.occupancy_count,
    powerKw: Number(s.total_power_kw.toFixed(1)),
  }));

  const twinChart =
    verRun?.hourly_comparison.map((h) => ({
      time: formatShortTime(h.timestamp),
      rbcKw: Number(h.rbc_power_kw.toFixed(1)),
      aiKw: Number(h.ai_power_kw.toFixed(1)),
      rbcTemp: Number(h.rbc_indoor_temp_c.toFixed(1)),
      aiTemp: Number(h.ai_indoor_temp_c.toFixed(1)),
    })) ?? [];

  return (
    <div>
      <PageHeader
        title="Analytics & Reports"
        description="AI Performance & Verification dashboard with counterfactual energy, peak demand, cost, emissions, safety shield statistics, and downloadable CSV/PDF reports."
        actions={
          <button
            type="button"
            disabled={generatingReport}
            onClick={() => void handleGenerateReport()}
            className="ew-btn-press rounded-md bg-accent-primary px-3.5 py-2 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
          >
            {generatingReport ? 'Generating...' : 'Generate Performance Report'}
          </button>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadAnalytics()} /> : null}

      {/* Filters Bar */}
      <div className="mb-6 flex flex-wrap items-end gap-4 rounded-md border border-border-subtle bg-bg-main p-4 text-xs">
        <div>
          <label className="block font-medium text-text-secondary">Building</label>
          <select
            value={selectedBuilding.id}
            onChange={(e) => setSelectedBuildingId(Number(e.target.value))}
            className="mt-1 rounded-md border border-border-subtle px-2.5 py-1.5 text-xs font-medium"
          >
            {buildings.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block font-medium text-text-secondary">Time Range</label>
          <select
            value={periodHours}
            onChange={(e) => setPeriodHours(Number(e.target.value))}
            className="mt-1 rounded-md border border-border-subtle px-2.5 py-1.5 text-xs font-medium"
          >
            <option value={24}>Last 24 hours</option>
            <option value={72}>Last 72 hours</option>
            <option value={168}>Last 7 days</option>
          </select>
        </div>

        <div>
          <label className="block font-medium text-text-secondary">Controller</label>
          <select
            value={controllerFilter}
            onChange={(e) => setControllerFilter(e.target.value)}
            className="mt-1 rounded-md border border-border-subtle px-2.5 py-1.5 text-xs font-medium"
          >
            <option value="ALL">All Controllers</option>
            <option value="HYBRID">Hybrid</option>
            <option value="MPC">MPC</option>
            <option value="RL">RL</option>
            <option value="RBC">RBC</option>
          </select>
        </div>

        <div>
          <label className="block font-medium text-text-secondary">From Date</label>
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="mt-1 rounded-md border border-border-subtle px-2.5 py-1.5 text-xs"
          />
        </div>

        <div>
          <label className="block font-medium text-text-secondary">To Date</label>
          <input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="mt-1 rounded-md border border-border-subtle px-2.5 py-1.5 text-xs"
          />
        </div>

        <button
          type="button"
          onClick={() => {
            setStartDate('');
            setEndDate('');
            setControllerFilter('ALL');
            setPeriodHours(72);
          }}
          className="rounded-md border border-border-subtle px-3 py-1.5 text-xs font-medium text-text-secondary hover:bg-bg-secondary"
        >
          Reset filters
        </button>
      </div>

      {/* 6 Summary Cards Strip */}
      {summary ? (
        <div className="mb-6 grid grid-cols-2 divide-y divide-border-subtle rounded-md border border-border-subtle bg-bg-main sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-y-0">
          <div className="p-4">
            <p className="text-xs text-text-secondary">Baseline Energy (RBC)</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatNumber(summary.baseline_rbc_energy_kwh, 1)} kWh
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Active / AI Energy</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-accent-primary">
              {formatNumber(summary.total_energy_kwh, 1)} kWh
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Energy Savings</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-accent-success">
              {formatNumber(summary.energy_savings_kwh, 1)} kWh ({summary.energy_savings_pct.toFixed(1)}%)
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Cost Savings</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-accent-success">
              {formatCurrency(summary.cost_savings)}
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Peak Demand (Active)</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">
              {formatNumber(summary.peak_demand_kw, 1)} kW
            </p>
          </div>
          <div className="p-4">
            <p className="text-xs text-text-secondary">Estimated CO₂ Reduction</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-accent-success">
              {formatNumber(summary.co2_savings_kg, 1)} kg
            </p>
          </div>
        </div>
      ) : null}

      {/* Charts Grid */}
      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="1. RBC vs AI Energy Consumption (Hourly)"
          subtitle="Simulated hourly electricity consumption comparison (kWh)"
        >
          <div className="h-60 w-full">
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
                  label={{ value: 'Energy (kWh)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                <Line isAnimationActive={false} type="monotone" dataKey="rbcKwh" name="RBC Baseline (kWh)" stroke="#667085" strokeWidth={1.5} strokeDasharray="4 4" dot={false} />
                <Line isAnimationActive={false} type="monotone" dataKey="energyKwh" name="Active Controller (kWh)" stroke="#315E91" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="2. Operating Cost Comparison (Daily USD)"
          subtitle="Calculated under Time-of-Use tariffs"
        >
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series?.daily_points ?? []} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#667085' }} />
                <YAxis tick={{ fontSize: 11, fill: '#667085' }} label={{ value: 'Cost (USD)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }} />
                <Tooltip />
                <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                <Bar isAnimationActive={false} dataKey="baseline_rbc_cost" name="RBC Cost ($)" fill="#667085" radius={[3, 3, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="energy_cost" name="AI / Active Cost ($)" fill="#315E91" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="3. Occupancy vs Energy Demand Correlation"
          subtitle="Observed occupant load vs total building power (kW)"
        >
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis
                  type="number"
                  dataKey="occupancy"
                  name="Occupants"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Occupants (People)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                />
                <YAxis
                  type="number"
                  dataKey="powerKw"
                  name="Power (kW)"
                  tick={{ fontSize: 11, fill: '#667085' }}
                  label={{ value: 'Power (kW)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip cursor={{ strokeDasharray: '3 3' }} />
                <Scatter isAnimationActive={false} name="Hourly Telemetry" data={occVsPower} fill="#315E91" />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="4. CO₂ Emissions Comparison (Hourly kg CO₂e)"
          subtitle="Calculated from electricity consumption × grid emission factor"
        >
          <div className="h-60 w-full">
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
                  label={{ value: 'CO₂ (kg)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                />
                <Tooltip />
                <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                <Line isAnimationActive={false} type="monotone" dataKey="rbcCo2Kg" name="RBC CO₂ (kg)" stroke="#667085" strokeWidth={1.5} strokeDasharray="4 4" dot={false} />
                <Line isAnimationActive={false} type="monotone" dataKey="co2Kg" name="Active CO₂ (kg)" stroke="#32856A" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="5. Twin Indoor Temperature Comparison"
          subtitle="Latest counterfactual dual-simulation thermal comfort trajectory (°C)"
        >
          {twinChart.length > 0 ? (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={twinChart} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
                  <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                  <XAxis
                    dataKey="time"
                    tick={{ fontSize: 11, fill: '#667085' }}
                    label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
                  />
                  <YAxis
                    domain={['auto', 'auto']}
                    tick={{ fontSize: 11, fill: '#667085' }}
                    label={{ value: 'Temp (°C)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
                  />
                  <Tooltip />
                  <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
                  <Line isAnimationActive={false} type="monotone" dataKey="rbcTemp" name="RBC Temp (°C)" stroke="#667085" strokeWidth={1.5} strokeDasharray="4 4" dot={false} />
                  <Line isAnimationActive={false} type="monotone" dataKey="aiTemp" name="AI Temp (°C)" stroke="#315E91" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              title="No verification twin run yet"
              description="Run a dual simulation on Energy Verification to compare indoor temperatures."
            />
          )}
        </SectionCard>

        <SectionCard
          title="6. Forecast Demand Trajectory (Next Horizon)"
          subtitle="Latest stored forecast batch (kW) with upper/lower uncertainty bounds"
        >
          {forecast && forecast.points.length > 0 ? (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={forecast.points.map((p) => ({
                    time: formatShortTime(p.target_timestamp),
                    predictedKw: Number(p.predicted_kw.toFixed(1)),
                    actualKw: p.actual_kw !== null ? Number(p.actual_kw.toFixed(1)) : null,
                  }))}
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
                  <Line isAnimationActive={false} type="monotone" dataKey="predictedKw" name="Predicted Demand (kW)" stroke="#315E91" strokeWidth={2} dot={{ r: 2 }} />
                  <Line isAnimationActive={false} type="monotone" dataKey="actualKw" name="Observed Actual (kW)" stroke="#202B3C" strokeWidth={2} dot={false} connectNulls={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              title="No forecast generated"
              description="Generate a 6h/12h/24h forecast on the Energy Forecast page."
            />
          )}
        </SectionCard>
      </div>

      {/* Safety Shield Summary + Downloadable Performance Reports */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard
          title="Safety Shield Summary"
          subtitle="Actions validated before HVAC actuation"
        >
          {safetySummary ? (
            <div className="space-y-3 text-xs">
              <div className="flex justify-between">
                <span className="text-text-secondary">Total Checks</span>
                <span className="font-semibold tabular-nums">{safetySummary.total_checks}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-secondary">Permitted Unchanged</span>
                <span className="font-semibold tabular-nums text-accent-success">
                  {safetySummary.permitted_count}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-secondary">Corrected / Clamped</span>
                <span className="font-semibold tabular-nums text-accent-primary">
                  {safetySummary.corrected_count}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-text-secondary">Rejected / RBC Fallback</span>
                <span className="font-semibold tabular-nums">
                  {safetySummary.rejected_or_fallback_count}
                </span>
              </div>
            </div>
          ) : null}
        </SectionCard>

        <SectionCard
          title="Downloadable Energy Performance Reports"
          subtitle="Export simulation-based verification and operating cost summaries as CSV or PDF"
          className="lg:col-span-2"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border-subtle text-text-secondary">
                <tr>
                  <th className="py-2 pr-3 font-medium">Report Title</th>
                  <th className="py-2 pr-3 font-medium">Filter</th>
                  <th className="py-2 pr-3 font-medium">Generated (UTC)</th>
                  <th className="py-2 font-medium">Download</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {reports.map((rep) => (
                  <tr key={rep.id}>
                    <td className="py-2.5 pr-3 font-medium text-text-primary">
                      {rep.title}
                      <span className="ml-2">
                        <StatusBadge tone="neutral">Simulation-based</StatusBadge>
                      </span>
                    </td>
                    <td className="py-2.5 pr-3">{rep.controller_filter}</td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {formatDateTime(rep.created_at)}
                    </td>
                    <td className="py-2.5">
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleDownload(rep.id, 'csv')}
                          className="inline-flex items-center gap-1 rounded border border-border-subtle px-2.5 py-1 text-xs font-medium text-text-primary hover:bg-bg-secondary"
                        >
                          <Download className="h-3 w-3" />
                          <span>CSV</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDownload(rep.id, 'pdf')}
                          className="inline-flex items-center gap-1 rounded border border-border-subtle px-2.5 py-1 text-xs font-medium text-accent-primary hover:bg-[#EEF4FA]"
                        >
                          <Download className="h-3 w-3" />
                          <span>PDF</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
