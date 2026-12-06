import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../services/api';
import { useAuth } from '../hooks/useAuth';

function getDevDemoCredentials(): { email: string; password: string } | null {
  if (import.meta.env.DEV !== true) {
    return null;
  }
  const rawEmail = import.meta.env.VITE_DEV_DEMO_EMAIL;
  const rawPassword = import.meta.env.VITE_DEV_DEMO_PASSWORD;
  const demoEmail = typeof rawEmail === 'string' ? rawEmail.trim() : '';
  const demoPassword = typeof rawPassword === 'string' ? rawPassword : '';
  if (!demoEmail || !demoPassword) {
    return null;
  }
  return { email: demoEmail, password: demoPassword };
}

export function AuthPage() {
  const { login, register } = useAuth();
  const navigate = useNavigate();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const devDemoCredentials = getDevDemoCredentials();

  const fillDemoAccount = () => {
    if (import.meta.env.DEV !== true || !devDemoCredentials) {
      return;
    }
    setMode('login');
    setEmail(devDemoCredentials.email);
    setPassword(devDemoCredentials.password);
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!email.trim() || !password) {
      setError('Please enter both email and password.');
      return;
    }
    if (mode === 'register' && fullName.trim().length < 2) {
      setError('Please enter your full name (at least 2 characters).');
      return;
    }
    if (mode === 'register' && password.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }

    setSubmitting(true);
    try {
      if (mode === 'login') {
        await login(email.trim(), password);
      } else {
        await register(email.trim(), fullName.trim(), password);
      }
      navigate('/', { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Authentication failed. Please check your credentials.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg-secondary px-4 py-12">
      <div className="w-full max-w-md rounded-md border border-border-subtle bg-bg-main p-7">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wide text-accent-primary">
            EnerWise Platform
          </p>
          <h1 className="mt-1 text-xl font-semibold text-text-primary">
            Smart Energy Optimization Agent
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Sign in to monitor building operations, forecast demand, and manage HVAC control.
          </p>
        </div>

        <div className="mb-5 grid grid-cols-2 rounded-md border border-border-subtle bg-bg-secondary p-1">
          <button
            type="button"
            onClick={() => {
              setMode('login');
              setError(null);
            }}
            className={`rounded py-1.5 text-sm font-medium transition-colors ${
              mode === 'login'
                ? 'bg-bg-main text-text-primary shadow-sm'
                : 'text-text-secondary hover:text-text-primary'
            }`}
          >
            Sign in
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('register');
              setError(null);
            }}
            className={`rounded py-1.5 text-sm font-medium transition-colors ${
              mode === 'register'
                ? 'bg-bg-main text-text-primary shadow-sm'
                : 'text-text-secondary hover:text-text-primary'
            }`}
          >
            Create account
          </button>
        </div>

        {error ? (
          <div
            role="alert"
            className="mb-4 rounded border border-[#F2C3C0] bg-[#FEF2F2] px-3 py-2 text-xs text-[#B42318]"
          >
            {error}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === 'register' ? (
            <div>
              <label
                htmlFor="full-name"
                className="block text-xs font-medium text-text-primary"
              >
                Full Name
              </label>
              <input
                id="full-name"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Alex Mercer"
                className="mt-1 w-full rounded-md border border-border-subtle px-3 py-2 text-sm text-text-primary focus:border-accent-primary focus:outline-none"
                required
              />
            </div>
          ) : null}

          <div>
            <label
              htmlFor="email"
              className="block text-xs font-medium text-text-primary"
            >
              Email Address
            </label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="operator@company.com"
              className="mt-1 w-full rounded-md border border-border-subtle px-3 py-2 text-sm text-text-primary focus:border-accent-primary focus:outline-none"
              required
            />
          </div>

          <div>
            <label
              htmlFor="password"
              className="block text-xs font-medium text-text-primary"
            >
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              className="mt-1 w-full rounded-md border border-border-subtle px-3 py-2 text-sm text-text-primary focus:border-accent-primary focus:outline-none"
              required
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-accent-primary px-4 py-2 text-sm font-medium text-white hover:bg-[#264C76] disabled:opacity-60"
          >
            {submitting
              ? 'Processing...'
              : mode === 'login'
              ? 'Sign in to workspace'
              : 'Create operator account'}
          </button>
        </form>

        {import.meta.env.DEV === true && devDemoCredentials ? (
          <div className="mt-6 rounded-md border border-border-subtle bg-bg-secondary p-3.5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <p className="text-xs font-medium text-text-primary">
                  Seeded Hackathon Demo Account
                </p>
                <p className="mt-0.5 text-[11px] text-text-secondary">
                  {devDemoCredentials.email} (local dev autofill)
                </p>
              </div>
              <button
                type="button"
                onClick={fillDemoAccount}
                className="shrink-0 rounded border border-border-subtle bg-bg-main px-2.5 py-1 text-xs font-medium text-accent-primary hover:bg-[#EEF4FA]"
              >
                Use demo
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
