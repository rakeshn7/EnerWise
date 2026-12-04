import { NavLink, Outlet } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Building2,
  CalendarClock,
  CheckSquare,
  LayoutDashboard,
  LogOut,
  Settings,
  ShieldCheck,
  Sliders,
  TrendingUp,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useBuildingContext } from '../hooks/useBuildingContext';
import { formatBuildingType } from '../utils/formatters';

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/buildings', label: 'Buildings', icon: Building2 },
  { to: '/monitoring', label: 'Live Monitoring', icon: Activity },
  { to: '/forecast', label: 'Energy Forecast', icon: TrendingUp },
  { to: '/optimization', label: 'HVAC Optimization', icon: Sliders },
  { to: '/events', label: 'Events & Occupancy', icon: CalendarClock },
  { to: '/safety', label: 'Safety Monitoring', icon: ShieldCheck },
  { to: '/verification', label: 'Energy Verification', icon: CheckSquare },
  { to: '/analytics', label: 'Analytics & Reports', icon: BarChart3 },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export function AppLayout() {
  const { user, logout } = useAuth();
  const { buildings, selectedBuildingId, setSelectedBuildingId, selectedBuilding } =
    useBuildingContext();

  return (
    <div className="min-h-screen bg-bg-secondary text-text-primary lg:flex">
      {/* Left Sidebar */}
      <aside className="w-full shrink-0 border-b border-border-subtle bg-bg-main lg:w-64 lg:border-b-0 lg:border-r">
        <div className="flex h-14 items-center border-b border-border-subtle px-5">
          <div>
            <span className="text-sm font-semibold tracking-tight text-text-primary">
              EnerWise
            </span>
            <p className="text-[11px] text-text-secondary">
              Smart Energy Optimization
            </p>
          </div>
        </div>

        <nav className="flex gap-1 overflow-x-auto p-3 lg:flex-col lg:overflow-visible">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex shrink-0 items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-[#EEF4FA] text-accent-primary'
                    : 'text-text-secondary hover:bg-bg-secondary hover:text-text-primary'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </aside>

      {/* Main Content Shell */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-bg-main px-6 py-3">
          <div className="flex flex-wrap items-center gap-3">
            <label
              htmlFor="active-building-select"
              className="text-xs font-medium text-text-secondary"
            >
              Active Building
            </label>
            <select
              id="active-building-select"
              value={selectedBuildingId ?? ''}
              onChange={(e) => setSelectedBuildingId(Number(e.target.value))}
              className="rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-sm font-medium text-text-primary focus:border-accent-primary focus:outline-none"
            >
              {buildings.length === 0 ? (
                <option value="">No buildings configured</option>
              ) : (
                buildings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({formatBuildingType(b.building_type)})
                  </option>
                ))
              )}
            </select>
            {selectedBuilding ? (
              <span className="rounded border border-border-subtle bg-bg-secondary px-2 py-0.5 text-xs text-text-secondary">
                Simulated Environment
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-4">
            {user ? (
              <div className="text-right">
                <p className="text-xs font-medium text-text-primary">
                  {user.full_name}
                </p>
                <p className="text-[11px] text-text-secondary">{user.email}</p>
              </div>
            ) : null}
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-xs font-medium text-text-primary hover:bg-bg-secondary"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Sign out</span>
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-7">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
