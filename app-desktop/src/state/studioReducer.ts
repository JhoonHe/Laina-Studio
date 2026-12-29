import type { EngineConnection } from '../api/bridge';
import type { HealthResponse, CatalogResponse, Project } from '../api/client';
import type { WsStatus } from '../api/wsClient';
import type { Event, EventPhase } from '../types/event.generated';
import type { Job } from '../types/job.generated';

/** Tamaño máximo del buffer de eventos WebSocket. */
export const MAX_EVENTS = 200;

/** Progreso transitorio por trabajo derivado de eventos `job.progress`. */
export interface JobProgressInfo {
  phase: EventPhase | null;
  progress: number | null;
  frame: number | null;
  totalFrames: number | null;
  sceneId: string | null;
}

export interface StudioState {
  connection: EngineConnection | null;
  health: HealthResponse | null;
  catalog: CatalogResponse | null;
  projects: Project[];
  activeProject: Project | null;
  jobs: Job[];
  jobProgressById: Record<string, JobProgressInfo>;
  events: Event[];
  wsStatus: WsStatus;
  selectedSceneId: string | null;
  oomFallbackProfile: string | null;
  lastHeartbeatAt: string | null;
  /** 0 = sin refresco pendiente; >0 indica al contexto que debe rehidratar. */
  refreshRequestId: number;
}

export type StudioAction =
  | { type: 'CONNECTION_SET'; connection: EngineConnection | null }
  | { type: 'HEALTH_SET'; health: HealthResponse | null }
  | { type: 'CATALOG_SET'; catalog: CatalogResponse | null }
  | { type: 'PROJECTS_SET'; projects: Project[] }
  | { type: 'PROJECT_UPSERT'; project: Project }
  | { type: 'ACTIVE_PROJECT_SET'; project: Project | null }
  | { type: 'JOBS_SET'; jobs: Job[] }
  | { type: 'JOB_UPSERT'; job: Job }
  | { type: 'EVENT_RECEIVED'; event: Event }
  | { type: 'WS_STATUS_SET'; status: WsStatus }
  | { type: 'SCENE_SELECT'; sceneId: string | null }
  | { type: 'REFRESH_REQUEST' }
  | { type: 'REFRESH_ACK' };

export const initialStudioState: StudioState = {
  connection: null,
  health: null,
  catalog: null,
  projects: [],
  activeProject: null,
  jobs: [],
  jobProgressById: {},
  events: [],
  wsStatus: 'idle',
  selectedSceneId: null,
  oomFallbackProfile: null,
  lastHeartbeatAt: null,
  refreshRequestId: 0,
};

function upsertJob(jobs: Job[], job: Job): Job[] {
  const index = jobs.findIndex((candidate) => candidate.id === job.id);
  if (index === -1) return [job, ...jobs];
  const next = jobs.slice();
  next[index] = job;
  return next;
}

/** Mantiene `projects` y `activeProject` sincronizados con el mismo objeto. */
function upsertProject(projects: Project[], project: Project): Project[] {
  const index = projects.findIndex((candidate) => candidate.id === project.id);
  if (index === -1) return [...projects, project];
  const next = projects.slice();
  next[index] = project;
  return next;
}

function updateJobPhaseProgress(jobs: Job[], event: Event): Job[] {
  if (!event.job_id) return jobs;
  let changed = false;
  const next = jobs.map((job) => {
    if (job.id !== event.job_id) return job;
    const phase = event.phase ?? job.phase;
    const progress = event.progress ?? job.progress;
    if (phase === job.phase && progress === job.progress) return job;
    changed = true;
    return { ...job, phase, progress };
  });
  return changed ? next : jobs;
}

function updateJobProgress(
  map: Record<string, JobProgressInfo>,
  event: Event,
): Record<string, JobProgressInfo> {
  if (!event.job_id) return map;
  const prev = map[event.job_id];
  return {
    ...map,
    [event.job_id]: {
      phase: event.phase ?? prev?.phase ?? null,
      progress: event.progress ?? prev?.progress ?? null,
      frame: event.payload?.frame ?? prev?.frame ?? null,
      totalFrames: event.payload?.total_frames ?? prev?.totalFrames ?? null,
      sceneId: event.scene_id ?? prev?.sceneId ?? null,
    },
  };
}

