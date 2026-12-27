import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
} from 'react';
import { getEngineConnection, type EngineConnection } from '../api/bridge';
import { StudioApiClient } from '../api/client';
import { WsClient, type WsStatus } from '../api/wsClient';
import {
  initialStudioState,
  studioReducer,
  type StudioAction,
  type StudioState,
} from './studioReducer';

export interface StudioContextValue {
  state: StudioState;
  dispatch: Dispatch<StudioAction>;
  client: StudioApiClient | null;
  refresh: () => Promise<void>;
  selectScene: (sceneId: string | null) => void;
  setActiveProject: (project: StudioState['activeProject']) => void;
  setWsStatus: (status: WsStatus) => void;
}

const StudioContext = createContext<StudioContextValue | null>(null);

export function StudioProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(studioReducer, initialStudioState);
  const [client, setClient] = useState<StudioApiClient | null>(null);

  const clientRef = useRef<StudioApiClient | null>(null);
  const wsRef = useRef<WsClient | null>(null);
  const activeProjectIdRef = useRef<string | null>(null);
  const refreshInFlightRef = useRef(false);

  useEffect(() => {
    activeProjectIdRef.current = state.activeProject?.id ?? null;
  }, [state.activeProject]);

  const refresh = useCallback(async () => {
    const apiClient = clientRef.current;
    if (!apiClient || refreshInFlightRef.current) return;
    refreshInFlightRef.current = true;
    try {
      const activeProjectId = activeProjectIdRef.current;
      const [jobsResult, healthResult, projectResult] = await Promise.allSettled([
        apiClient.listJobs(),
        apiClient.getHealth(),
        activeProjectId ? apiClient.getProject(activeProjectId) : Promise.resolve(null),
      ]);
      if (jobsResult.status === 'fulfilled') {
        dispatch({ type: 'JOBS_SET', jobs: jobsResult.value.items });
      }
      if (healthResult.status === 'fulfilled') {
        dispatch({ type: 'HEALTH_SET', health: healthResult.value });
      }
      if (projectResult.status === 'fulfilled' && projectResult.value) {
        dispatch({ type: 'ACTIVE_PROJECT_SET', project: projectResult.value });
      }
    } finally {
      refreshInFlightRef.current = false;
      dispatch({ type: 'REFRESH_ACK' });
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let ws: WsClient | null = null;

    void (async () => {
      const connection: EngineConnection = await getEngineConnection();
      if (cancelled) return;

      dispatch({ type: 'CONNECTION_SET', connection });

      if (connection.status !== 'ready' || !connection.base_url || !connection.token) {
        dispatch({
          type: 'WS_STATUS_SET',
          status: connection.status === 'error' ? 'closed' : 'connecting',
        });
        return;
      }

      const apiClient = new StudioApiClient({
        baseUrl: connection.base_url,
        token: connection.token,
      });
      clientRef.current = apiClient;
      setClient(apiClient);

      try {
        const [catalog, projects, jobs, health] = await Promise.all([
          apiClient.getCatalog(),
          apiClient.listProjects(),
          apiClient.listJobs(),
          apiClient.getHealth(),
        ]);
        if (cancelled) return;
        dispatch({ type: 'CATALOG_SET', catalog });
        dispatch({ type: 'PROJECTS_SET', projects: projects.items });
        dispatch({ type: 'JOBS_SET', jobs: jobs.items });
        dispatch({ type: 'HEALTH_SET', health });
      } catch {
        // No fatal: el WebSocket y los refrescos pueden rehidratar el estado.
      }

      if (cancelled) return;
      ws = new WsClient({
        wsUrl: connection.ws_url,
        token: connection.token,
        onEvent: (event) => dispatch({ type: 'EVENT_RECEIVED', event }),
        onStatusChange: (status) => dispatch({ type: 'WS_STATUS_SET', status }),
        onReconnect: () => dispatch({ type: 'REFRESH_REQUEST' }),
      });
      wsRef.current = ws;
      ws.connect();
    })();

    return () => {
      cancelled = true;
      ws?.close();
      wsRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (state.refreshRequestId === 0) return;
    void refresh();
  }, [state.refreshRequestId, refresh]);

  const selectScene = useCallback((sceneId: string | null) => {
    dispatch({ type: 'SCENE_SELECT', sceneId });
  }, []);

  const setActiveProject = useCallback((project: StudioState['activeProject']) => {
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
  }, []);

  const setWsStatus = useCallback((status: WsStatus) => {
    dispatch({ type: 'WS_STATUS_SET', status });
  }, []);

  const value = useMemo<StudioContextValue>(
    () => ({ state, dispatch, client, refresh, selectScene, setActiveProject, setWsStatus }),
    [state, client, refresh, selectScene, setActiveProject, setWsStatus],
  );

  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
}

export function useStudio(): StudioContextValue {
  const context = useContext(StudioContext);
  if (!context) {
    throw new Error('useStudio debe usarse dentro de <StudioProvider>');
  }
  return context;
}
