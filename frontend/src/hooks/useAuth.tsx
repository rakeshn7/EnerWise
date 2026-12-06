import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from 'react';
import {
  SESSION_EXPIRED_EVENT,
  api,
  getStoredRefreshToken,
  getStoredToken,
  setStoredRefreshToken,
  setStoredToken,
} from '../services/api';
import { useToast } from '../components/Toast';
import type { User } from '../types/api';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, fullName: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(getStoredToken()));
  const { warning } = useToast();

  useEffect(() => {
    const onSessionExpired = () => {
      setUser(null);
      setLoading(false);
      warning('Session expired', 'Please sign in again.');
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, onSessionExpired);
    return () => {
      window.removeEventListener(SESSION_EXPIRED_EVENT, onSessionExpired);
    };
  }, [warning]);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setLoading(false);
      return;
    }

    let cancelled = false;
    api
      .me()
      .then((u) => {
        if (!cancelled) setUser(u);
      })
      .catch(() => {
        if (!cancelled) {
          setStoredToken(null);
          setStoredRefreshToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login(email, password);
    setStoredToken(res.access_token);
    if (res.refresh_token) {
      setStoredRefreshToken(res.refresh_token);
    }
    setUser(res.user);
  }, []);

  const register = useCallback(
    async (email: string, fullName: string, password: string) => {
      const res = await api.register(email, fullName, password);
      setStoredToken(res.access_token);
      if (res.refresh_token) {
        setStoredRefreshToken(res.refresh_token);
      }
      setUser(res.user);
    },
    []
  );

  const logout = useCallback(() => {
    const currentRefresh = getStoredRefreshToken();
    const currentAccess = getStoredToken();
    if (currentAccess) {
      void api.logout(currentRefresh).catch(() => {
        // Ignore network/token errors during local sign out
      });
    }
    setStoredToken(null);
    setStoredRefreshToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
