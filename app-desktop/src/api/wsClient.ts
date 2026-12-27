import type { Event } from '../types/event.generated';

export type WsStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'shutting_down'
  | 'closed';

export const INITIAL_BACKOFF_MS = 1_000;
export const MAX_BACKOFF_MS = 10_000;

export interface WsClientOptions {
  wsUrl: string;
  token: string;
  onEvent: (event: Event) => void;
  onStatusChange?: (status: WsStatus) => void;
  onReconnect?: () => void;
  /** Inyección de la implementación de WebSocket para pruebas. */
  WebSocketImpl?: typeof WebSocket;
}

/**
 * Cliente WebSocket del canal `/ws/events?token=<enc>` con reconexión
 * exponencial (1 s → 2 s → 4 s → máx. 10 s), descarte de duplicados por
 * `lastSeq` y manejo de `engine.heartbeat` / `engine.shutting_down`.
 */
export class WsClient {
  private readonly wsUrl: string;
  private readonly token: string;
  private readonly onEvent: (event: Event) => void;
  private readonly onStatusChange?: (status: WsStatus) => void;
  private readonly onReconnect?: () => void;
  private readonly WebSocketImpl: typeof WebSocket;

  private socket: WebSocket | null = null;
  private statusValue: WsStatus = 'idle';
  private lastSeq = -1;
  private reconnectAttempt = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private manuallyClosed = false;
  private shuttingDown = false;
  private hasConnectedOnce = false;

  constructor(options: WsClientOptions) {
    this.wsUrl = options.wsUrl;
    this.token = options.token;
    this.onEvent = options.onEvent;
    this.onStatusChange = options.onStatusChange;
    this.onReconnect = options.onReconnect;
    this.WebSocketImpl = options.WebSocketImpl ?? (globalThis.WebSocket as typeof WebSocket);
  }

  get status(): WsStatus {
    return this.statusValue;
  }

  connect(): void {
    if (this.socket) return;
    this.manuallyClosed = false;
    this.shuttingDown = false;
    this.cancelReconnect();
    this.setStatus('connecting');

    const url = `${this.wsUrl}?token=${encodeURIComponent(this.token)}`;
    const socket = new this.WebSocketImpl(url);
    this.socket = socket;

    socket.onopen = () => {
      this.reconnectAttempt = 0;
      const isReconnect = this.hasConnectedOnce;
      this.hasConnectedOnce = true;
      this.setStatus('connected');
      if (isReconnect) {
        this.onReconnect?.();
      }
    };

    socket.onmessage = (message: MessageEvent) => {
      this.handleMessage(String(message.data));
    };

    socket.onclose = () => {
      if (this.socket === socket) {
        this.socket = null;
      }
      if (this.manuallyClosed || this.shuttingDown) {
        this.setStatus(this.shuttingDown ? 'shutting_down' : 'closed');
        return;
      }
      this.scheduleReconnect();
    };

    socket.onerror = () => {
      // `onclose` se dispara a continuación y gestiona la reconexión.
    };
  }

  close(): void {
    this.manuallyClosed = true;
    this.cancelReconnect();
    if (this.socket) {
      const socket = this.socket;
      this.socket = null;
      socket.close();
    }
    this.setStatus('closed');
  }

  private handleMessage(raw: string): void {
    let event: Event;
    try {
      event = JSON.parse(raw) as Event;
    } catch {
      return;
    }

    if (typeof event?.seq === 'number' && event.seq <= this.lastSeq) {
      return; // duplicado o desactualizado
    }
    if (typeof event?.seq === 'number') {
      this.lastSeq = event.seq;
    }

    if (event.type === 'engine.heartbeat') {
      this.setStatus('connected');
    } else if (event.type === 'engine.shutting_down') {
      this.shuttingDown = true;
      this.cancelReconnect();
      this.setStatus('shutting_down');
    }

    this.onEvent(event);
  }

  private scheduleReconnect(): void {
    if (this.manuallyClosed || this.shuttingDown) return;
    const delay = Math.min(
      INITIAL_BACKOFF_MS * 2 ** this.reconnectAttempt,
      MAX_BACKOFF_MS,
    );
    this.reconnectAttempt += 1;
    this.setStatus('reconnecting');
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  private cancelReconnect(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private setStatus(status: WsStatus): void {
    if (this.statusValue === status) return;
    this.statusValue = status;
    this.onStatusChange?.(status);
  }
}
