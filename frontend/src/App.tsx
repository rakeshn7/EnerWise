import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { LoadingState } from './components/UI';
import { AuthProvider, useAuth } from './hooks/useAuth';
import { BuildingProvider } from './hooks/useBuildingContext';
import { AppLayout } from './layouts/AppLayout';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AuthPage } from './pages/AuthPage';
import { BuildingsPage } from './pages/BuildingsPage';
import { DashboardPage } from './pages/DashboardPage';
import { EnergyVerificationPage } from './pages/EnergyVerificationPage';
import { EventsOccupancyPage } from './pages/EventsOccupancyPage';
import { ForecastPage } from './pages/ForecastPage';
import { MonitoringPage } from './pages/MonitoringPage';
import { OptimizationPage } from './pages/OptimizationPage';
import { SafetyMonitoringPage } from './pages/SafetyMonitoringPage';
import { SettingsPage } from './pages/SettingsPage';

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
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}
