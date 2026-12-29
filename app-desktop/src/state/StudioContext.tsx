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
      const [jobsResult, healthResult, projectsResult, projectResult] =
        await Promise.allSettled([
          apiClient.listJobs(),
          apiClient.getHealth(),
          apiClient.listProjects(),
          activeProjectId ? apiClient.getProject(activeProjectId) : Promise.resolve(null),
        ]);
      if (jobsResult.status === 'fulfilled') {
        dispatch({ type: 'JOBS_SET', jobs: jobsResult.value.items });
      }
      if (healthResult.status === 'fulfilled') {
        dispatch({ type: 'HEALTH_SET', health: healthResult.value });
      }
      if (projectsResult.status === 'fulfilled') {
        dispatch({ type: 'PROJECTS_SET', projects: projectsResult.value.items });
      }
      if (projectResult.status === 'fulfilled' && projectResult.value) {
        dispatch({ type: 'ACTIVE_PROJECT_SET', project: projectResult.value });
      }
    } finally {
      refreshInFlightRef.current = false;
      dispatch({ type: 'REFRESH_ACK' });
    }
  }, []);

  const connectionGenerationRef = useRef(0);
  const activeConnectionKeyRef = useRef<string | null>(null);

  const openConnection = useCallback((connection: EngineConnection) => {
    const key = `${connection.base_url}|${connection.token}`;
    if (activeConnectionKeyRef.current === key) return;
    activeConnectionKeyRef.current = key;
    const generation = ++connectionGenerationRef.current;
    const isStale = () => connectionGenerationRef.current !== generation;

    wsRef.current?.close();
    wsRef.current = null;

    const apiClient = new StudioApiClient({
      baseUrl: connection.base_url,
      token: connection.token,
    });
    clientRef.current = apiClient;
    setClient(apiClient);

    void (async () => {
      try {
        const [catalog, projects, jobs, health] = await Promise.all([
          apiClient.getCatalog(),
          apiClient.listProjects(),
          apiClient.listJobs(),
          apiClient.getHealth(),
        ]);
        if (isStale()) return;
        dispatch({ type: 'CATALOG_SET', catalog });
        dispatch({ type: 'PROJECTS_SET', projects: projects.items });
        dispatch({ type: 'JOBS_SET', jobs: jobs.items });
        dispatch({ type: 'HEALTH_SET', health });
      } catch {
        // No fatal: el WebSocket y los refrescos pueden rehidratar el estado.
      }

      if (isStale()) return;
      const ws = new WsClient({
        wsUrl: connection.ws_url,
        token: connection.token,
        onEvent: (event) => dispatch({ type: 'EVENT_RECEIVED', event }),
        onStatusChange: (status) => dispatch({ type: 'WS_STATUS_SET', status }),
        onReconnect: () => dispatch({ type: 'REFRESH_REQUEST' }),
      });
      wsRef.current = ws;
      ws.connect();
    })();
  }, []);

  // El host Rust arranca el motor en segundo plano: consultamos el estado hasta
  // que el handshake termine (ready) o falle (error). Antes se leía una sola vez
  // y, si el motor aún estaba en `starting`, la UI quedaba desconectada para siempre.
  useEffect(() => {
    let cancelled = false;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;
    const startedAt = Date.now();
    const startupBudgetMs = 30_000;

    async function pollConnection() {
      let connection: EngineConnection;
      try {
        connection = await getEngineConnection();
      } catch (err) {
        if (cancelled) return;
        connection = {
          base_url: '',
          ws_url: '',
          token: '',
          port: 0,
          status: 'error',
          last_error: err instanceof Error ? err.message : String(err),
        };
      }
      if (cancelled) return;

      dispatch({ type: 'CONNECTION_SET', connection });

      if (connection.status === 'ready' && connection.base_url && connection.token) {
        openConnection(connection);
        return;
      }
      if (connection.status === 'error') {
        dispatch({ type: 'WS_STATUS_SET', status: 'closed' });
        return;
      }
      if (Date.now() - startedAt >= startupBudgetMs) {
        dispatch({
          type: 'CONNECTION_SET',
          connection: {
            ...connection,
            status: 'error',
            last_error:
              connection.last_error ??
              'Tiempo de espera agotado esperando a que el motor local esté listo.',
          },
        });
        dispatch({ type: 'WS_STATUS_SET', status: 'closed' });
        return;
      }

      dispatch({ type: 'WS_STATUS_SET', status: 'connecting' });
      pollTimer = setTimeout(() => {
        void pollConnection();
      }, 250);
    }

    void pollConnection();

    return () => {
      cancelled = true;
      if (pollTimer) clearTimeout(pollTimer);
      connectionGenerationRef.current += 1;
      activeConnectionKeyRef.current = null;
      wsRef.current?.close();
      wsRef.current = null;
      clientRef.current = null;
    };
  }, [openConnection]);

  // Reinicio desde Diagnóstico: nueva conexión `ready` con otro puerto/token.
  const readyConnectionKey =
    state.connection &&
    state.connection.status === 'ready' &&
    state.connection.base_url &&
    state.connection.token
      ? `${state.connection.base_url}|${state.connection.token}`
      : null;

  useEffect(() => {
    if (!readyConnectionKey || !state.connection) return;
    openConnection(state.connection);
  }, [readyConnectionKey, state.connection, openConnection]);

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
