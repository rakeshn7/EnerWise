import { Suspense, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Building2,
  CalendarClock,
  CheckSquare,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  X,
  ShieldCheck,
  Sliders,
  TrendingUp,
} from 'lucide-react';
import { LoadingState } from '../components/UI';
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
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const location = useLocation();

  return (
    <div className="min-h-screen bg-bg-secondary text-text-primary lg:flex">
      {/* Left Sidebar */}
      <aside
        className={`w-full shrink-0 border-b border-border-subtle bg-bg-main transition-[width] duration-200 lg:border-b-0 lg:border-r ${
          sidebarCollapsed ? 'lg:w-[72px]' : 'lg:w-64'
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-border-subtle px-4">
          {!sidebarCollapsed ? (
            <div className="min-w-0">
              <span className="text-sm font-semibold tracking-tight text-text-primary">
                EnerWise
              </span>
              <p className="truncate text-[11px] text-text-secondary">
                Smart Energy Optimization
              </p>
            </div>
          ) : (
            <span className="mx-auto text-sm font-semibold text-accent-primary">EW</span>
          )}
          <button
            type="button"
            onClick={() => setMobileNavOpen((open) => !open)}
            aria-label={mobileNavOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={mobileNavOpen}
            className="ml-auto mr-1.5 inline-flex items-center gap-1.5 rounded-md border border-border-subtle bg-bg-secondary px-2.5 py-1.5 text-xs font-medium text-text-primary lg:hidden"
          >
            {mobileNavOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            <span>Menu</span>
          </button>
          <button
            type="button"
            onClick={() => setSidebarCollapsed((c) => !c)}
            aria-label={sidebarCollapsed ? 'Expand navigation sidebar' : 'Collapse navigation sidebar'}
            title={sidebarCollapsed ? 'Expand navigation' : 'Collapse navigation'}
            className="hidden rounded p-1.5 text-text-secondary hover:bg-bg-secondary hover:text-text-primary lg:inline-flex"
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>
        </div>

        <nav
          id="primary-navigation"
          aria-label="Primary Navigation"
          className={
            mobileNavOpen
              ? 'flex flex-col gap-1 border-t border-border-subtle p-2.5 lg:border-t-0 lg:p-3'
              : 'max-lg:hidden flex flex-col gap-1 p-2.5 lg:p-3'
          }
        >
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setMobileNavOpen(false)}
              aria-label={label}
              title={sidebarCollapsed ? label : undefined}
              className={({ isActive }) =>
                `relative flex shrink-0 items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors duration-150 ${
                  sidebarCollapsed ? 'lg:justify-center lg:px-2' : ''
                } ${
                  isActive
                    ? 'bg-[#EEF4FA] text-accent-primary'
                    : 'text-text-secondary hover:bg-bg-secondary hover:text-text-primary'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  {isActive ? (
                    <span
                      aria-hidden="true"
                      className="hidden lg:block absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-accent-primary"
                    />
                  ) : null}
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className={sidebarCollapsed ? 'lg:hidden' : ''}>{label}</span>
                </>
              )}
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
              className="w-full max-w-full rounded-md border border-border-subtle bg-bg-main px-3 py-1.5 text-sm font-medium text-text-primary focus:border-accent-primary focus:outline-none sm:w-auto"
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

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:py-7">
          <div key={location.pathname} className="ew-page-enter">
            <Suspense fallback={<LoadingState message="Loading view..." />}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>
    </div>
  );
}
