import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { getStoredToken, setStoredRefreshToken, setStoredToken } from '../services/api';

const MOCK_USER = {
  id: 1,
  email: 'facility.manager@enerwise.io',
  full_name: 'Alex Mercer',
  role: 'facility_manager',
  is_active: true,
  created_at: '2026-06-15T00:00:00Z',
};

const MOCK_BUILDINGS = [
  {
    id: 1,
    name: 'Skyline International Airport — Terminal 1',
    building_type: 'airport',
    location: 'Bengaluru, IN',
    capacity: 4200,
    num_zones: 4,
    floor_area_sqm: 48000,
    operating_start_hour: 0,
    operating_end_hour: 23,
    comfort_temp_min_c: 21.0,
    comfort_temp_max_c: 24.5,
    min_ventilation_pct: 35,
    hvac_capacity_kw: 950,
    hvac_cop: 3.5,
    thermal_resistance: 2.9,
    thermal_capacitance: 20,
    base_load_kw: 220,
    created_by: 1,
    created_at: '2026-06-15T00:00:00Z',
    updated_at: '2026-06-15T00:00:00Z',
    zones: [],
  },
];

const MOCK_SUMMARY = {
  building_id: 1,
  building_name: 'Skyline International Airport — Terminal 1',
  building_type: 'airport',
  period_hours: 24,
  total_energy_kwh: 11240.5,
  baseline_rbc_energy_kwh: 12180.0,
  energy_savings_kwh: 939.5,
  energy_savings_pct: 7.71,
  peak_demand_kw: 618.4,
  average_power_kw: 468.3,
  total_cost: 1940.25,
  baseline_rbc_cost: 2145.1,
  cost_savings: 204.85,
  total_co2_kg: 4721.0,
  baseline_rbc_co2_kg: 5115.6,
  co2_savings_kg: 394.6,
  grid_emission_factor: 0.42,
  current_power_kw: 492.6,
  predicted_next_hour_kw: 508.2,
  current_occupancy: 2150,
  active_controller_mode: 'MPC',
  hvac_status: 'cooling',
  safety_status: 'PASSED',
  is_simulated: true,
};

