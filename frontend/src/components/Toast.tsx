import React, { createContext, useCallback, useContext, useState } from 'react';
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';

type ToastTone = 'success' | 'info' | 'warning' | 'error';

interface ToastItem {
  id: number;
  title: string;
  description?: string;
  tone: ToastTone;
}

interface ToastContextValue {
  notify: (opts: { title: string; description?: string; tone?: ToastTone }) => void;
  success: (title: string, description?: string) => void;
  info: (title: string, description?: string) => void;
  warning: (title: string, description?: string) => void;
  error: (title: string, description?: string) => void;
}

const ToastContext = createContext<ToastContextValue | undefined>(undefined);

let nextToastId = 1;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const notify = useCallback(
    ({
      title,
      description,
      tone = 'info',
    }: {
      title: string;
      description?: string;
      tone?: ToastTone;
    }) => {
      const id = nextToastId++;
      setToasts((prev) => [...prev.slice(-3), { id, title, description, tone }]);
      window.setTimeout(() => dismiss(id), 4500);
    },
    [dismiss]
  );

  const success = useCallback(
    (title: string, description?: string) => notify({ title, description, tone: 'success' }),
    [notify]
  );
  const info = useCallback(
    (title: string, description?: string) => notify({ title, description, tone: 'info' }),
    [notify]
  );
  const warning = useCallback(
    (title: string, description?: string) => notify({ title, description, tone: 'warning' }),
    [notify]
  );
  const error = useCallback(
    (title: string, description?: string) => notify({ title, description, tone: 'error' }),
    [notify]
  );

  const toneStyles: Record<ToastTone, string> = {
    success: 'border-[#C1E0D4] bg-white text-[#202B3C]',
    info: 'border-[#C7D7EA] bg-white text-[#202B3C]',
    warning: 'border-[#F3D79B] bg-[#FEF9EC] text-[#92400E]',
    error: 'border-[#F2C3C0] bg-[#FEF2F2] text-[#B42318]',
  };

  return (
    <ToastContext.Provider value={{ notify, success, info, warning, error }}>
      {children}
      <div
        aria-live="polite"
        aria-label="Notifications"
        className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
      >
        {toasts.map((item) => (
          <div
            key={item.id}
            role="status"
            className={`ew-toast-enter pointer-events-auto flex items-start justify-between gap-3 rounded-md border px-3.5 py-3 shadow-sm ${toneStyles[item.tone]}`}
          >
            <div className="flex items-start gap-2.5">
              {item.tone === 'success' ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#32856A]" />
              ) : item.tone === 'error' || item.tone === 'warning' ? (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#315E91]" />
              )}
              <div>
                <p className="text-xs font-semibold">{item.title}</p>
                {item.description ? (
                  <p className="mt-0.5 text-xs text-text-secondary">{item.description}</p>
                ) : null}
              </div>
            </div>
            <button
              type="button"
              onClick={() => dismiss(item.id)}
              aria-label="Dismiss notification"
              className="rounded p-0.5 text-text-secondary hover:bg-bg-secondary hover:text-text-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error('useToast must be used inside ToastProvider');
  }
  return ctx;
}
