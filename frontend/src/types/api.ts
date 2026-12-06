export type BuildingType = 'airport' | 'hotel';
export type ControllerMode = 'RBC' | 'MPC' | 'RL' | 'HYBRID';
export type PreconditioningMode = 'automatic' | 'manual_approval' | 'disabled';

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  refresh_token?: string;
  token_type: string;
  user: User;
}

export interface BuildingZone {
  id: number;
  building_id: number;
  name: string;
  zone_code: string;
  zone_type: string;
  capacity: number;
  floor_area_sqm: number;
  target_temp_min_c: number;
  target_temp_max_c: number;
  min_ventilation_pct: number;
}

export interface Building {
  id: number;
  name: string;
  building_type: BuildingType;
  location: string;
  capacity: number;
  num_zones: number;
  floor_area_sqm: number;
  operating_start_hour: number;
  operating_end_hour: number;
  comfort_temp_min_c: number;
  comfort_temp_max_c: number;
  min_ventilation_pct: number;
  hvac_capacity_kw: number;
  hvac_cop: number;
  thermal_resistance: number;
  thermal_capacitance: number;
  base_load_kw: number;
  created_by: number | null;
  created_at: string;
  updated_at: string;
  zones: BuildingZone[];
}

export interface BuildingPayload {
  name: string;
  building_type: BuildingType;
  location: string;
  capacity: number;
  num_zones: number;
  floor_area_sqm: number;
  operating_start_hour: number;
  operating_end_hour: number;
  comfort_temp_min_c: number;
  comfort_temp_max_c: number;
  min_ventilation_pct: number;
  hvac_capacity_kw: number;
  hvac_cop: number;
  thermal_resistance: number;
  thermal_capacitance: number;
  base_load_kw: number;
}

export interface BuildingSettings {
  id: number;
  building_id: number;
  temp_min_c: number;
  temp_max_c: number;
  humidity_min_pct: number;
  humidity_max_pct: number;
  ventilation_min_pct: number;
  hvac_min_setpoint_c: number;
  hvac_max_setpoint_c: number;
  hvac_max_power_kw: number;
  electricity_tariff_per_kwh: number;
  peak_tariff_per_kwh: number;
  off_peak_tariff_per_kwh: number;
  grid_emission_factor_kg_per_kwh: number;
  active_controller_mode: ControllerMode;
  mpc_horizon_hours: number;
  simulation_speed: number;
  notify_comfort_breach: boolean;
  notify_high_demand: boolean;
  notify_safety_fallback: boolean;
  high_demand_threshold_kw: number;
  preconditioning_enabled: boolean;
  preconditioning_mode: PreconditioningMode;
  require_human_approval: boolean;
  max_setpoint_step_c: number;
  updated_at: string;
}

export interface SensorReading {
  id: number;
  building_id: number;
  zone_id: number | null;
  zone_key: string;
  recorded_at: string;
  indoor_temp_c: number;
  outdoor_temp_c: number;
  humidity_pct: number;
  co2_ppm: number;
  occupancy_count: number;
  hvac_setpoint_c: number;
  hvac_status: string;
  hvac_power_kw: number;
  total_power_kw: number;
  tariff_per_kwh: number;
  is_simulated: boolean;
}

export interface ZoneBreakdownItem {
  zone_id?: number;
  zone_code: string;
  zone_name: string;
  zone_type?: string;
  indoor_temp_c: number;
  occupancy_count: number;
  capacity?: number;
  ventilation_pct: number;
  hvac_power_kw: number;
}

export interface MonitoringCurrent {
  building_id: number;
  building_name: string;
  building_type: BuildingType;
  data_source_label: string;
  is_simulated: boolean;
  simulation_status: string;
  current_reading: SensorReading;
  latest_event_label: string | null;
  comfort_temp_min_c: number;
  comfort_temp_max_c: number;
  safety_status: string;
  active_controller_mode: ControllerMode;
  zone_breakdown: ZoneBreakdownItem[];
}

export interface OccupancyEvent {
  id?: number;
  building_id?: number;
  recorded_at: string;
  occupancy_count: number;
  occupancy_ratio: number;
  event_type: string;
  event_label: string | null;
  is_forecast: boolean;
  is_simulated: boolean;
}

export interface OccupancyOverview {
  building_id: number;
  building_type: BuildingType;
  capacity: number;
  historical_events: OccupancyEvent[];
  upcoming_occupancy: OccupancyEvent[];
}

export interface SimulationSession {
  id: number;
  building_id: number;
  status: string;
  speed_multiplier: number;
  seed: number;
  current_sim_time: string;
  current_indoor_temp_c: number;
  current_setpoint_c: number;
  step_count: number;
  started_at: string | null;
  stopped_at: string | null;
  is_simulated: boolean;
}

export interface ForecastPoint {
  id: number;
  target_timestamp: string;
  predicted_kw: number;
  lower_bound_kw: number;
  upper_bound_kw: number;
  actual_kw: number | null;
  predicted_outdoor_temp_c: number;
  predicted_occupancy: number;
  tariff_per_kwh: number;
}