function installMockFetch(customBuildings = MOCK_BUILDINGS) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();

    if (url.endsWith('/auth/me')) {
      return new Response(JSON.stringify(MOCK_USER), { status: 200 });
    }
    if (url.endsWith('/auth/login')) {
      return new Response(
        JSON.stringify({
          access_token: 'test-jwt',
          refresh_token: 'test-refresh',
          token_type: 'bearer',
          user: MOCK_USER,
        }),
        { status: 200 }
      );
    }
    if (url.endsWith('/auth/logout')) {
      return new Response(JSON.stringify({ status: 'logged_out' }), { status: 200 });
    }
    if (url.endsWith('/buildings')) {
      return new Response(JSON.stringify(customBuildings), { status: 200 });
    }
    if (url.endsWith('/optimization/run')) {
      return new Response(
        JSON.stringify({
          id: 2,
          building_id: 1,
          requested_mode: 'MPC',
          actual_mode: 'MPC',
          fallback_triggered: false,
          fallback_reason: null,
          horizon_hours: 6,
          solver_status: 'OPTIMAL',
          objective_value: 412.5,
          predicted_energy_kwh: 2850.0,
          baseline_rbc_energy_kwh: 3120.0,
          estimated_cost: 495.2,
          baseline_rbc_cost: 552.0,
          estimated_savings_kwh: 270.0,
          estimated_savings_cost: 56.8,
          estimated_co2_saved_kg: 113.4,
          current_setpoint_c: 22.5,
          recommended_setpoint_c: 23.2,
          comfort_constraint_ok: true,
          ventilation_constraint_ok: true,
          equipment_constraint_ok: true,
          safety_status: 'PASSED',
          explanation: 'MPC pre-cooled prior to afternoon tariff peak.',
          trajectory: [],
          created_at: '2026-06-15T12:00:00Z',
        }),
        { status: 201 }
      );
    }
    if (url.includes('/reports/') && url.includes('/download?format=csv')) {
      return new Response('col1,col2\n1,2\n', {
        status: 200,
        headers: { 'Content-Type': 'text/csv' },
      });
    }
    if (url.includes('/reports/') && url.includes('/download?format=pdf')) {
      return new Response('%PDF-1.4\n', {
        status: 200,
        headers: { 'Content-Type': 'application/pdf' },
      });
    }
    if (url.includes('/monitoring/current/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          building_name: customBuildings[0].name,
          building_type: 'airport',
          data_source_label: 'Simulated Telemetry (No physical BMS sensors connected)',
          is_simulated: true,
          simulation_status: 'stopped',
          current_reading: {
            id: 1,
            building_id: 1,
            zone_id: null,
            zone_key: 'building',
            recorded_at: '2026-06-15T12:00:00Z',
            indoor_temp_c: 23.1,
            outdoor_temp_c: 31.4,
            humidity_pct: 52,
            co2_ppm: 540,
            occupancy_count: 2150,
            hvac_setpoint_c: 23.0,
            hvac_status: 'cooling',
            hvac_power_kw: 310.2,
            total_power_kw: 492.6,
            tariff_per_kwh: 0.16,
            is_simulated: true,
          },
          latest_event_label: null,
          comfort_temp_min_c: 21,
          comfort_temp_max_c: 24.5,
          safety_status: 'PASSED',
          active_controller_mode: 'MPC',
          zone_breakdown: [
            {
              zone_id: 1,
              zone_code: 'T1-CONC',
              zone_name: 'Main Terminal Concourse',
              zone_type: 'terminal_concourse',
              indoor_temp_c: 23.2,
              occupancy_count: 890,
              capacity: 1600,
              ventilation_pct: 52.4,
              hvac_power_kw: 122.4,
            },
            {
              zone_id: 2,
              zone_code: 'T1-SEC',
              zone_name: 'Security Screening Hall',
              zone_type: 'security_checkpoint',
              indoor_temp_c: 22.6,
              occupancy_count: 520,
              capacity: 900,
              ventilation_pct: 61.8,
              hvac_power_kw: 68.5,
            },
            {
              zone_id: 3,
              zone_code: 'T1-GATE',
              zone_name: 'Departure Gates A1-A18',
              zone_type: 'boarding_gates',
              indoor_temp_c: 23.0,
              occupancy_count: 540,
              capacity: 1100,
              ventilation_pct: 48.2,
              hvac_power_kw: 84.1,
            },
            {
              zone_id: 4,
              zone_code: 'T1-BAG',
              zone_name: 'Baggage Claim & Customs',
              zone_type: 'baggage_claim',
              indoor_temp_c: 23.4,
              occupancy_count: 200,
              capacity: 600,
              ventilation_pct: 37.9,
              hvac_power_kw: 35.2,
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes('/monitoring/occupancy/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          building_type: 'airport',
          capacity: 4200,
          historical_events: [],
          upcoming_occupancy: [],
        }),
        { status: 200 }
      );
    }
    if (url.includes('/analytics/summary/')) {
      return new Response(JSON.stringify(MOCK_SUMMARY), { status: 200 });
    }
    if (url.includes('/analytics/energy/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          records_count: 1,
          hourly_points: [
            {
              recorded_at: '2026-06-15T12:00:00Z',
              power_kw: 492.6,
              energy_kwh: 492.6,
              hvac_power_kw: 310.2,
              non_hvac_power_kw: 182.4,
              baseline_rbc_energy_kwh: 528.0,
              energy_cost: 78.8,
              baseline_rbc_cost: 84.5,
              co2_emissions_kg: 206.9,
              baseline_rbc_co2_kg: 221.8,
              tariff_per_kwh: 0.16,
              controller_mode: 'MPC',
            },
          ],
          daily_points: [],
        }),
        { status: 200 }
      );
    }
    if (url.includes('/monitoring/history/')) {
      return new Response(
        JSON.stringify([
          {
            id: 1,
            building_id: 1,
            zone_id: null,
            zone_key: 'building',
            recorded_at: '2026-06-15T12:00:00Z',
            indoor_temp_c: 23.1,
            outdoor_temp_c: 31.4,
            humidity_pct: 52,
            co2_ppm: 540,
            occupancy_count: 2150,
            hvac_setpoint_c: 23.0,
            hvac_status: 'cooling',
            hvac_power_kw: 310.2,
            total_power_kw: 492.6,
            tariff_per_kwh: 0.16,
            is_simulated: true,
          },
        ]),
        { status: 200 }
      );
    }
    if (url.includes('/forecast/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          run_batch_id: 'b1',
          horizon_hours: 12,
          model_name: 'lightgbm_regressor',
          generated_at: '2026-06-15T12:00:00Z',
          mae_kw: 14.2,
          rmse_kw: 18.6,
          mape_pct: 3.1,
          training_samples_used: 70,
          points: [
            {
              id: 1,
              target_timestamp: '2026-06-15T13:00:00Z',
              predicted_kw: 508.2,
              lower_bound_kw: 485.0,
              upper_bound_kw: 531.4,
              actual_kw: null,
              predicted_outdoor_temp_c: 32.0,
              predicted_occupancy: 2300,
              tariff_per_kwh: 0.16,
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes('/optimization/history/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          runs: [
            {
              id: 1,
              building_id: 1,
              requested_mode: 'MPC',
              actual_mode: 'MPC',
              fallback_triggered: false,
              fallback_reason: null,
              horizon_hours: 6,
              solver_status: 'OPTIMAL',
              objective_value: 412.5,
              predicted_energy_kwh: 2850.0,
              baseline_rbc_energy_kwh: 3120.0,
              estimated_cost: 495.2,
              baseline_rbc_cost: 552.0,
              estimated_savings_kwh: 270.0,
              estimated_savings_cost: 56.8,
              estimated_co2_saved_kg: 113.4,
              current_setpoint_c: 22.5,
              recommended_setpoint_c: 23.2,
              comfort_constraint_ok: true,
              ventilation_constraint_ok: true,
              equipment_constraint_ok: true,
              safety_status: 'PASSED',
              explanation: 'MPC pre-cooled prior to afternoon tariff peak.',
              trajectory: [],
              created_at: '2026-06-15T12:00:00Z',
            },
          ],
          control_actions: [
            {
              id: 1,
              building_id: 1,
              optimization_run_id: 1,
              controller_type: 'MPC',
              current_setpoint_c: 22.5,
              recommended_setpoint_c: 23.2,
              applied_setpoint_c: 23.2,
              hvac_mode: 'cooling',
              ventilation_pct: 48,
              predicted_demand_kw: 475.0,
              estimated_cost: 82.5,
              comfort_constraint_ok: true,
              ventilation_constraint_ok: true,
              equipment_constraint_ok: true,
              safety_status: 'PASSED',
              reason: 'MPC pre-cooled prior to afternoon tariff peak.',
              created_at: '2026-06-15T12:00:00Z',
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.includes('/alerts/')) {
      return new Response(
        JSON.stringify([
          {
            id: 1,
            building_id: 1,
            severity: 'info',
            category: 'simulation',
            title: 'Evening Flight Wave Pre-Cooling Scheduled',
            message: 'All thermal comfort constraints satisfied.',
            is_resolved: false,
            resolved_at: null,
            created_at: '2026-06-15T12:00:00Z',
          },
        ]),
        { status: 200 }
      );
    }

    if (url.includes('/settings/')) {
      return new Response(
        JSON.stringify({
          id: 1,
          building_id: 1,
          temp_min_c: 21.0,
          temp_max_c: 24.5,
          humidity_min_pct: 35,
          humidity_max_pct: 60,
          ventilation_min_pct: 35,
          hvac_min_setpoint_c: 18,
          hvac_max_setpoint_c: 27,
          hvac_max_power_kw: 950,
          electricity_tariff_per_kwh: 0.16,
          peak_tariff_per_kwh: 0.25,
          off_peak_tariff_per_kwh: 0.11,
          grid_emission_factor_kg_per_kwh: 0.42,
          active_controller_mode: 'MPC',
          mpc_horizon_hours: 6,
          simulation_speed: 1.0,
          notify_comfort_breach: true,
          notify_high_demand: true,
          notify_safety_fallback: true,
          high_demand_threshold_kw: 850,
          preconditioning_enabled: true,
          preconditioning_mode: 'automatic',
          require_human_approval: false,
          max_setpoint_step_c: 2.5,
          updated_at: '2026-06-15T12:00:00Z',
        }),
        { status: 200 }
      );
    }
    if (url.includes('/rl/status')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          dependencies_available: true,
          is_trained: false,
          algorithm: 'SAC',
          latest_run_id: null,
          status: 'not_trained',
          model_path: null,
          mean_reward: null,
          std_reward: null,
          eval_mean_energy_kwh: null,
          eval_comfort_violations: null,
          reward_history: [],
          training_log: 'No trained SAC policy found.',
          trained_at: null,
        }),
        { status: 200 }
      );
    }
    if (url.includes('/approvals')) {
      return new Response(
        JSON.stringify([
          {
            id: 10,
            building_id: 1,
            source_type: 'PRECONDITIONING',
            proposed_by_controller: 'PRECONDITIONING_ENGINE',
            current_setpoint_c: 22.8,
            proposed_setpoint_c: 21.6,
            proposed_ventilation_pct: 40,
            override_setpoint_c: null,
            predicted_energy_impact_kwh: -42.5,
            predicted_cost_impact: -10.5,
            comfort_impact_notes: 'Within 21.0-24.5 C',
            safety_decision: 'PERMITTED',
            safety_reason: 'All limits satisfied',
            explanation: 'Pre-cool concourse ahead of flight arrival surge.',
            status: 'pending',
            reviewer_email: null,
            decision_notes: null,
            reviewed_at: null,
            created_at: '2026-06-15T12:00:00Z',
          },
        ]),
        { status: 200 }
      );
    }
    if (url.includes('/verification/history/')) {
      return new Response(
        JSON.stringify([
          {
            id: 5,
            building_id: 1,
            duration_hours: 24,
            baseline_controller: 'RBC',
            reporting_controller: 'HYBRID',
            seed: 42,
            start_time: '2026-06-15T00:00:00Z',
            comparable: true,
            comparability_notes: 'Fair counterfactual comparison verified.',
            rbc_energy_kwh: 12180.0,
            ai_energy_kwh: 11240.5,
            energy_savings_kwh: 939.5,
            energy_savings_pct: 7.71,
            rbc_peak_kw: 680.0,
            ai_peak_kw: 618.4,
            peak_demand_reduction_kw: 61.6,
            rbc_cost: 2145.1,
            ai_cost: 1940.25,
            cost_savings: 204.85,
            rbc_co2_kg: 5115.6,
            ai_co2_kg: 4721.0,
            co2_reduction_kg: 394.6,
            rbc_avg_temp_c: 22.9,
            ai_avg_temp_c: 23.1,
            rbc_comfort_violations: 0,
            ai_comfort_violations: 0,
            rbc_vent_violations: 0,
            ai_vent_violations: 0,
            rbc_cycling_score: 4.2,
            ai_cycling_score: 3.1,
            forecast_mae_kw: 14.2,
            methodology_notes: 'IPMVP-Inspired Counterfactual Simulation Twin.',
            hourly_comparison: [],
            created_at: '2026-06-15T12:00:00Z',
          },
        ]),
        { status: 200 }
      );
    }
    if (url.includes('/safety/status/')) {
      return new Response(
        JSON.stringify({
          building_id: 1,
          total_checks: 12,
          permitted_count: 10,
          corrected_count: 2,
          rejected_or_fallback_count: 0,
          latest_decision: 'PERMITTED',
          latest_reason: 'All limits satisfied.',
          configured_bounds: {
            temp_min_c: 21,
            temp_max_c: 24.5,
            ventilation_min_pct: 35,
            hvac_min_setpoint_c: 18,
            hvac_max_setpoint_c: 27,
            hvac_max_power_kw: 950,
            max_setpoint_step_c: 2.5,
          },
        }),
        { status: 200 }
      );
    }
    if (url.includes('/safety/history/')) {
      return new Response(JSON.stringify([]), { status: 200 });
    }
    if (url.includes('/reports/')) {
      return new Response(
        JSON.stringify([
          {
            id: 1,
            building_id: 1,
            title: 'Airport Verification Report',
            controller_filter: 'ALL',
            verification_run_id: 5,
            start_date: '2026-06-12T00:00:00Z',
            end_date: '2026-06-15T00:00:00Z',
            summary: {},
            created_by_email: 'facility.manager@enerwise.io',
            created_at: '2026-06-15T12:00:00Z',
          },
        ]),
        { status: 200 }
      );
    }
    if (url.includes('/events/') || url.includes('/preconditioning/history/')) {
      return new Response(JSON.stringify([]), { status: 200 });
    }
    if (url.includes('/integrations/status')) {
      return new Response(JSON.stringify({ adapters: [], public_dataset_schemas: {} }), { status: 200 });
    }

    return new Response(JSON.stringify({}), { status: 200 });
  });
}

