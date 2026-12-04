import React, { useCallback, useEffect, useState } from 'react';
import { Clock, Plus, Trash2 } from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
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
import type {
  BuildingEvent,
  MonitoringCurrent,
  OccupancyOverview,
  PreconditioningMode,
  PreconditioningPlan,
} from '../types/api';
import { formatCurrency, formatDateTime, formatShortTime } from '../utils/formatters';

export function EventsOccupancyPage() {
  const { selectedBuilding } = useBuildingContext();
  const [overview, setOverview] = useState<OccupancyOverview | null>(null);
  const [monitoring, setMonitoring] = useState<MonitoringCurrent | null>(null);
  const [events, setEvents] = useState<BuildingEvent[]>([]);
  const [plans, setPlans] = useState<PreconditioningPlan[]>([]);
  const [preMode, setPreMode] = useState<PreconditioningMode>('automatic');
  const [showAdd, setShowAdd] = useState(false);

  // Add event form fields
  const [title, setTitle] = useState('');
  const [flightNumber, setFlightNumber] = useState('EW-612');
  const [direction, setDirection] = useState<'arrival' | 'departure'>('arrival');
  const [delayMinutes, setDelayMinutes] = useState(0);
  const [pmsType, setPmsType] = useState('checkin_wave');
  const [roomPct, setRoomPct] = useState(82);
  const [zoneCode, setZoneCode] = useState('');
  const [hoursAhead, setHoursAhead] = useState(4);
  const [expectedOcc, setExpectedOcc] = useState(420);

  const [loading, setLoading] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  const loadData = useCallback(async () => {
    if (!selectedBuilding) return;
    setLoading(true);
    setError(null);
    try {
      const [occRes, monRes, evRes, planRes, setRes] = await Promise.all([
        api.getOccupancyEvents(selectedBuilding.id, 24),
        api.getMonitoringCurrent(selectedBuilding.id),
        api.listEvents(selectedBuilding.id),
        api.getPreconditioningHistory(selectedBuilding.id),
        api.getSettings(selectedBuilding.id),
      ]);
      setOverview(occRes);
      setMonitoring(monRes);
      setEvents(evRes);
      setPlans(planRes);
      setPreMode(setRes.preconditioning_mode);
      setZoneCode(
        selectedBuilding.zones[0]?.zone_code ||
          (selectedBuilding.building_type === 'airport' ? 'T1-CONC' : 'HT-LOBBY')
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to load occupancy and event data.'
      );
    } finally {
      setLoading(false);
    }
  }, [selectedBuilding]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBuilding) return;
    setError(null);
    const sched = new Date(Date.now() + hoursAhead * 3600 * 1000).toISOString();
    try {
      await api.createEvent(selectedBuilding.id, {
        event_category:
          selectedBuilding.building_type === 'airport' ? 'flight' : 'hotel_pms',
        title: title.trim() || (selectedBuilding.building_type === 'airport' ? `${flightNumber} Passenger Wave` : 'Scheduled Hotel Surge'),
        flight_number: selectedBuilding.building_type === 'airport' ? flightNumber : undefined,
        direction: selectedBuilding.building_type === 'airport' ? direction : undefined,
        terminal: selectedBuilding.building_type === 'airport' ? 'Terminal 1' : undefined,
        delay_minutes: selectedBuilding.building_type === 'airport' ? delayMinutes : 0,
        pms_event_type: selectedBuilding.building_type === 'hotel' ? pmsType : undefined,
        room_occupancy_pct: selectedBuilding.building_type === 'hotel' ? roomPct : undefined,
        zone_code: zoneCode || undefined,
        scheduled_time: sched,
        expected_occupants: expectedOcc,
      });
      setShowAdd(false);
      setTitle('');
      toast.success('Event scheduled', 'Occupancy forecast and event timeline updated.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create event.');
    }
  };

  const handleAddDelay = async (ev: BuildingEvent, deltaMinutes: number) => {
    setError(null);
    try {
      await api.updateEvent(ev.id, {
        delay_minutes: Math.max(0, ev.delay_minutes + deltaMinutes),
      });
      toast.info(
        'Delay updated',
        `${ev.title} shifted to +${Math.max(0, ev.delay_minutes + deltaMinutes)}m delay.`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to update flight delay.');
    }
  };

  const handleDeleteEvent = async (id: number) => {
    setError(null);
    try {
      await api.deleteEvent(id);
      toast.info('Event deleted', 'Scheduled event removed from occupancy forecast.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to delete event.');
    }
  };

  const handleRunPreconditioning = async () => {
    if (!selectedBuilding) return;
    setPlanning(true);
    setError(null);
    try {
      const created = await api.recommendPreconditioning(
        selectedBuilding.id,
        12,
        preMode
      );
      setPlans(created.length > 0 ? created : await api.getPreconditioningHistory(selectedBuilding.id));
      toast.success(
        'Pre-conditioning updated',
        `${created.length} safety-checked recommendation(s) generated.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to generate pre-conditioning plan.');
    } finally {
      setPlanning(false);
    }
  };

  if (!selectedBuilding) {
    return (
      <EmptyState
        title="No building selected"
        description="Select an Airport or Hotel facility to manage scheduled events and surge pre-conditioning."
      />
    );
  }

  if (loading && !overview) {
    return <LoadingState message="Loading occupancy predictions and event schedules..." />;
  }

  const isAirport = selectedBuilding.building_type === 'airport';
  const chartData = [
    ...(overview?.historical_events.slice(-10).map((e) => ({
      time: formatShortTime(e.recorded_at),
      observed: e.occupancy_count,
      upcoming: null as number | null,
    })) ?? []),
    ...(overview?.upcoming_occupancy.map((u) => ({
      time: formatShortTime(u.recorded_at),
      observed: null as number | null,
      upcoming: u.occupancy_count,
    })) ?? []),
  ];

  const primaryPlan = plans[0];

  return (
    <div>
      <PageHeader
        title="Events & Occupancy"
        description={
          isAirport
            ? 'Simulated Airport Flight Schedule, passenger arrival/departure surge forecasting, and tariff-aware HVAC pre-conditioning.'
            : 'Simulated Hotel PMS Events (not a live PMS integration), occupancy prediction, and zone pre-conditioning.'
        }
        actions={
          <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
            <select
              value={preMode}
              onChange={(e) => setPreMode(e.target.value as PreconditioningMode)}
              className="whitespace-nowrap rounded-md border border-border-subtle bg-bg-main px-2.5 py-1.5 text-xs font-medium"
            >
              <option value="automatic">Pre-Conditioning: Automatic</option>
              <option value="manual_approval">Pre-Conditioning: Manual Approval</option>
              <option value="disabled">Pre-Conditioning: Disabled</option>
            </select>
            <button
              type="button"
              disabled={planning}
              onClick={() => void handleRunPreconditioning()}
              className="whitespace-nowrap rounded-md bg-accent-primary px-3 py-1.5 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
            >
              {planning ? 'Analyzing Surges...' : 'Plan Pre-Conditioning'}
            </button>
            <button
              type="button"
              onClick={() => setShowAdd((v) => !v)}
              className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>{isAirport ? 'Add Flight Event' : 'Add PMS Event'}</span>
            </button>
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void loadData()} /> : null}

      {showAdd ? (
        <SectionCard
          title={isAirport ? 'Add Simulated Airport Flight Event' : 'Add Simulated Hotel PMS Event'}
          subtitle="Newly added events immediately adjust Upcoming Occupancy forecasts and pre-conditioning windows."
          className="mb-6"
        >
          <form onSubmit={handleCreateEvent} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-text-primary">Event Title</label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={isAirport ? 'EW-612 Afternoon Arrival Wave' : 'Corporate Summit Check-in Wave'}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                required
              />
            </div>

            {isAirport ? (
              <>
                <div>
                  <label className="block text-xs font-medium text-text-primary">Flight Number</label>
                  <input
                    type="text"
                    value={flightNumber}
                    onChange={(e) => setFlightNumber(e.target.value)}
                    className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-text-primary">Direction</label>
                  <select
                    value={direction}
                    onChange={(e) => setDirection(e.target.value as 'arrival' | 'departure')}
                    className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                  >
                    <option value="arrival">Arrival</option>
                    <option value="departure">Departure</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-text-primary">Delay (minutes)</label>
                  <input
                    type="number"
                    min={0}
                    max={360}
                    value={delayMinutes}
                    onChange={(e) => setDelayMinutes(Number(e.target.value))}
                    className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                  />
                </div>
              </>
            ) : (
              <>
                <div>
                  <label className="block text-xs font-medium text-text-primary">PMS Event Type</label>
                  <select
                    value={pmsType}
                    onChange={(e) => setPmsType(e.target.value)}
                    className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                  >
                    <option value="checkin_wave">Check-in Wave</option>
                    <option value="checkout_wave">Checkout Wave</option>
                    <option value="conference">Conference Event</option>
                    <option value="restaurant_peak">Restaurant Peak</option>
                    <option value="lobby_surge">Lobby Surge</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-text-primary">Room Occupancy (%)</label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={roomPct}
                    onChange={(e) => setRoomPct(Number(e.target.value))}
                    className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
                  />
                </div>
              </>
            )}

            <div>
              <label className="block text-xs font-medium text-text-primary">Target Zone</label>
              <select
                value={zoneCode}
                onChange={(e) => setZoneCode(e.target.value)}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              >
                {selectedBuilding.zones.map((z) => (
                  <option key={z.zone_code} value={z.zone_code}>
                    {z.name} ({z.zone_code})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">Hours From Now</label>
              <input
                type="number"
                min={1}
                max={24}
                value={hoursAhead}
                onChange={(e) => setHoursAhead(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">Expected Occupants</label>
              <input
                type="number"
                min={10}
                value={expectedOcc}
                onChange={(e) => setExpectedOcc(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div className="flex items-end gap-2">
              <button
                type="submit"
                className="rounded-md bg-accent-primary px-4 py-2 text-xs font-medium text-white"
              >
                Save Event
              </button>
              <button
                type="button"
                onClick={() => setShowAdd(false)}
                className="rounded-md border border-border-subtle px-3 py-2 text-xs text-text-secondary"
              >
                Cancel
              </button>
            </div>
          </form>
        </SectionCard>
      ) : null}

      {/* Pre-Conditioning Timeline */}
      {primaryPlan ? (
        <SectionCard
          title="Surge Pre-Conditioning Event Timeline"
          subtitle="Proactive thermal storage schedule coordinated ahead of occupancy surges and utility tariff increases"
          rightSlot={<StatusBadge tone="success">Safety Check: {primaryPlan.safety_status}</StatusBadge>}
          className="mb-6"
        >
          <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
            <div className="rounded border border-border-subtle bg-bg-secondary p-3 text-xs">
              <p className="font-semibold text-text-primary">1. Lower Occupancy Window</p>
              <p className="mt-1 text-text-secondary">
                {formatShortTime(primaryPlan.precondition_start)} UTC · Tariff $
                {primaryPlan.tariff_at_precondition.toFixed(2)}/kWh
              </p>
            </div>
            <div className="rounded border border-[#C7D7EA] bg-[#EEF4FA] p-3 text-xs">
              <p className="font-semibold text-accent-primary">
                2. Recommended Pre-Conditioning
              </p>
              <p className="mt-1 text-text-primary">
                {formatShortTime(primaryPlan.precondition_start)}–
                {formatShortTime(primaryPlan.precondition_end)} UTC · Target{' '}
                {primaryPlan.recommended_setpoint_c.toFixed(1)} °C (
                {primaryPlan.target_zones.join(', ')})
              </p>
            </div>
            <div className="rounded border border-border-subtle bg-bg-secondary p-3 text-xs">
              <p className="font-semibold text-text-primary">3. Scheduled Surge Wave</p>
              <p className="mt-1 text-text-secondary">
                {formatShortTime(primaryPlan.surge_timestamp)} UTC ·{' '}
                {primaryPlan.surge_occupants.toLocaleString()} occupants ($
                {primaryPlan.tariff_at_surge.toFixed(2)}/kWh)
              </p>
            </div>
            <div className="rounded border border-[#C1E0D4] bg-[#EDF7F3] p-3 text-xs">
              <p className="font-semibold text-accent-success">4. Expected Benefit</p>
              <p className="mt-1 text-text-primary">
                -{primaryPlan.expected_peak_kw_reduction.toFixed(1)} kW peak ·{' '}
                {formatCurrency(primaryPlan.expected_cost_savings)} saved
              </p>
            </div>
          </div>
          <p className="text-xs leading-relaxed text-text-secondary">
            {primaryPlan.explanation}
          </p>
        </SectionCard>
      ) : null}

      <SectionCard
        title="Observed & Event-Aware Upcoming Occupancy"
        subtitle="Combines baseline patterns with scheduled Flight/PMS waves (Next 12h)"
        className="mb-6"
      >
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 20 }}>
              <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
              <XAxis
                dataKey="time"
                tick={{ fontSize: 11, fill: '#667085' }}
                label={{ value: 'Time (UTC)', position: 'insideBottom', offset: -12, fontSize: 11, fill: '#667085' }}
              />
              <YAxis
                tick={{ fontSize: 11, fill: '#667085' }}
                label={{ value: 'Occupants (People)', angle: -90, position: 'insideLeft', fontSize: 11, fill: '#667085' }}
              />
              <Tooltip />
              <Legend verticalAlign="top" height={28} wrapperStyle={{ fontSize: 11 }} />
              <Area
                isAnimationActive={false}
                type="monotone"
                dataKey="observed"
                name="Observed Occupancy"
                stroke="#202B3C"
                fill="#202B3C"
                fillOpacity={0.08}
                connectNulls={false}
              />
              <Area
                isAnimationActive={false}
                type="monotone"
                dataKey="upcoming"
                name="Upcoming Occupancy (Event-Aware)"
                stroke="#315E91"
                fill="#315E91"
                fillOpacity={0.14}
                connectNulls={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title={
            isAirport
              ? 'Simulated Airport Flight Schedule'
              : 'Simulated Hotel PMS Events'
          }
          subtitle={
            isAirport
              ? 'Adjust flight delays or add passenger waves to test pre-conditioning'
              : 'Simulated PMS check-in, checkout, conference, and dining schedules (not a real PMS)'
          }
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border-subtle text-text-secondary">
                <tr>
                  <th className="py-2 pr-3 font-medium">Event</th>
                  <th className="py-2 pr-3 font-medium">Est. Time (UTC)</th>
                  <th className="py-2 pr-3 font-medium">Zone</th>
                  <th className="py-2 pr-3 font-medium">Occupants</th>
                  <th className="py-2 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {events.map((ev) => (
                  <tr key={ev.id}>
                    <td className="py-2.5 pr-3">
                      <div className="font-medium text-text-primary">{ev.title}</div>
                      <div className="text-[11px] text-text-secondary">
                        {isAirport
                          ? `${ev.flight_number || ''} · ${ev.direction || ''} · Delay: ${ev.delay_minutes}m`
                          : `${ev.pms_event_type || 'pms'} · Room Occ: ${ev.room_occupancy_pct ?? 70}%`}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {formatDateTime(ev.estimated_time)}
                    </td>
                    <td className="py-2.5 pr-3">{ev.zone_code || 'All'}</td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {ev.expected_occupants.toLocaleString()}
                    </td>
                    <td className="py-2.5">
                      <div className="flex items-center gap-1.5">
                        {isAirport ? (
                          <button
                            type="button"
                            onClick={() => void handleAddDelay(ev, 15)}
                            title="Add 15 min delay"
                            className="inline-flex items-center gap-1 rounded border border-border-subtle px-2 py-1 text-[11px] hover:bg-bg-secondary"
                          >
                            <Clock className="h-3 w-3" />
                            <span>+15m</span>
                          </button>
                        ) : null}
                        <button
                          type="button"
                          onClick={() => void handleDeleteEvent(ev.id)}
                          title="Delete event"
                          className="rounded border border-border-subtle p-1 text-[#B42318] hover:bg-[#FEF2F2]"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SectionCard>

        <SectionCard
          title="Current Zone Occupancy Breakdown"
          subtitle="Simulated occupancy across configured zones"
        >
          <div className="space-y-3">
            {(monitoring?.zone_breakdown ?? []).map((z) => {
              const cap = z.capacity || Math.max(1, selectedBuilding.capacity / 4);
              const pct = Math.min(100, Math.round((z.occupancy_count / cap) * 100));
              return (
                <div
                  key={z.zone_code}
                  className="rounded-md border border-border-subtle bg-bg-secondary p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-text-primary">{z.zone_name}</span>
                    <span className="tabular-nums text-text-secondary">
                      {z.occupancy_count.toLocaleString()} / {Math.round(cap).toLocaleString()} ({pct}%)
                    </span>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded bg-[#E5E7EB]">
                    <div
                      className="h-full bg-accent-primary"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
