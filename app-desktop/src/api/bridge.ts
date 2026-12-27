import { invoke } from '@tauri-apps/api/core';

/** Estado del ciclo de vida del motor reportado por el host Tauri. */
export type EngineStatus = 'stopped' | 'starting' | 'ready' | 'error';

/**
 * Datos de conexión al motor local (nombres snake_case, igual que el struct
 * `EngineConnection` del host Rust en `src-tauri/src/engine_manager.rs`).
 */
export interface EngineConnection {
  base_url: string;
  ws_url: string;
  token: string;
  port: number;
  status: EngineStatus;
  last_error: string | null;
}

/** True cuando la app corre dentro del WebView de Tauri. */
export function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

function toWebSocketUrl(baseUrl: string): string {
  const normalized = baseUrl
    .replace(/^http:/i, 'ws:')
    .replace(/^https:/i, 'wss:');
  return `${normalized.replace(/\/+$/, '')}/ws/events`;
}

function parsePort(baseUrl: string): number {
  try {
    const port = Number(new URL(baseUrl).port);
    return Number.isInteger(port) && port > 0 ? port : 0;
  } catch {
    return 0;
  }
}

function readEnvConnection(): EngineConnection {
  const baseUrl = import.meta.env.VITE_LAINA_ENGINE_URL as string | undefined;
  const token = import.meta.env.VITE_LAINA_SESSION_TOKEN as string | undefined;

  if (!baseUrl || !token) {
    return {
      base_url: '',
      ws_url: '',
      token: '',
      port: 0,
      status: 'error',
      last_error:
        'Faltan VITE_LAINA_ENGINE_URL y/o VITE_LAINA_SESSION_TOKEN para conectar con el motor local.',
    };
  }

  const normalizedBase = baseUrl.replace(/\/+$/, '');
  return {
    base_url: normalizedBase,
    ws_url: toWebSocketUrl(normalizedBase),
    token,
    port: parsePort(normalizedBase),
    status: 'ready',
    last_error: null,
  };
}

/**
 * Devuelve la conexión al motor local. Dentro de Tauri se obtiene vía
 * `invoke('get_engine_connection')`; fuera de Tauri se lee de las variables
 * `VITE_LAINA_ENGINE_URL` y `VITE_LAINA_SESSION_TOKEN` (sin secretos ni
 * puertos fijos). Si faltan datos devuelve un estado de error claro.
 */
export async function getEngineConnection(): Promise<EngineConnection> {
  if (isTauri()) {
    try {
      return await invoke<EngineConnection>('get_engine_connection');
    } catch (error) {
      return {
        base_url: '',
        ws_url: '',
        token: '',
        port: 0,
        status: 'error',
        last_error: error instanceof Error ? error.message : String(error),
      };
    }
  }
  return readEnvConnection();
}