describe('Smart Energy Optimization Agent Frontend', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
    vi.stubEnv('VITE_DEV_DEMO_EMAIL', '');
    vi.stubEnv('VITE_DEV_DEMO_PASSWORD', '');
    window.history.pushState({}, '', '/');
  });

  it('redirects unauthenticated visitors to login without exposing demo credentials and supports sign in / registration', async () => {
    const fetchSpy = installMockFetch();
    render(<App />);

    expect(
      await screen.findByRole('heading', { name: /Smart Energy Optimization Agent/i })
    ).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: /Use demo/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/Seeded Hackathon Demo Account/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/EnerWiseDemo2026!/i)).not.toBeInTheDocument();

    const user = userEvent.setup();

    await user.click(screen.getByRole('button', { name: /Create account/i }));
    expect(screen.getByLabelText(/Full Name/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Create operator account/i })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^Sign in$/i }));
    await user.type(screen.getByLabelText(/Email Address/i), 'operator@company.com');
    await user.type(screen.getByLabelText(/Password/i), 'StrongPass123!');
    await user.click(screen.getByRole('button', { name: /Sign in to workspace/i }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('/auth/login'),
        expect.objectContaining({ method: 'POST' })
      );
    });
    expect(
      await screen.findByRole('heading', { name: /Facility Energy Overview/i })
    ).toBeInTheDocument();
  });

  it('renders the enterprise dashboard, sidebar navigation, and backend metrics when authenticated', async () => {
    setStoredToken('valid-token');
    installMockFetch();

    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: /Facility Energy Overview/i },
        { timeout: 5000 }
      )
    ).toBeInTheDocument();

    const expectedNavLabels = [
      'Dashboard',
      'Buildings',
      'Live Monitoring',
      'Energy Forecast',
      'HVAC Optimization',
      'Events & Occupancy',
      'Safety Monitoring',
      'Energy Verification',
      'Analytics & Reports',
      'Settings',
    ];

    for (const label of expectedNavLabels) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument();
    }

    await waitFor(() => {
      expect(screen.getByText('492.6')).toBeInTheDocument();
      expect(screen.getByText('508.2')).toBeInTheDocument();
      expect(screen.getByText('$1,940.25')).toBeInTheDocument();
      expect(screen.getByText('4,721')).toBeInTheDocument();
      expect(screen.getByText('2,150')).toBeInTheDocument();
      expect(
        screen.getByText(/MPC pre-cooled prior to afternoon tariff peak/i)
      ).toBeInTheDocument();
    });
  });

  it('navigates to HVAC Optimization and displays recommended temperature and safety checks', async () => {
    setStoredToken('valid-token');
    installMockFetch();
    const user = userEvent.setup();

    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });

    await user.click(screen.getByRole('link', { name: 'HVAC Optimization' }));
    expect(
      await screen.findByRole('heading', { name: 'HVAC Optimization' })
    ).toBeInTheDocument();

    const tempMatches = await screen.findAllByText('23.2 °C');
    expect(tempMatches.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Comfort OK')).toBeInTheDocument();
    expect(screen.getByText('Ventilation OK')).toBeInTheDocument();

    // Switch to RL Training and Human Approval tabs
    await user.click(screen.getByRole('button', { name: /Reinforcement Learning Training/i }));
    expect(
      await screen.findByRole('heading', {
        name: /Soft Actor-Critic \(SAC\) Reinforcement Learning Pipeline/i,
      })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Human Approval Center/i }));
    expect(await screen.findByText(/Pre-cool concourse ahead of flight arrival surge/i)).toBeInTheDocument();

    // Navigate to Energy Verification Twin
    await user.click(screen.getByRole('link', { name: 'Energy Verification' }));
    expect(await screen.findByText('Fair Comparison Verified')).toBeInTheDocument();
    expect(screen.getAllByText(/939.5 kWh/i).length).toBeGreaterThanOrEqual(1);
  });

  it('navigates all sidebar pages, toggles collapse, blocks XSS, and shows toast & report downloads', async () => {
    setStoredToken('valid-token');
    const xssBuilding = [
      {
        ...MOCK_BUILDINGS[0],
        name: 'Terminal <script>window.__xss=1</script> West',
      },
    ];
    const fetchSpy = installMockFetch(xssBuilding);
    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:enerwise-test');
    const revokeObjectUrlSpy = vi
      .spyOn(URL, 'revokeObjectURL')
      .mockImplementation(() => undefined);

    const user = userEvent.setup();
    render(<App />);

    expect(
      await screen.findByRole(
        'heading',
        { name: /Facility Energy Overview/i },
        { timeout: 5000 }
      )
    ).toBeInTheDocument();

    // Ensure unsafe building name is rendered safely as text, never injected as a <script>
    expect(document.querySelectorAll('script').length).toBe(0);
    const xssRenderedMatches = await screen.findAllByText(
      /Terminal <script>window\.__xss=1<\/script> West/i
    );
    expect(xssRenderedMatches.length).toBeGreaterThanOrEqual(1);

    // Collapse & expand sidebar cleanly
    const collapseBtn = screen.getByRole('button', { name: /Collapse navigation sidebar/i });
    await user.click(collapseBtn);
    expect(
      screen.getByRole('button', { name: /Expand navigation sidebar/i })
    ).toBeInTheDocument();

    // Walk remaining sections cleanly
    const routesToCheck: Array<[string, RegExp]> = [
      ['Buildings', /Building Management/i],
      ['Live Monitoring', /Live Monitoring/i],
      ['Energy Forecast', /Energy Forecast/i],
      ['Events & Occupancy', /Events & Occupancy/i],
      ['Safety Monitoring', /Safety Monitoring/i],
      ['Settings', /^Settings$/i],
    ];
    for (const [linkLabel, headingRegex] of routesToCheck) {
      await user.click(screen.getByRole('link', { name: linkLabel }));
      expect(await screen.findByRole('heading', { name: headingRegex })).toBeInTheDocument();
    }

    // Trigger optimization to verify Toast feedback appears
    await user.click(screen.getByRole('link', { name: 'HVAC Optimization' }));
    const runBtn = await screen.findByRole('button', { name: /Run Hybrid MPC \+ RL/i });
    await user.click(runBtn);
    expect(await screen.findByText(/Optimization Complete/i)).toBeInTheDocument();

    // Navigate to Analytics & Reports and test CSV download action
    await user.click(screen.getByRole('link', { name: 'Analytics & Reports' }));
    const csvButtons = await screen.findAllByRole('button', { name: /CSV/i });
    await user.click(csvButtons[0]);
    await waitFor(() => {
      expect(createObjectUrlSpy).toHaveBeenCalled();
      expect(revokeObjectUrlSpy).toHaveBeenCalled();
    });

    // Sign out triggers backend revocation endpoint
    await user.click(screen.getByRole('button', { name: /Sign out/i }));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('/auth/logout'),
        expect.objectContaining({ method: 'POST' })
      );
    });
  });

  it('toggles compact mobile navigation menu and auto-closes after selection', async () => {
    setStoredToken('valid-token');
    installMockFetch();
    const user = userEvent.setup();

    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });

    const toggleOpen = screen.getByRole('button', { name: /Open navigation menu/i });
    expect(toggleOpen).toHaveAttribute('aria-expanded', 'false');

    await user.click(toggleOpen);
    const toggleClose = screen.getByRole('button', { name: /Close navigation menu/i });
    expect(toggleClose).toHaveAttribute('aria-expanded', 'true');

    await user.click(screen.getByRole('link', { name: 'Buildings' }));
    expect(await screen.findByRole('heading', { name: /Building Management/i })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Open navigation menu/i })
    ).toHaveAttribute('aria-expanded', 'false');
  });

  it('handles expired auth sessions by attempting refresh and returning cleanly to login on 401', async () => {
    setStoredToken('expired-jwt');
    setStoredRefreshToken('expired-refresh');

    const baseFetch = installMockFetch();
    const originalImpl = baseFetch.getMockImplementation();
    baseFetch.mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/optimization/run')) {
        return new Response(JSON.stringify({ detail: 'Token expired' }), { status: 401 });
      }
      if (url.endsWith('/auth/refresh')) {
        return new Response(JSON.stringify({ detail: 'Invalid refresh token' }), { status: 401 });
      }
      return originalImpl!(input, init);
    });

    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });

    await user.click(screen.getByRole('link', { name: 'HVAC Optimization' }));
    const runBtn = await screen.findByRole('button', { name: /Run Hybrid MPC \+ RL/i });
    await user.click(runBtn);

    expect(await screen.findByText(/Session expired/i)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: /Sign in to workspace/i })).toBeInTheDocument();
    expect(getStoredToken()).toBeNull();
  });

  it('polls background verification jobs with progress, prevents duplicate submissions, and displays completion', async () => {
    setStoredToken('valid-token');
    const baseFetch = installMockFetch();
    const originalImpl = baseFetch.getMockImplementation();

    let postCount = 0;
    let pollCount = 0;
    baseFetch.mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/verification/jobs')) {
        postCount += 1;
        return new Response(
          JSON.stringify({
            job_id: 'job-uuid-123',
            building_id: 1,
            reporting_controller: 'HYBRID',
            duration_hours: 24,
            seed: 42,
            status: 'running',
            progress_pct: 25,
            completed_steps: 6,
            total_steps: 24,
            deduplicated: false,
            verification_run_id: null,
            error_message: null,
            created_at: '2026-06-15T12:00:00Z',
            started_at: '2026-06-15T12:00:00Z',
            completed_at: null,
            result: null,
          }),
          { status: 202 }
        );
      }
      if (url.endsWith('/verification/jobs/job-uuid-123')) {
        pollCount += 1;
        const done = pollCount >= 2;
        return new Response(
          JSON.stringify({
            job_id: 'job-uuid-123',
            building_id: 1,
            reporting_controller: 'HYBRID',
            duration_hours: 24,
            seed: 42,
            status: done ? 'completed' : 'running',
            progress_pct: done ? 100 : 63,
            completed_steps: done ? 24 : 15,
            total_steps: 24,
            deduplicated: false,
            verification_run_id: done ? 6 : null,
            error_message: null,
            created_at: '2026-06-15T12:00:00Z',
            started_at: '2026-06-15T12:00:00Z',
            completed_at: done ? '2026-06-15T12:00:01Z' : null,
            result: done
              ? {
                  id: 6,
                  building_id: 1,
                  duration_hours: 24,
                  baseline_controller: 'RBC',
                  reporting_controller: 'HYBRID',
                  seed: 42,
                  start_time: '2026-06-15T00:00:00Z',
                  comparable: true,
                  comparability_notes: 'Fair counterfactual comparison verified.',
                  rbc_energy_kwh: 12000.0,
                  ai_energy_kwh: 10980.0,
                  energy_savings_kwh: 1020.0,
                  energy_savings_pct: 8.5,
                  rbc_peak_kw: 680.0,
                  ai_peak_kw: 610.0,
                  peak_demand_reduction_kw: 70.0,
                  rbc_cost: 2100.0,
                  ai_cost: 1890.0,
                  cost_savings: 210.0,
                  rbc_co2_kg: 5040.0,
                  ai_co2_kg: 4611.6,
                  co2_reduction_kg: 428.4,
                  rbc_avg_temp_c: 22.9,
                  ai_avg_temp_c: 23.0,
                  rbc_comfort_violations: 0,
                  ai_comfort_violations: 0,
                  rbc_vent_violations: 0,
                  ai_vent_violations: 0,
                  rbc_cycling_score: 4.1,
                  ai_cycling_score: 2.9,
                  forecast_mae_kw: 14.2,
                  methodology_notes: 'IPMVP-Inspired Counterfactual Simulation Twin.',
                  hourly_comparison: [],
                  created_at: '2026-06-15T12:00:01Z',
                }
              : null,
          }),
          { status: 200 }
        );
      }
      return originalImpl!(input, init);
    });

    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });

    await user.click(screen.getByRole('link', { name: 'Energy Verification' }));
    const runTwinBtn = await screen.findByRole('button', { name: /Run Verification Twin/i });

    await user.click(runTwinBtn);
    await user.click(runTwinBtn); // second click while in-flight must be ignored

    expect(await screen.findByText(/25%/i)).toBeInTheDocument();
    expect(await screen.findByText(/Verification twin completed/i, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(postCount).toBe(1);
    expect(await screen.findByText(/1,020\.0 kWh/i)).toBeInTheDocument();
  });

  it('translates Failed to fetch transport errors and failed verification jobs cleanly', async () => {
    setStoredToken('valid-token');
    const baseFetch = installMockFetch();
    const originalImpl = baseFetch.getMockImplementation();

    let callNum = 0;
    baseFetch.mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/verification/jobs')) {
        callNum += 1;
        if (callNum === 1) {
          throw new TypeError('Failed to fetch');
        }
        return new Response(
          JSON.stringify({
            job_id: 'job-fail-1',
            building_id: 1,
            reporting_controller: 'HYBRID',
            duration_hours: 24,
            seed: 42,
            status: 'failed',
            progress_pct: 0,
            completed_steps: 0,
            total_steps: 24,
            deduplicated: false,
            verification_run_id: null,
            error_message: 'Simulation aborted safely due to invalid bounds.',
            created_at: '2026-06-15T12:00:00Z',
            started_at: '2026-06-15T12:00:00Z',
            completed_at: '2026-06-15T12:00:00Z',
            result: null,
          }),
          { status: 202 }
        );
      }
      return originalImpl!(input, init);
    });

    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });
    await user.click(screen.getByRole('link', { name: 'Energy Verification' }));

    const runTwinBtn = await screen.findByRole('button', { name: /Run Verification Twin/i });
    await user.click(runTwinBtn);
    expect(
      await screen.findByText(/Unable to reach the EnerWise backend/i)
    ).toBeInTheDocument();

    await user.click(runTwinBtn);
    expect(
      await screen.findByText(/Simulation aborted safely due to invalid bounds/i)
    ).toBeInTheDocument();
  });

  it('releases submission lock and renders error if a completed job omits its result payload', async () => {
    setStoredToken('valid-token');
    const baseFetch = installMockFetch();
    const originalImpl = baseFetch.getMockImplementation();

    let postCount = 0;
    baseFetch.mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/verification/jobs')) {
        postCount += 1;
        return new Response(
          JSON.stringify({
            job_id: `job-null-result-${postCount}`,
            building_id: 1,
            reporting_controller: 'HYBRID',
            duration_hours: 24,
            seed: 42,
            status: 'completed',
            progress_pct: 100,
            completed_steps: 24,
            total_steps: 24,
            deduplicated: false,
            verification_run_id: null,
            error_message: null,
            created_at: '2026-06-15T12:00:00Z',
            started_at: '2026-06-15T12:00:00Z',
            completed_at: '2026-06-15T12:00:00Z',
            result: null,
          }),
          { status: 202 }
        );
      }
      return originalImpl!(input, init);
    });

    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });
    await user.click(screen.getByRole('link', { name: 'Energy Verification' }));

    const runTwinBtn = await screen.findByRole('button', { name: /Run Verification Twin/i });
    await user.click(runTwinBtn);

    expect(
      await screen.findByText(/finished without returning a result payload/i)
    ).toBeInTheDocument();
    expect(runTwinBtn).toBeEnabled();

    await user.click(runTwinBtn);
    await waitFor(() => expect(postCount).toBe(2));
  });

  it('shows Use demo in development when dev env credentials exist and autofills only', async () => {
    vi.stubEnv('DEV', true);
    vi.stubEnv('PROD', false);
    vi.stubEnv('VITE_DEV_DEMO_EMAIL', 'dev.operator@example.com');
    vi.stubEnv('VITE_DEV_DEMO_PASSWORD', 'LocalDevAutofill99!');
    const fetchSpy = installMockFetch();
    const user = userEvent.setup();

    render(<App />);
    expect(
      await screen.findByRole('heading', { name: /Smart Energy Optimization Agent/i })
    ).toBeInTheDocument();

    expect(screen.getByText(/Seeded Hackathon Demo Account/i)).toBeInTheDocument();
    const demoBtn = screen.getByRole('button', { name: /Use demo/i });

    // Switch to register mode first to verify Use demo returns to Sign in and only autofills
    await user.click(screen.getByRole('button', { name: /Create account/i }));
    await user.click(demoBtn);

    expect(screen.getByLabelText(/Email Address/i)).toHaveValue('dev.operator@example.com');
    expect(screen.getByLabelText(/Password/i)).toHaveValue('LocalDevAutofill99!');
    expect(screen.getByRole('button', { name: /Sign in to workspace/i })).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining('/auth/login'),
      expect.anything()
    );
  });

  it('hides Use demo when either development credential is missing', async () => {
    vi.stubEnv('DEV', true);
    vi.stubEnv('PROD', false);
    vi.stubEnv('VITE_DEV_DEMO_EMAIL', 'only.email@example.com');
    vi.stubEnv('VITE_DEV_DEMO_PASSWORD', '');
    installMockFetch();

    render(<App />);
    expect(
      await screen.findByRole('heading', { name: /Smart Energy Optimization Agent/i })
    ).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: /Use demo/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/Seeded Hackathon Demo Account/i)).not.toBeInTheDocument();
  });

  it('excludes the Use demo button and credentials in production builds', async () => {
    vi.stubEnv('DEV', false);
    vi.stubEnv('PROD', true);
    vi.stubEnv('VITE_DEV_DEMO_EMAIL', 'prod-check@example.com');
    vi.stubEnv('VITE_DEV_DEMO_PASSWORD', 'ProdCheckSecret999!');
    installMockFetch();

    render(<App />);
    expect(
      await screen.findByRole('heading', { name: /Smart Energy Optimization Agent/i })
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Use demo/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/Seeded Hackathon Demo Account/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/prod-check@example\.com/i)).not.toBeInTheDocument();
  });

  it('displays distinct airport zone telemetry rows on Live Monitoring', async () => {
    setStoredToken('valid-token');
    installMockFetch();
    const user = userEvent.setup();

    render(<App />);
    await screen.findByRole('heading', { name: /Facility Energy Overview/i });

    await user.click(screen.getByRole('link', { name: 'Live Monitoring' }));
    expect(await screen.findByText('Main Terminal Concourse')).toBeInTheDocument();
    expect(screen.getByText('Security Screening Hall')).toBeInTheDocument();
    expect(screen.getByText('Departure Gates A1-A18')).toBeInTheDocument();
    expect(screen.getByText('Baggage Claim & Customs')).toBeInTheDocument();
    expect(screen.getByText('890')).toBeInTheDocument();
    expect(screen.getByText('520')).toBeInTheDocument();
    expect(screen.getByText('540')).toBeInTheDocument();
    expect(screen.getByText('200')).toBeInTheDocument();
    expect(screen.getByText('52.4%')).toBeInTheDocument();
    expect(screen.getByText('61.8%')).toBeInTheDocument();
    expect(screen.getByText('48.2%')).toBeInTheDocument();
    expect(screen.getByText('37.9%')).toBeInTheDocument();
    expect(screen.getByText('122.4 kW')).toBeInTheDocument();
  });
});
