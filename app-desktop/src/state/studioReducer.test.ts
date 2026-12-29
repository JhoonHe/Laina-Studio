import { describe, expect, it } from 'vitest';
import { initialStudioState, MAX_EVENTS, studioReducer } from './studioReducer';
import type { Project } from '../api/client';
import type { Event, EventType } from '../types/event.generated';
import type { Job } from '../types/job.generated';

function makeProject(overrides: Partial<Project> & { id: string }): Project {
  return {
    schema_version: '1.0.0',
    title: 'Proyecto',
    topic: 'Tema',
    status: 'draft',
    storyboard: null,
    output_video_path: null,
    cover_image_path: null,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
    ...overrides,
  };
}

function makeEvent(overrides: Partial<Event> & { type: Event['type']; seq: number }): Event {
  return {
    schema_version: '1.0.0',
    event_id: 'evt-1',
    timestamp: '2026-12-26T00:00:00Z',
    message: 'evento',
    job_id: null,
    project_id: null,
    phase: null,
    progress: null,
    scene_id: null,
    payload: null,
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job> & { id: string }): Job {
  return {
    schema_version: '1.0.0',
    project_id: 'p1',
    type: 'full_pipeline',
    status: 'running',
    phase: 'tts',
    progress: 0.5,
    attempt: 1,
    max_oom_retries: 1,
    oom_retried: false,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
    ...overrides,
  };
}

const ALL_EVENT_TYPES: EventType[] = [
  'job.created',
  'job.started',
  'job.phase_changed',
  'job.progress',
  'job.oom_retry',
  'job.scene_completed',
  'job.completed',
  'job.failed',
  'job.cancelled',
  'engine.heartbeat',
  'engine.shutting_down',
];

describe('studioReducer', () => {
  it('inicializa con estado vacío', () => {
    expect(initialStudioState.connection).toBeNull();
    expect(initialStudioState.health).toBeNull();
    expect(initialStudioState.catalog).toBeNull();
    expect(initialStudioState.projects).toEqual([]);
    expect(initialStudioState.activeProject).toBeNull();
    expect(initialStudioState.jobs).toEqual([]);
    expect(initialStudioState.events).toEqual([]);
    expect(initialStudioState.wsStatus).toBe('idle');
    expect(initialStudioState.selectedSceneId).toBeNull();
    expect(initialStudioState.refreshRequestId).toBe(0);
  });

  it('maneja todos los EventType sin lanzar', () => {
    let state = initialStudioState;
    for (const type of ALL_EVENT_TYPES) {
      state = studioReducer(state, {
        type: 'EVENT_RECEIVED',
        event: makeEvent({ type, seq: 1 }),
      });
    }
    expect(state.events).toHaveLength(ALL_EVENT_TYPES.length);
  });

  it('job.scene_completed dispara un refresco', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({ type: 'job.scene_completed', seq: 1 }),
    });
    expect(state.refreshRequestId).toBe(1);
  });

  it('job.completed dispara un refresco', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({ type: 'job.completed', seq: 1 }),
    });
    expect(state.refreshRequestId).toBe(1);
  });

  it('job.oom_retry preserva fallback_profile', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.oom_retry',
        seq: 1,
        payload: { fallback_profile: 'medium/int8' },
      }),
    });
    expect(state.oomFallbackProfile).toBe('medium/int8');
  });

  it('engine.shutting_down cambia wsStatus', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({ type: 'engine.shutting_down', seq: 1 }),
    });
    expect(state.wsStatus).toBe('shutting_down');
  });

  it('engine.heartbeat actualiza timestamp y wsStatus', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({ type: 'engine.heartbeat', seq: 1, timestamp: '2026-12-26T00:00:01Z' }),
    });
    expect(state.wsStatus).toBe('connected');
    expect(state.lastHeartbeatAt).toBe('2026-12-26T00:00:01Z');
  });

  it('job.progress actualiza fase y progreso del trabajo', () => {
    const withJob = studioReducer(initialStudioState, {
      type: 'JOBS_SET',
      jobs: [makeJob({ id: 'j1', phase: 'tts', progress: 0.2 })],
    });
    const state = studioReducer(withJob, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.progress',
        seq: 1,
        job_id: 'j1',
        phase: 'transcribe',
        progress: 0.6,
      }),
    });
    expect(state.jobs[0].phase).toBe('transcribe');
    expect(state.jobs[0].progress).toBe(0.6);
  });

  it('job.started marca running al trabajo pendiente y actualiza fase y progreso', () => {
    const withJob = studioReducer(initialStudioState, {
      type: 'JOBS_SET',
      jobs: [makeJob({ id: 'j1', status: 'pending', phase: 'queued', progress: 0 })],
    });
    const state = studioReducer(withJob, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.started',
        seq: 1,
        job_id: 'j1',
        phase: 'script',
        progress: 0.1,
      }),
    });
    expect(state.jobs[0].status).toBe('running');
    expect(state.jobs[0].phase).toBe('script');
    expect(state.jobs[0].progress).toBe(0.1);
    expect(state.jobProgressById['j1']).toMatchObject({
      phase: 'script',
      progress: 0.1,
    });
  });

  it('job.phase_changed marca running al trabajo pendiente y actualiza fase y progreso', () => {
    const withJob = studioReducer(initialStudioState, {
      type: 'JOBS_SET',
      jobs: [makeJob({ id: 'j1', status: 'pending', phase: 'queued', progress: 0 })],
    });
    const state = studioReducer(withJob, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.phase_changed',
        seq: 1,
        job_id: 'j1',
        phase: 'tts',
        progress: 0.35,
      }),
    });
    expect(state.jobs[0].status).toBe('running');
    expect(state.jobs[0].phase).toBe('tts');
    expect(state.jobs[0].progress).toBe(0.35);
    expect(state.jobProgressById['j1']).toMatchObject({
      phase: 'tts',
      progress: 0.35,
    });
  });

  it('job.started no crea trabajos inexistentes y job.created conserva pending', () => {
    const missing = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({ type: 'job.started', seq: 1, job_id: 'desconocido', phase: 'tts' }),
    });
    expect(missing.jobs).toEqual([]);

    const withJob = studioReducer(initialStudioState, {
      type: 'JOBS_SET',
      jobs: [makeJob({ id: 'j1', status: 'pending', phase: 'queued', progress: 0 })],
    });
    const created = studioReducer(withJob, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.created',
        seq: 2,
        job_id: 'j1',
        phase: 'queued',
        progress: 0,
      }),
    });
    expect(created.jobs[0].status).toBe('pending');
  });

  it('job.progress guarda frame/total_frames/scene_id', () => {
    const state = studioReducer(initialStudioState, {
      type: 'EVENT_RECEIVED',
      event: makeEvent({
        type: 'job.progress',
        seq: 1,
        job_id: 'j1',
        phase: 'render',
        progress: 0.4,
        scene_id: 's2',
        payload: { frame: 120, total_frames: 300 },
      }),
    });
    expect(state.jobProgressById['j1']).toEqual({
      phase: 'render',
      progress: 0.4,
      frame: 120,
      totalFrames: 300,
      sceneId: 's2',
    });
  });

  it('acota el buffer de eventos', () => {
    let state = initialStudioState;
    for (let i = 0; i < MAX_EVENTS + 50; i += 1) {
      state = studioReducer(state, {
        type: 'EVENT_RECEIVED',
        event: makeEvent({ type: 'job.progress', seq: i }),
      });
    }
    expect(state.events).toHaveLength(MAX_EVENTS);
    expect(state.events[0].seq).toBe(50);
    expect(state.events[state.events.length - 1].seq).toBe(MAX_EVENTS + 49);
  });

  it('JOB_UPSERT añade o reemplaza un trabajo', () => {
    let state = studioReducer(initialStudioState, {
      type: 'JOB_UPSERT',
      job: makeJob({ id: 'j1' }),
    });
    state = studioReducer(state, { type: 'JOB_UPSERT', job: makeJob({ id: 'j2' }) });
    expect(state.jobs).toHaveLength(2);

    state = studioReducer(state, {
      type: 'JOB_UPSERT',
      job: makeJob({ id: 'j2', progress: 0.9 }),
    });
    expect(state.jobs).toHaveLength(2);
    expect(state.jobs.find((job) => job.id === 'j2')?.progress).toBe(0.9);
  });

  it('SCENE_SELECT y ACTIVE_PROJECT_SET actualizan el estado', () => {
    let state = studioReducer(initialStudioState, { type: 'SCENE_SELECT', sceneId: 's3' });
    expect(state.selectedSceneId).toBe('s3');

    state = studioReducer(state, { type: 'ACTIVE_PROJECT_SET', project: null });
    expect(state.activeProject).toBeNull();
  });

  it('ACTIVE_PROJECT_SET sincroniza projects y activeProject con la misma entidad', () => {
    const draft = makeProject({ id: 'p1', title: 'Original', status: 'draft' });
    let state = studioReducer(initialStudioState, {
      type: 'PROJECTS_SET',
      projects: [draft, makeProject({ id: 'p2', title: 'Otro' })],
    });
    const updated = makeProject({
      id: 'p1',
      title: 'Actualizado',
      status: 'ready',
      updated_at: '2026-12-26T01:00:00Z',
      output_video_path: 'output/video.mp4',
    });
    state = studioReducer(state, { type: 'ACTIVE_PROJECT_SET', project: updated });

    expect(state.activeProject).toBe(updated);
    expect(state.projects.find((project) => project.id === 'p1')).toBe(updated);
    expect(state.projects.find((project) => project.id === 'p1')).toEqual(state.activeProject);
  });

  it('PROJECTS_SET y PROJECT_UPSERT mantienen el proyecto activo sincronizado', () => {
    const active = makeProject({ id: 'p1', title: 'Activo', status: 'draft' });
    let state = studioReducer(initialStudioState, {
      type: 'PROJECTS_SET',
      projects: [active],
    });
    state = studioReducer(state, { type: 'ACTIVE_PROJECT_SET', project: active });

    const fromRefresh = makeProject({ id: 'p1', title: 'Refrescado', status: 'done' });
    state = studioReducer(state, {
      type: 'PROJECTS_SET',
      projects: [fromRefresh],
    });
    expect(state.activeProject).toEqual(fromRefresh);
    expect(state.activeProject).toBe(state.projects[0]);

    const upserted = makeProject({
      id: 'p1',
      title: 'Upsert',
      status: 'rendering',
      cover_image_path: 'cover.png',
    });
    state = studioReducer(state, { type: 'PROJECT_UPSERT', project: upserted });
    expect(state.activeProject).toBe(upserted);
    expect(state.projects).toHaveLength(1);
    expect(state.projects[0]).toBe(upserted);

    state = studioReducer(state, {
      type: 'PROJECTS_SET',
      projects: [makeProject({ id: 'p2', title: 'Nuevo' })],
    });
    expect(state.activeProject).toBeNull();
  });

  it('REFRESH_REQUEST incrementa y REFRESH_ACK resetea', () => {
    let state = studioReducer(initialStudioState, { type: 'REFRESH_REQUEST' });
    expect(state.refreshRequestId).toBe(1);

    state = studioReducer(state, { type: 'REFRESH_REQUEST' });
    expect(state.refreshRequestId).toBe(2);

    state = studioReducer(state, { type: 'REFRESH_ACK' });
    expect(state.refreshRequestId).toBe(0);
  });
});
