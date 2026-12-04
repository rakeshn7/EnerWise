import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from 'react';
import { api } from '../services/api';
import { useAuth } from './useAuth';
import type { Building } from '../types/api';

interface BuildingContextValue {
  buildings: Building[];
  selectedBuilding: Building | null;
  selectedBuildingId: number | null;
  setSelectedBuildingId: (id: number) => void;
  loading: boolean;
  error: string | null;
  refreshBuildings: () => Promise<void>;
}

const BuildingContext = createContext<BuildingContextValue | undefined>(undefined);

export function BuildingProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [buildings, setBuildings] = useState<Building[]>([]);
  const [selectedBuildingId, setSelectedBuildingId] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const refreshBuildings = useCallback(async () => {
    if (!user) {
      setBuildings([]);
      setSelectedBuildingId(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await api.listBuildings();
      setBuildings(list);
      setSelectedBuildingId((prev) => {
        if (prev && list.some((b) => b.id === prev)) {
          return prev;
        }
        return list.length > 0 ? list[0].id : null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load buildings.');
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void refreshBuildings();
  }, [refreshBuildings]);

  const selectedBuilding =
    buildings.find((b) => b.id === selectedBuildingId) ?? buildings[0] ?? null;

  return (
    <BuildingContext.Provider
      value={{
        buildings,
        selectedBuilding,
        selectedBuildingId: selectedBuilding?.id ?? null,
        setSelectedBuildingId,
        loading,
        error,
        refreshBuildings,
      }}
    >
      {children}
    </BuildingContext.Provider>
  );
}

export function useBuildingContext(): BuildingContextValue {
  const ctx = useContext(BuildingContext);
  if (!ctx) {
    throw new Error('useBuildingContext must be used inside BuildingProvider');
  }
  return ctx;
}
