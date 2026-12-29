import { useEffect } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StudioProvider, useStudio } from '../../state/StudioContext';
import type { Event } from '../../types/event.generated';
import { EventLogDrawer } from './EventLogDrawer';
import { MockWebSocket } from '../editor/testFixtures';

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

function makeEvent(overrides: Partial<Event> = {}): Event {
  return {
    schema_version: '1.0.0',
    event_id: 'evt-1',
    seq: 1,
    timestamp: '2026-12-27T08:00:00.000Z',
    type: 'job.started',
    message: 'Trabajo iniciado',
    job_id: 'job-1',
    project_id: 'proj-1',
    phase: 'tts',
    progress: 0,
    scene_id: null,
    payload: null,
    ...overrides,
  };
}

function DrawerHarness({ events, open }: { events: Event[]; open: boolean }) {
  const { dispatch } = useStudio();
  useEffect(() => {
    for (const event of events) dispatch({ type: 'EVENT_RECEIVED', event });
  }, [dispatch, events]);
  return <EventLogDrawer open={open} onClose={() => {}} />;
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', MockWebSocket);
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: false,
      status: 404,
      headers: new Headers(),
      text: async () => JSON.stringify({ code: 'NOT_FOUND', message: 'no' }),
    })),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('EventLogDrawer — log colapsable de eventos /ws/events', () => {
  it('no se renderiza cuando está cerrado', () => {
    render(
      <StudioProvider>
        <DrawerHarness events={[makeEvent()]} open={false} />
      </StudioProvider>,
    );
    expect(screen.queryByRole('dialog', { name: 'Log de eventos' })).not.toBeInTheDocument();
  });

  it('muestra los eventos en orden inverso (más reciente primero)', () => {
    const first = makeEvent({ event_id: 'evt-1', seq: 1, type: 'job.started', message: 'Primero' });
    const second = makeEvent({ event_id: 'evt-2', seq: 2, type: 'job.progress', message: 'Segundo' });
    render(
      <StudioProvider>
        <DrawerHarness events={[first, second]} open={true} />
      </StudioProvider>,
    );

    const list = screen.getByRole('list', { name: 'Lista de eventos' });
    const items = list.querySelectorAll('li');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Segundo');
    expect(items[1]).toHaveTextContent('Primero');
    expect(items[0]).toHaveTextContent('job.progress');
  });

  it('expande un evento para mostrar el detalle JSON', async () => {
    const user = userEvent.setup();
    const event = makeEvent({
      type: 'job.progress',
      message: 'Renderizando',
      payload: { frame: 120, total_frames: 450, fallback_profile: null },
    });
    render(
      <StudioProvider>
        <DrawerHarness events={[event]} open={true} />
      </StudioProvider>,
    );

    const toggle = screen.getByRole('button', { name: /Renderizando/ });
    await user.click(toggle);

    expect(screen.getByText(/"type": "job.progress"/)).toBeInTheDocument();
  });

  it('muestra un mensaje cuando no hay eventos', () => {
    render(
      <StudioProvider>
        <DrawerHarness events={[]} open={true} />
      </StudioProvider>,
    );
    expect(screen.getByText('Aún no hay eventos del motor.')).toBeInTheDocument();
  });

  it('filtra eventos por trabajos, errores y heartbeat', async () => {
    const user = userEvent.setup();
    const events = [
      makeEvent({ event_id: 'evt-job', seq: 1, type: 'job.progress', message: 'Progreso' }),
      makeEvent({
        event_id: 'evt-error',
        seq: 2,
        type: 'job.failed',
        message: 'Falló el render',
        payload: { error_code: 'OOM_ERROR' },
      }),
      makeEvent({
        event_id: 'evt-heartbeat',
        seq: 3,
        type: 'engine.heartbeat',
        message: 'Latido',
        job_id: null,
        phase: null,
      }),
    ];
    render(
      <StudioProvider>
        <DrawerHarness events={events} open={true} />
      </StudioProvider>,
    );

    const filter = screen.getByLabelText('Filtrar por tipo de evento');
    expect(screen.getByRole('list', { name: 'Lista de eventos' }).querySelectorAll('li')).toHaveLength(3);

    await user.selectOptions(filter, 'errors');
    expect(screen.getByRole('list', { name: 'Lista de eventos' }).querySelectorAll('li')).toHaveLength(1);
    expect(screen.getByText('Falló el render')).toBeInTheDocument();

    await user.selectOptions(filter, 'heartbeat');
    expect(screen.getByRole('list', { name: 'Lista de eventos' }).querySelectorAll('li')).toHaveLength(1);
    expect(screen.getByText('Latido')).toBeInTheDocument();

    await user.selectOptions(filter, 'jobs');
    expect(screen.getByRole('list', { name: 'Lista de eventos' }).querySelectorAll('li')).toHaveLength(2);
    expect(screen.queryByText('Latido')).not.toBeInTheDocument();
  });

  it('copia el JSON completo de un evento desde el modal', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    const event = makeEvent({
      type: 'job.failed',
      message: 'Error de render',
      payload: { error_code: 'OOM_ERROR', error_message: 'Sin VRAM' },
    });
    render(
      <StudioProvider>
        <DrawerHarness events={[event]} open={true} />
      </StudioProvider>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Log de eventos' });
    expect(dialog).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Error de render/ }));
    await user.click(screen.getByRole('button', { name: 'Copiar JSON' }));

    expect(writeText).toHaveBeenCalledWith(JSON.stringify(event, null, 2));
    expect(screen.getByRole('button', { name: 'Copiar JSON' })).toHaveTextContent('Copiado');
  });
});