function markJobRunning(jobs: Job[], jobId: string | null | undefined): Job[] {
  if (!jobId) return jobs;
  let changed = false;
  const next = jobs.map((job) => {
    if (job.id !== jobId || job.status === 'running') return job;
    changed = true;
    return { ...job, status: 'running' as const };
  });
  return changed ? next : jobs;
}

function markJobOomRetried(jobs: Job[], jobId: string | null | undefined): Job[] {
  if (!jobId) return jobs;
  let changed = false;
  const next = jobs.map((job) => {
    if (job.id !== jobId || job.oom_retried) return job;
    changed = true;
    return { ...job, oom_retried: true };
  });
  return changed ? next : jobs;
}

function applyEvent(state: StudioState, event: Event): StudioState {
  const events = [...state.events, event];
  if (events.length > MAX_EVENTS) {
    events.splice(0, events.length - MAX_EVENTS);
  }

  let jobs = state.jobs;
  let jobProgressById = state.jobProgressById;
  let wsStatus = state.wsStatus;
  let oomFallbackProfile = state.oomFallbackProfile;
  let lastHeartbeatAt = state.lastHeartbeatAt;
  let refreshRequestId = state.refreshRequestId;

  switch (event.type) {
    case 'job.created':
    case 'job.progress': {
      jobs = updateJobPhaseProgress(jobs, event);
      jobProgressById = updateJobProgress(jobProgressById, event);
      break;
    }
    case 'job.started':
    case 'job.phase_changed': {
      jobs = updateJobPhaseProgress(jobs, event);
      jobs = markJobRunning(jobs, event.job_id);
      jobProgressById = updateJobProgress(jobProgressById, event);
      break;
    }
    case 'job.oom_retry': {
      oomFallbackProfile = event.payload?.fallback_profile ?? null;
      jobs = markJobOomRetried(jobs, event.job_id);
      break;
    }
    case 'job.scene_completed':
    case 'job.completed':
    case 'job.failed':
    case 'job.cancelled': {
      refreshRequestId = state.refreshRequestId + 1;
      break;
    }
    case 'engine.heartbeat': {
      lastHeartbeatAt = event.timestamp;
      wsStatus = 'connected';
      break;
    }
    case 'engine.shutting_down': {
      wsStatus = 'shutting_down';
      break;
    }
    default:
      break;
  }

  return {
    ...state,
    events,
    jobs,
    jobProgressById,
    wsStatus,
    oomFallbackProfile,
    lastHeartbeatAt,
    refreshRequestId,
  };
}

export function studioReducer(state: StudioState, action: StudioAction): StudioState {
  switch (action.type) {
    case 'CONNECTION_SET':
      return { ...state, connection: action.connection };
    case 'HEALTH_SET':
      return { ...state, health: action.health };
    case 'CATALOG_SET':
      return { ...state, catalog: action.catalog };
    case 'PROJECTS_SET': {
      const activeProject = state.activeProject
        ? action.projects.find((project) => project.id === state.activeProject?.id) ?? null
        : null;
      return { ...state, projects: action.projects, activeProject };
    }
    case 'PROJECT_UPSERT':
      return {
        ...state,
        projects: upsertProject(state.projects, action.project),
        activeProject:
          state.activeProject?.id === action.project.id
            ? action.project
            : state.activeProject,
      };
    case 'ACTIVE_PROJECT_SET':
      if (action.project === null) {
        return { ...state, activeProject: null };
      }
      return {
        ...state,
        projects: upsertProject(state.projects, action.project),
        activeProject: action.project,
      };
    case 'JOBS_SET':
      return { ...state, jobs: action.jobs };
    case 'JOB_UPSERT':
      return { ...state, jobs: upsertJob(state.jobs, action.job) };
    case 'EVENT_RECEIVED':
      return applyEvent(state, action.event);
    case 'WS_STATUS_SET':
      return { ...state, wsStatus: action.status };
    case 'SCENE_SELECT':
      return { ...state, selectedSceneId: action.sceneId };
    case 'REFRESH_REQUEST':
      return { ...state, refreshRequestId: state.refreshRequestId + 1 };
    case 'REFRESH_ACK':
      return { ...state, refreshRequestId: 0 };
    default:
      return state;
  }
}
