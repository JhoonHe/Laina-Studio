import { afterEach, describe, expect, it, vi } from 'vitest';
import { WsClient, type WsClientOptions } from './wsClient';
import type { Event } from '../types/event.generated';

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  url: string;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  close(): void {
    this.onclose?.();
  }

  open(): void {
    this.onopen?.();
  }

  message(data: unknown): void {
    this.onmessage?.({ data: JSON.stringify(data) });
  }

  serverClose(): void {
    this.onclose?.();
  }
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

function createWs(overrides: Partial<WsClientOptions> = {}) {
  const onEvent = vi.fn();
  const onStatusChange = vi.fn();
  const onReconnect = vi.fn();
  const ws = new WsClient({
    wsUrl: 'ws://127.0.0.1:8765/ws/events',
    token: 'tok en?x',
    onEvent,
    onStatusChange,
    onReconnect,
    WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    ...overrides,
  });
  return { ws, onEvent, onStatusChange, onReconnect };
}

afterEach(() => {
  vi.useRealTimers();
  FakeWebSocket.instances = [];
});

describe('WsClient', () => {
  it('conecta a la URL con token codificado', () => {
    const { ws } = createWs();
    ws.connect();

    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(FakeWebSocket.instances[0].url).toBe(
      `ws://127.0.0.1:8765/ws/events?token=${encodeURIComponent('tok en?x')}`,
    );
  });

  it('notifica estado connected al abrir', () => {
    const { ws, onStatusChange } = createWs();
    ws.connect();
    FakeWebSocket.instances[0].open();

    expect(onStatusChange).toHaveBeenLastCalledWith('connected');
  });

  it('entrega eventos y descarta duplicados por seq', () => {
    const { ws, onEvent } = createWs();
    ws.connect();
    const socket = FakeWebSocket.instances[0];
    socket.open();

    socket.message(makeEvent({ type: 'job.progress', seq: 5 }));
    socket.message(makeEvent({ type: 'job.progress', seq: 5 })); // duplicado
    socket.message(makeEvent({ type: 'job.progress', seq: 4 })); // desactualizado
    socket.message(makeEvent({ type: 'job.progress', seq: 6 }));

    expect(onEvent).toHaveBeenCalledTimes(2);
  });

  it('maneja engine.heartbeat como connected', () => {
    const { ws, onStatusChange } = createWs();
    ws.connect();
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message(makeEvent({ type: 'engine.heartbeat', seq: 1 }));

    expect(onStatusChange).toHaveBeenLastCalledWith('connected');
  });

  it('maneja engine.shutting_down y no reconecta', () => {
    vi.useFakeTimers();
    const { ws, onStatusChange } = createWs();
    ws.connect();
    const socket = FakeWebSocket.instances[0];
    socket.open();
    socket.message(makeEvent({ type: 'engine.shutting_down', seq: 1 }));

    expect(onStatusChange).toHaveBeenLastCalledWith('shutting_down');

    socket.serverClose();
    vi.advanceTimersByTime(60_000);

    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(ws.status).toBe('shutting_down');
  });

  it('reconecta con backoff exponencial y avisa onReconnect', () => {
    vi.useFakeTimers();
    const { ws, onStatusChange, onReconnect } = createWs();
    ws.connect();
    const first = FakeWebSocket.instances[0];
    first.open();
    expect(onReconnect).not.toHaveBeenCalled();

    first.serverClose();
    expect(onStatusChange).toHaveBeenLastCalledWith('reconnecting');

    vi.advanceTimersByTime(1000);
    expect(FakeWebSocket.instances).toHaveLength(2);
    FakeWebSocket.instances[1].open();
    expect(onReconnect).toHaveBeenCalledTimes(1);
  });

  it('aplica tope de 10s en el backoff', () => {
    vi.useFakeTimers();
    const { ws } = createWs();
    ws.connect();

    FakeWebSocket.instances[0].serverClose(); // intento 0 → 1s
    vi.advanceTimersByTime(1000);
    FakeWebSocket.instances[1].serverClose(); // intento 1 → 2s
    vi.advanceTimersByTime(2000);
    FakeWebSocket.instances[2].serverClose(); // intento 2 → 4s
    vi.advanceTimersByTime(4000);
    FakeWebSocket.instances[3].serverClose(); // intento 3 → 8s
    vi.advanceTimersByTime(8000);
    FakeWebSocket.instances[4].serverClose(); // intento 4 → min(16s,10s)=10s

    vi.advanceTimersByTime(9999);
    expect(FakeWebSocket.instances).toHaveLength(5);
    vi.advanceTimersByTime(1);
    expect(FakeWebSocket.instances).toHaveLength(6);
  });

  it('close manual no reconecta', () => {
    vi.useFakeTimers();
    const { ws, onStatusChange } = createWs();
    ws.connect();
    FakeWebSocket.instances[0].open();

    ws.close();
    expect(onStatusChange).toHaveBeenLastCalledWith('closed');

    vi.advanceTimersByTime(60_000);
    expect(FakeWebSocket.instances).toHaveLength(1);
  });
});
