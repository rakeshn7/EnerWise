import React, { Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ToastProvider } from './components/Toast';
import { LoadingState } from './components/UI';
import { AuthProvider, useAuth } from './hooks/useAuth';
import { BuildingProvider } from './hooks/useBuildingContext';
import { AppLayout } from './layouts/AppLayout';

const AnalyticsPage = React.lazy(() =>
  import('./pages/AnalyticsPage').then((m) => ({ default: m.AnalyticsPage }))
);
const AuthPage = React.lazy(() =>
  import('./pages/AuthPage').then((m) => ({ default: m.AuthPage }))
);
const BuildingsPage = React.lazy(() =>
  import('./pages/BuildingsPage').then((m) => ({ default: m.BuildingsPage }))
);
const DashboardPage = React.lazy(() =>
  import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage }))
);
const EnergyVerificationPage = React.lazy(() =>
  import('./pages/EnergyVerificationPage').then((m) => ({
    default: m.EnergyVerificationPage,
  }))
);
const EventsOccupancyPage = React.lazy(() =>
  import('./pages/EventsOccupancyPage').then((m) => ({
    default: m.EventsOccupancyPage,
  }))
);
const ForecastPage = React.lazy(() =>
  import('./pages/ForecastPage').then((m) => ({ default: m.ForecastPage }))
);
const MonitoringPage = React.lazy(() =>
  import('./pages/MonitoringPage').then((m) => ({ default: m.MonitoringPage }))
);
const OptimizationPage = React.lazy(() =>
  import('./pages/OptimizationPage').then((m) => ({
    default: m.OptimizationPage,
  }))
);
const SafetyMonitoringPage = React.lazy(() =>
  import('./pages/SafetyMonitoringPage').then((m) => ({
    default: m.SafetyMonitoringPage,
  }))
);
const SettingsPage = React.lazy(() =>
  import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage }))
);

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-bg-secondary px-4">
        <LoadingState message="Verifying operator session..." />
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

export function AppRoutes() {
  const { user } = useAuth();
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-bg-secondary px-4">
          <LoadingState message="Loading facility workspace..." />
        </div>
      }
    >
      <Routes>
        <Route
          path="/login"
          element={user ? <Navigate to="/" replace /> : <AuthPage />}
        />
        <Route
          element={
            <ProtectedRoute>
              <BuildingProvider>
                <AppLayout />
              </BuildingProvider>
            </ProtectedRoute>
          }
        >
          <Route path="/" element={<DashboardPage />} />
          <Route path="/buildings" element={<BuildingsPage />} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/forecast" element={<ForecastPage />} />
          <Route path="/optimization" element={<OptimizationPage />} />
          <Route path="/events" element={<EventsOccupancyPage />} />
          <Route path="/safety" element={<SafetyMonitoringPage />} />
          <Route path="/verification" element={<EnergyVerificationPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </ToastProvider>
  );
}