export interface ForecastBatch {
  building_id: number;
  run_batch_id: string;
  horizon_hours: number;
  model_name: string;
  generated_at: string;
  mae_kw: number | null;
  rmse_kw: number | null;
  mape_pct: number | null;
  training_samples_used: number;
  points: ForecastPoint[];
}

export interface OptimizationTrajectoryStep {
  step_hour: number;
  timestamp: string;
  outdoor_temp_c: number;
  occupancy_count: number;
  tariff_per_kwh: number;
  rbc_setpoint_c: number;
  mpc_setpoint_c: number;
  rbc_indoor_temp_c: number;
  mpc_indoor_temp_c: number;
  rbc_power_kw: number;
  mpc_power_kw: number;
  ventilation_pct: number;
}

export interface OptimizationRun {
  id: number;
  building_id: number;
  requested_mode: string;
  actual_mode: string;
  fallback_triggered: boolean;
  fallback_reason: string | null;
  horizon_hours: number;
  solver_status: string;
  objective_value: number;
  predicted_energy_kwh: number;
  baseline_rbc_energy_kwh: number;
  estimated_cost: number;
  baseline_rbc_cost: number;
  estimated_savings_kwh: number;
  estimated_savings_cost: number;
  estimated_co2_saved_kg: number;
  current_setpoint_c: number;
  recommended_setpoint_c: number;
  comfort_constraint_ok: boolean;
  ventilation_constraint_ok: boolean;
  equipment_constraint_ok: boolean;
  safety_status: string;
  explanation: string;
  trajectory: OptimizationTrajectoryStep[];
  created_at: string;
}

export interface HVACControlAction {
  id: number;
  building_id: number;
  optimization_run_id: number | null;
  controller_type: string;
  current_setpoint_c: number;
  recommended_setpoint_c: number;
  applied_setpoint_c: number;
  hvac_mode: string;
  ventilation_pct: number;
  predicted_demand_kw: number;
  estimated_cost: number;
  comfort_constraint_ok: boolean;
  ventilation_constraint_ok: boolean;
  equipment_constraint_ok: boolean;
  safety_status: string;
  reason: string;
  created_at: string;
}

export interface OptimizationHistory {
  building_id: number;
  runs: OptimizationRun[];
  control_actions: HVACControlAction[];
}

export interface AnalyticsSummary {
  building_id: number;
  building_name: string;
  building_type: BuildingType;
  period_hours: number;
  total_energy_kwh: number;
  baseline_rbc_energy_kwh: number;
  energy_savings_kwh: number;
  energy_savings_pct: number;
  peak_demand_kw: number;
  average_power_kw: number;
  total_cost: number;
  baseline_rbc_cost: number;
  cost_savings: number;
  total_co2_kg: number;
  baseline_rbc_co2_kg: number;
  co2_savings_kg: number;
  grid_emission_factor: number;
  current_power_kw: number;
  predicted_next_hour_kw: number;
  current_occupancy: number;
  active_controller_mode: ControllerMode;
  hvac_status: string;
  safety_status: string;
  is_simulated: boolean;
}

export interface EnergyTimeseriesPoint {
  recorded_at: string;
  power_kw: number;
  energy_kwh: number;
  hvac_power_kw: number;
  non_hvac_power_kw: number;
  baseline_rbc_energy_kwh: number;
  energy_cost: number;
  baseline_rbc_cost: number;
  co2_emissions_kg: number;
  baseline_rbc_co2_kg: number;
  tariff_per_kwh: number;
  controller_mode: string;
}

export interface DailyTrendPoint {
  date: string;
  energy_kwh: number;
  baseline_rbc_energy_kwh: number;
  peak_demand_kw: number;
  energy_cost: number;
  baseline_rbc_cost: number;
  co2_emissions_kg: number;
}

export interface AnalyticsSeries {
  building_id: number;
  records_count: number;
  hourly_points: EnergyTimeseriesPoint[];
  daily_points: DailyTrendPoint[];
}

export interface SystemAlert {
  id: number;
  building_id: number;
  severity: 'info' | 'warning' | 'critical' | string;
  category: string;
  title: string;
  message: string;
  is_resolved: boolean;
  resolved_at: string | null;
  created_at: string;
}

export interface BuildingEvent {
  id: number;
  building_id: number;
  event_category: 'flight' | 'hotel_pms';
  title: string;
  flight_number: string | null;
  direction: 'arrival' | 'departure' | null;
  terminal: string | null;
  delay_minutes: number;
  pms_event_type: string | null;
  room_occupancy_pct: number | null;
  zone_code: string | null;
  scheduled_time: string;
  estimated_time: string;
  expected_occupants: number;
  notes: string | null;
  is_simulated: boolean;
  created_at: string;
  updated_at: string;
}

export interface BuildingEventPayload {
  event_category: 'flight' | 'hotel_pms';
  title: string;
  flight_number?: string;
  direction?: 'arrival' | 'departure';
  terminal?: string;
  delay_minutes?: number;
  pms_event_type?: string;
  room_occupancy_pct?: number;
  zone_code?: string;
  scheduled_time: string;
  expected_occupants: number;
  notes?: string;
}

