import { useEffect } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StudioProvider, useStudio } from '../../state/StudioContext';
import type { Job } from '../../types/job.generated';
import type { Event } from '../../types/event.generated';
import { JobQueuePanel } from './JobQueuePanel';
import {
  jsonResponse,
  makeJob,
  makeProject,
  MockWebSocket,
  TEST_CATALOG,
  TEST_HEALTH,
} from '../editor/testFixtures';

vi.mock('../../api/bridge', () => ({
  isTauri: () => false,
  getEngineConnection: async () => ({
    base_url: 'http://127.0.0.1:8765',
    ws_url: 'ws://127.0.0.1:8765/ws/events',
    token: 'test-session-token',
    port: 8765,
    status: 'ready',
    last_error: null,
  }),
}));

const project = makeProject({ storyboard: null });

interface JobsHarnessProps {
  progressEvent?: Event | null;
}

function JobsHarness({ progressEvent = null }: JobsHarnessProps) {
  const { dispatch } = useStudio();
  useEffect(() => {
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
    if (progressEvent) {
      dispatch({ type: 'EVENT_RECEIVED', event: progressEvent });
    }
  }, [dispatch, progressEvent]);
  return <JobQueuePanel />;
}

function installJobsFetch(options: {
  jobs: Job[];
  cancelResult?: Job;
  retryResult?: Job;
}) {
  const calls = { cancel: [] as string[], retry: [] as string[] };
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === 'string' ? input : input.toString());
    const method = (init?.method ?? 'GET').toUpperCase();
    const path = url.pathname;

    if (method === 'GET' && path === '/health') return jsonResponse(200, TEST_HEALTH);
    if (method === 'GET' && path === '/catalog') return jsonResponse(200, TEST_CATALOG);
    if (method === 'GET' && path === '/projects') {
      return jsonResponse(200, { schema_version: '1.0.0', items: [project] });
    }
    if (method === 'GET' && path === '/jobs') {
      return jsonResponse(200, { schema_version: '1.0.0', items: options.jobs });
    }

    const cancelMatch = /^\/jobs\/([^/]+)\/cancel$/.exec(path);
    if (method === 'POST' && cancelMatch) {
      calls.cancel.push(decodeURIComponent(cancelMatch[1]));
      return jsonResponse(200, options.cancelResult);
    }
    const retryMatch = /^\/jobs\/([^/]+)\/retry$/.exec(path);
    if (method === 'POST' && retryMatch) {
      calls.retry.push(decodeURIComponent(retryMatch[1]));
      return jsonResponse(200, options.retryResult);
    }

    return jsonResponse(404, {
      schema_version: '1.0.0',
      code: 'NOT_FOUND',
      message: `Ruta no simulada: ${method} ${path}`,
      details: null,
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls };
}

async function setup(options: {
  jobs: Job[];
  cancelResult?: Job;
  retryResult?: Job;
  progressEvent?: Event | null;
}) {
  const { calls } = installJobsFetch(options);
  const user = userEvent.setup();
  render(
    <StudioProvider>
      <JobsHarness progressEvent={options.progressEvent ?? null} />
    </StudioProvider>,
  );
  return { calls, user };
}

function progressEvent(overrides: Partial<Event> = {}): Event {
  return {
    schema_version: '1.0.0',
    event_id: 'evt-1',
    seq: 1,
    timestamp: '2026-12-27T08:00:00.000Z',
    type: 'job.progress',
    message: 'Renderizando',
    job_id: 'job-1',
    project_id: 'proj-1',
    phase: 'render',
    progress: 0.5,
    scene_id: 'scene-2',
    payload: { frame: 123, total_frames: 450 },
    ...overrides,
  };
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('JobQueuePanel — cola persistente en vivo', () => {
  it('muestra el trabajo activo con barra de progreso y fase actual', async () => {
    const job = makeJob({ id: 'job-1', status: 'running', phase: 'render', progress: 0.5 });
    await setup({ jobs: [job] });

    await screen.findByText('En ejecución');
    expect(screen.getByText('Fase: render')).toBeInTheDocument();
    expect(screen.getByText('50%')).toBeInTheDocument();
    const bar = screen.getByRole('progressbar', { name: 'Progreso del trabajo job-1' });
    expect(bar).toHaveAttribute('aria-valuenow', '50');
  });

  it('muestra frame/total_frames y scene_id desde el evento de progreso WS', async () => {
    const job = makeJob({ id: 'job-1', status: 'running', phase: 'render', progress: 0.5 });
    await setup({ jobs: [job], progressEvent: progressEvent() });

    await screen.findByText('En ejecución');
    expect(screen.getByText('123 / 450')).toBeInTheDocument();
    expect(screen.getByText('scene-2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Ver log de eventos/ })).toHaveTextContent(
      'Ver log de eventos (1)',
    );
  });

  it('muestra el banner de OOM con el perfil de reintento', async () => {
    const job = makeJob({
      id: 'job-1',
      status: 'running',
      phase: 'render',
      progress: 0.5,
      oom_retried: true,
      oom_fallback_profile: {
        phase: 'render',
        reason: 'Fallo de NVENC por falta de VRAM',
        render_hardware_acceleration: 'disable',
      },
    });
    await setup({ jobs: [job] });

    await screen.findByText('En ejecución');
    expect(screen.getByText('Reintento por memoria (OOM)')).toBeInTheDocument();
    expect(
      screen.getByText(/Fallo de NVENC por falta de VRAM · render por software/),
    ).toBeInTheDocument();
  });

  it('cancela un trabajo activo vía POST /jobs/{id}/cancel', async () => {
    const job = makeJob({ id: 'job-1', status: 'running', phase: 'tts', progress: 0.2 });
    const cancelled = makeJob({ id: 'job-1', status: 'cancelled', phase: 'tts', progress: 0.2 });
    const { calls, user } = await setup({ jobs: [job], cancelResult: cancelled });

    await user.click(await screen.findByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(calls.cancel).toEqual(['job-1']));
  });

  it('reintenta un trabajo fallido vía POST /jobs/{id}/retry', async () => {
    const failed = makeJob({
      id: 'job-2',
      status: 'failed',
      phase: 'render',
      progress: 1,
      error: { code: 'OOM_ERROR', message: 'Sin VRAM', phase: 'render', retriable: true },
    });
    const retried = makeJob({ id: 'job-2', status: 'pending', phase: 'queued', progress: 0 });
    const { calls, user } = await setup({ jobs: [failed], retryResult: retried });

    const toggle = await screen.findByRole('button', { name: /Historial de trabajos/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Fallido')).not.toBeInTheDocument();
    await user.click(toggle);
    expect(await screen.findByText('Fallido')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(calls.retry).toEqual(['job-2']));
  });

  it('lista el historial de trabajos finalizados al expandirlo', async () => {
    const done = makeJob({ id: 'job-3', status: 'done', phase: 'completed', progress: 1 });
    const { user } = await setup({ jobs: [done] });

    const toggle = await screen.findByRole('button', { name: /Historial de trabajos/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Completado')).not.toBeInTheDocument();

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Completado')).toBeInTheDocument();
    expect(screen.getByText('job-3')).toBeInTheDocument();
  });
});
