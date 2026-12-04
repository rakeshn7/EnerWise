import React, { useState } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useToast } from '../components/Toast';
import {
  EmptyState,
  ErrorBanner,
  PageHeader,
  SectionCard,
  StatusBadge,
} from '../components/UI';
import { useBuildingContext } from '../hooks/useBuildingContext';
import { api } from '../services/api';
import type { Building, BuildingPayload, BuildingType } from '../types/api';
import { formatBuildingType } from '../utils/formatters';

const DEFAULT_FORM: BuildingPayload = {
  name: '',
  building_type: 'hotel',
  location: '',
  capacity: 650,
  num_zones: 4,
  floor_area_sqm: 16000,
  operating_start_hour: 0,
  operating_end_hour: 23,
  comfort_temp_min_c: 21.0,
  comfort_temp_max_c: 24.5,
  min_ventilation_pct: 30,
  hvac_capacity_kw: 450,
  hvac_cop: 3.4,
  thermal_resistance: 2.8,
  thermal_capacitance: 18.0,
  base_load_kw: 95,
};

export function BuildingsPage() {
  const {
    buildings,
    selectedBuildingId,
    setSelectedBuildingId,
    refreshBuildings,
    error: contextError,
  } = useBuildingContext();
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<BuildingPayload>(DEFAULT_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const toast = useToast();

  const openCreateForm = () => {
    setEditingId(null);
    setForm(DEFAULT_FORM);
    setError(null);
    setShowForm(true);
  };

  const openEditForm = (b: Building) => {
    setEditingId(b.id);
    setForm({
      name: b.name,
      building_type: b.building_type,
      location: b.location,
      capacity: b.capacity,
      num_zones: b.num_zones,
      floor_area_sqm: b.floor_area_sqm,
      operating_start_hour: b.operating_start_hour,
      operating_end_hour: b.operating_end_hour,
      comfort_temp_min_c: b.comfort_temp_min_c,
      comfort_temp_max_c: b.comfort_temp_max_c,
      min_ventilation_pct: b.min_ventilation_pct,
      hvac_capacity_kw: b.hvac_capacity_kw,
      hvac_cop: b.hvac_cop,
      thermal_resistance: b.thermal_resistance,
      thermal_capacitance: b.thermal_capacitance,
      base_load_kw: b.base_load_kw,
    });
    setError(null);
    setShowForm(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (form.comfort_temp_min_c >= form.comfort_temp_max_c) {
      setError('Minimum comfort temperature must be lower than maximum comfort temperature.');
      return;
    }

    setSubmitting(true);
    try {
      if (editingId !== null) {
        await api.updateBuilding(editingId, form);
        toast.success('Building updated', `${form.name} configuration saved.`);
      } else {
        const created = await api.createBuilding(form);
        setSelectedBuildingId(created.id);
        toast.success('Building created', `${created.name} added to workspace.`);
      }
      await refreshBuildings();
      setShowForm(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save building.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: number) => {
    setError(null);
    try {
      await api.deleteBuilding(id);
      setConfirmDeleteId(null);
      toast.info('Building removed', 'The selected facility and its telemetry were removed.');
      await refreshBuildings();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to delete building.');
    }
  };

  return (
    <div>
      <PageHeader
        title="Building Management"
        description="Configure Airport and Hotel facilities, operating hours, comfort targets, ventilation minimums, and HVAC equipment limits."
        actions={
          <button
            type="button"
            onClick={openCreateForm}
            className="ew-btn-press inline-flex items-center gap-1.5 rounded-md bg-accent-primary px-3.5 py-2 text-xs font-medium text-white hover:bg-[#264C76]"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add building</span>
          </button>
        }
      />

      {contextError || error ? (
        <ErrorBanner message={error || contextError || ''} />
      ) : null}

      {showForm ? (
        <SectionCard
          title={editingId !== null ? 'Edit Building Parameters' : 'Add New Building'}
          subtitle="All thermal comfort and HVAC limits immediately apply to simulation and optimization."
          className="mb-6"
        >
          <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-text-primary">
                Building Name
              </label>
              <input
                type="text"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g., Horizon Airport Terminal 2"
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
                required
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Building Type
              </label>
              <select
                value={form.building_type}
                onChange={(e) =>
                  setForm({ ...form, building_type: e.target.value as BuildingType })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
              >
                <option value="airport">Airport</option>
                <option value="hotel">Hotel</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Location
              </label>
              <input
                type="text"
                value={form.location}
                onChange={(e) => setForm({ ...form, location: e.target.value })}
                placeholder="City, Country"
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
                required
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Capacity (Occupants)
              </label>
              <input
                type="number"
                value={form.capacity}
                onChange={(e) => setForm({ ...form, capacity: Number(e.target.value) })}
                min={10}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
                required
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Number of Zones
              </label>
              <input
                type="number"
                value={form.num_zones}
                onChange={(e) => setForm({ ...form, num_zones: Number(e.target.value) })}
                min={1}
                max={32}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
                required
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Floor Area (m²)
              </label>
              <input
                type="number"
                value={form.floor_area_sqm}
                onChange={(e) =>
                  setForm({ ...form, floor_area_sqm: Number(e.target.value) })
                }
                min={100}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm focus:border-accent-primary focus:outline-none"
                required
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-medium text-text-primary">
                  Open Hour
                </label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={form.operating_start_hour}
                  onChange={(e) =>
                    setForm({ ...form, operating_start_hour: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-md border border-border-subtle px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-text-primary">
                  Close Hour
                </label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={form.operating_end_hour}
                  onChange={(e) =>
                    setForm({ ...form, operating_end_hour: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-md border border-border-subtle px-2.5 py-1.5 text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Min Comfort Temp (°C)
              </label>
              <input
                type="number"
                step="0.5"
                value={form.comfort_temp_min_c}
                onChange={(e) =>
                  setForm({ ...form, comfort_temp_min_c: Number(e.target.value) })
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
                value={form.comfort_temp_max_c}
                onChange={(e) =>
                  setForm({ ...form, comfort_temp_max_c: Number(e.target.value) })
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
                min={10}
                max={100}
                value={form.min_ventilation_pct}
                onChange={(e) =>
                  setForm({ ...form, min_ventilation_pct: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                HVAC Capacity (kW)
              </label>
              <input
                type="number"
                min={20}
                value={form.hvac_capacity_kw}
                onChange={(e) =>
                  setForm({ ...form, hvac_capacity_kw: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Chiller COP
              </label>
              <input
                type="number"
                step="0.1"
                min={1.5}
                max={6.5}
                value={form.hvac_cop}
                onChange={(e) => setForm({ ...form, hvac_cop: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-text-primary">
                Base Non-HVAC Load (kW)
              </label>
              <input
                type="number"
                min={10}
                value={form.base_load_kw}
                onChange={(e) =>
                  setForm({ ...form, base_load_kw: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-1.5 text-sm"
              />
            </div>

            <div className="flex items-end gap-2 sm:col-span-2">
              <button
                type="submit"
                disabled={submitting}
                className="rounded-md bg-accent-primary px-4 py-2 text-xs font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
              >
                {submitting
                  ? 'Saving...'
                  : editingId !== null
                  ? 'Save changes'
                  : 'Create building'}
              </button>
              <button
                type="button"
                onClick={() => setShowForm(false)}
                className="rounded-md border border-border-subtle bg-bg-main px-4 py-2 text-xs font-medium text-text-primary hover:bg-bg-secondary"
              >
                Cancel
              </button>
            </div>
          </form>
        </SectionCard>
      ) : null}

      {buildings.length === 0 ? (
        <EmptyState
          title="No buildings configured"
          description="Create an Airport or Hotel environment to begin simulating energy demand."
          action={
            <button
              type="button"
              onClick={openCreateForm}
              className="rounded-md bg-accent-primary px-3.5 py-2 text-xs font-medium text-white"
            >
              Add building
            </button>
          }
        />
      ) : (
        <div className="space-y-4">
          {buildings.map((b) => {
            const isSelected = b.id === selectedBuildingId;
            return (
              <SectionCard
                key={b.id}
                title={b.name}
                subtitle={`${formatBuildingType(b.building_type)} · ${b.location}`}
                rightSlot={
                  <div className="flex items-center gap-2">
                    {isSelected ? (
                      <StatusBadge tone="success">Active</StatusBadge>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setSelectedBuildingId(b.id)}
                        className="rounded border border-border-subtle px-2.5 py-1 text-xs font-medium text-accent-primary hover:bg-[#EEF4FA]"
                      >
                        Select
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => openEditForm(b)}
                      className="inline-flex items-center gap-1 rounded border border-border-subtle px-2.5 py-1 text-xs font-medium text-text-primary hover:bg-bg-secondary"
                    >
                      <Pencil className="h-3 w-3" />
                      <span>Edit</span>
                    </button>
                    {confirmDeleteId === b.id ? (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => void handleDelete(b.id)}
                          className="rounded bg-[#B42318] px-2.5 py-1 text-xs font-medium text-white"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded border border-border-subtle px-2 py-1 text-xs text-text-secondary"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(b.id)}
                        className="inline-flex items-center gap-1 rounded border border-border-subtle px-2.5 py-1 text-xs font-medium text-[#B42318] hover:bg-[#FEF2F2]"
                      >
                        <Trash2 className="h-3 w-3" />
                        <span>Delete</span>
                      </button>
                    )}
                  </div>
                }
              >
                <div className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-3 lg:grid-cols-6">
                  <div>
                    <p className="text-text-secondary">Capacity</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {b.capacity.toLocaleString()} people
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Zones / Floor Area</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {b.num_zones} zones · {b.floor_area_sqm.toLocaleString()} m²
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Operating Hours</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {String(b.operating_start_hour).padStart(2, '0')}:00 –{' '}
                      {String(b.operating_end_hour).padStart(2, '0')}:59
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Comfort Range</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {b.comfort_temp_min_c}–{b.comfort_temp_max_c} °C
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">Min Ventilation</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {b.min_ventilation_pct}%
                    </p>
                  </div>
                  <div>
                    <p className="text-text-secondary">HVAC Equipment</p>
                    <p className="mt-0.5 font-medium text-text-primary">
                      {b.hvac_capacity_kw} kW (COP {b.hvac_cop})
                    </p>
                  </div>
                </div>

                {b.zones.length > 0 ? (
                  <div className="mt-4 border-t border-border-subtle pt-3">
                    <p className="mb-2 text-xs font-medium text-text-secondary">
                      Configured Zones
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {b.zones.map((z) => (
                        <span
                          key={z.id}
                          className="rounded border border-border-subtle bg-bg-secondary px-2.5 py-1 text-xs text-text-primary"
                        >
                          {z.name} ({z.capacity} cap)
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}
              </SectionCard>
            );
          })}
        </div>
      )}
    </div>
  );
}