export interface PreconditioningPlan {
  id: number;
  building_id: number;
  surge_event_id: number | null;
  surge_timestamp: string;
  surge_occupants: number;
  precondition_start: string;
  precondition_end: string;
  target_zones: string[];
  recommended_setpoint_c: number;
  expected_peak_kw_reduction: number;
  expected_cost_savings: number;
  tariff_at_precondition: number;
  tariff_at_surge: number;
  safety_status: string;
  mode: string;
  status: string;
  explanation: string;
  created_at: string;
}

export interface SafetyValidationLog {
  id: number;
  building_id: number;
  source_controller: string;
  proposed_setpoint_c: number;
  proposed_ventilation_pct: number;
  final_setpoint_c: number;
  final_ventilation_pct: number;
  decision: string;
  comfort_ok: boolean;
  ventilation_ok: boolean;
  equipment_ok: boolean;
  rate_of_change_ok: boolean;
  sensor_valid: boolean;
  reason: string;
  created_at: string;
}

export interface SafetyStatusSummary {
  building_id: number;
  total_checks: number;
  permitted_count: number;
  corrected_count: number;
  rejected_or_fallback_count: number;
  latest_decision: string;
  latest_reason: string;
  configured_bounds: {
    temp_min_c: number;
    temp_max_c: number;
    ventilation_min_pct: number;
    hvac_min_setpoint_c: number;
    hvac_max_setpoint_c: number;
    hvac_max_power_kw: number;
    max_setpoint_step_c: number;
  };
}

export interface RLStatus {
  building_id: number;
  dependencies_available: boolean;
  is_trained: boolean;
  algorithm: string;
  latest_run_id: number | null;
  status: string;
  model_path: string | null;
  mean_reward: number | null;
  std_reward: number | null;
  eval_mean_energy_kwh: number | null;
  eval_comfort_violations: number | null;
  reward_history: Array<{ episode: number; timestep: number; reward: number }>;
  training_log: string;
  trained_at: string | null;
}

export interface VerificationHourlyPoint {
  hour_index: number;
  timestamp: string;
  occupancy_count: number;
  outdoor_temp_c: number;
  tariff_per_kwh: number;
  rbc_power_kw: number;
  ai_power_kw: number;
  rbc_cost: number;
  ai_cost: number;
  rbc_indoor_temp_c: number;
  ai_indoor_temp_c: number;
  ai_safety_decision: string;
}

export interface VerificationRun {
  id: number;
  building_id: number;
  duration_hours: number;
  baseline_controller: string;
  reporting_controller: string;
  seed: number;
  start_time: string;
  comparable: boolean;
  comparability_notes: string;
  rbc_energy_kwh: number;
  ai_energy_kwh: number;
  energy_savings_kwh: number;
  energy_savings_pct: number;
  rbc_peak_kw: number;
  ai_peak_kw: number;
  peak_demand_reduction_kw: number;
  rbc_cost: number;
  ai_cost: number;
  cost_savings: number;
  rbc_co2_kg: number;
  ai_co2_kg: number;
  co2_reduction_kg: number;
  rbc_avg_temp_c: number;
  ai_avg_temp_c: number;
  rbc_comfort_violations: number;
  ai_comfort_violations: number;
  rbc_vent_violations: number;
  ai_vent_violations: number;
  rbc_cycling_score: number;
  ai_cycling_score: number;
  forecast_mae_kw: number | null;
  methodology_notes: string;
  hourly_comparison: VerificationHourlyPoint[];
  created_at: string;
}

export interface VerificationJobStatus {
  job_id: string;
  building_id: number;
  reporting_controller: string;
  duration_hours: number;
  seed: number;
  status: 'queued' | 'running' | 'completed' | 'failed' | string;
  progress_pct: number;
  completed_steps: number;
  total_steps: number;
  deduplicated: boolean;
  verification_run_id: number | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  result: VerificationRun | null;
}

export interface ControlApprovalRequest {
  id: number;
  building_id: number;
  source_type: string;
  proposed_by_controller: string;
  current_setpoint_c: number;
  proposed_setpoint_c: number;
  proposed_ventilation_pct: number;
  override_setpoint_c: number | null;
  predicted_energy_impact_kwh: number;
  predicted_cost_impact: number;
  comfort_impact_notes: string;
  safety_decision: string;
  safety_reason: string;
  explanation: string;
  status: string;
  reviewer_email: string | null;
  decision_notes: string | null;
  reviewed_at: string | null;
  created_at: string;
}

export interface PerformanceReport {
  id: number;
  building_id: number;
  title: string;
  controller_filter: string;
  verification_run_id: number | null;
  start_date: string;
  end_date: string;
  summary: Record<string, unknown>;
  created_by_email: string;
  created_at: string;
}

export interface ExternalAdapterStatus {
  name: string;
  category: string;
  status: string;
  available: boolean;
  description: string;
  setup_instructions: string;
}
