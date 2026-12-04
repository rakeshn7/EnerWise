import React from 'react';
import { AlertCircle, ArrowRight, CheckCircle2, Info } from 'lucide-react';

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 border-b border-border-subtle pb-5 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-text-primary">
          {title}
        </h1>
        <p className="mt-1 text-sm text-text-secondary">{description}</p>
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function SectionCard({
  title,
  subtitle,
  rightSlot,
  children,
  className = '',
}: {
  title: string;
  subtitle?: string;
  rightSlot?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`ew-card-enter rounded-md border border-border-subtle bg-bg-main p-5 transition-colors duration-150 ${className}`}
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-text-primary">{title}</h2>
          {subtitle ? (
            <p className="mt-0.5 text-xs text-text-secondary">{subtitle}</p>
          ) : null}
        </div>
        {rightSlot}
      </div>
      {children}
    </section>
  );
}

export function StatusBadge({
  tone = 'neutral',
  children,
}: {
  tone?: 'neutral' | 'primary' | 'success' | 'warning' | 'danger';
  children: React.ReactNode;
}) {
  const styles: Record<string, string> = {
    neutral: 'border-border-subtle bg-bg-secondary text-text-secondary',
    primary: 'border-[#C7D7EA] bg-[#EEF4FA] text-[#315E91]',
    success: 'border-[#C1E0D4] bg-[#EDF7F3] text-[#32856A]',
    warning: 'border-[#F3D79B] bg-[#FEF9EC] text-[#92400E]',
    danger: 'border-[#F2C3C0] bg-[#FEF2F2] text-[#B42318]',
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-medium ${styles[tone]}`}
    >
      {children}
    </span>
  );
}

export function LoadingState({ message = 'Loading facility data...' }: { message?: string }) {
  return (
    <div className="rounded-md border border-border-subtle bg-bg-secondary px-6 py-10 text-center text-sm text-text-secondary">
      {message}
    </div>
  );
}

export function ErrorBanner({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="mb-5 flex items-center justify-between gap-3 rounded-md border border-[#F2C3C0] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B42318]"
    >
      <div className="flex items-center gap-2">
        <AlertCircle className="h-4 w-4 shrink-0" />
        <span>{message}</span>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="rounded border border-[#F2C3C0] bg-white px-2.5 py-1 text-xs font-medium text-[#B42318] hover:bg-[#FEF2F2]"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-md border border-border-subtle bg-bg-secondary px-6 py-10 text-center">
      <Info className="mx-auto mb-2 h-5 w-5 text-text-secondary" />
      <p className="text-sm font-medium text-text-primary">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-xs text-text-secondary">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function SystemArchitectureDiagram({
  activeMode,
}: {
  activeMode?: string;
}) {
  const steps = [
    {
      title: '1. Input & Forecast',
      desc: 'Sensors, weather, Flight/PMS events & Predicted Energy Demand (6–24h)',
    },
    {
      title: '2. Pre-Conditioning',
      desc: 'Detects occupancy surges and tariff windows to pre-cool selected zones',
    },
    {
      title: '3. Hybrid MPC + RL',
      desc:
        activeMode === 'RBC'
          ? 'Rule-Based Control (RBC) baseline active'
          : activeMode === 'RL'
          ? 'Trained SAC Reinforcement Learning policy active'
          : activeMode === 'HYBRID'
          ? 'Constrained MPC + trained SAC RL adaptive control'
          : 'Constrained Model Predictive Control (MPC) optimizer',
    },
    {
      title: '4. Safety Shield',
      desc: 'Independent deterministic check enforces comfort, ventilation & equipment bounds',
    },
    {
      title: '5. Verification Twin',
      desc: 'Counterfactual RBC vs AI twin verifies Energy Savings, cost & CO₂',
    },
  ];

  return (
    <div className="py-1">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:flex lg:items-stretch lg:justify-between">
        {steps.map((step, idx) => (
          <React.Fragment key={step.title}>
            <div className="flex-1 rounded-md border border-border-subtle bg-bg-secondary p-3">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-text-primary">
                {idx === 3 ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-accent-success" />
                ) : null}
                <span>{step.title}</span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-text-secondary">
                {step.desc}
              </p>
            </div>
            {idx < steps.length - 1 ? (
              <div className="hidden items-center justify-center text-text-secondary lg:flex">
                <ArrowRight className="h-4 w-4" />
              </div>
            ) : null}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}
