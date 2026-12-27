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
});
