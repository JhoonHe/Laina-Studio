import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import type { EngineConnection } from './api/bridge';
import type { CatalogResponse, HealthResponse, Project } from './api/client';
import { makeScene, makeStoryboard } from './features/editor/testFixtures';

const hoisted = vi.hoisted(() => ({
  tauri: false,
  invokeMock: vi.fn(),
  connection: {
    base_url: 'http://127.0.0.1:8765',
    ws_url: 'ws://127.0.0.1:8765/ws/events',
    token: 'test-session-token',
    port: 8765,
    status: 'ready',
    last_error: null,
  } as EngineConnection,
}));

const READY_CONNECTION: EngineConnection = {
  base_url: 'http://127.0.0.1:8765',
  ws_url: 'ws://127.0.0.1:8765/ws/events',
  token: 'test-session-token',
  port: 8765,
  status: 'ready',
  last_error: null,
};

vi.mock('./api/bridge', () => ({
  isTauri: () => hoisted.tauri,
  getEngineConnection: async () => hoisted.connection,
}));

vi.mock('@tauri-apps/api/core', () => ({
  invoke: hoisted.invokeMock,
}));

class MockWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static instances: MockWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readyState = MockWebSocket.CONNECTING;

  constructor(public readonly url: string) {
    MockWebSocket.instances.push(this);
  }

  close(): void {
    this.readyState = MockWebSocket.CLOSED;
  }

  send(): void {}
}

const CATALOG: CatalogResponse = {
  schema_version: '1.0.0',
  stylePacks: [
    { id: 'editorial', label: 'Editorial' },
    { id: 'neobrutalism', label: 'Neobrutalism' },
  ] as unknown as Record<string, never>[],
  templates: [],
  characters: [],
  props: [],
  cards: [],
};

const HEALTH: HealthResponse = {
  schema_version: '1.0.0',
  status: 'ok',
  engine_version: '0.1.0',
  data_dir_ready: true,
  gpu: {
    cuda_available: true,
    name: 'NVIDIA GeForce RTX 3060 Ti',
    vram_total_mb: 8192,
    vram_free_mb: 6144,
    busy: false,
  },
  dependencies: {
    sqlite: { available: true, path: 'D:/laina/queue.db', detail: 'SQLite WAL operativo' },
    kokoro_model: { available: true, path: 'D:/models/kokoro-v1.0.onnx', detail: 'Modelo Kokoro presente' },
    whisper_model: { available: true, path: 'D:/models/whisper', detail: 'Modelo Whisper presente' },
    node: { available: true, path: 'C:/Program Files/nodejs/node.exe', detail: 'Node v24' },
    remotion_browser: { available: true, path: 'D:/cache/chrome-headless', detail: 'Headless Shell listo' },
    ffmpeg: { available: true, path: 'C:/remotion/ffmpeg.exe', detail: 'FFmpeg con NVENC' },
  },
};

interface MockRouterState {
  projects: Project[];
  deleteConflict: boolean;
  health: HealthResponse;
}

let router: MockRouterState;
let fetchMock: ReturnType<typeof vi.fn>;

function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    schema_version: '1.0.0',
    id: 'proj-1',
    title: 'Proyecto inicial',
    topic: 'Tema inicial de prueba',
    status: 'draft',
    storyboard: null,
    output_video_path: null,
    cover_image_path: null,
    created_at: '2026-12-26T10:00:00.000Z',
    updated_at: '2026-12-26T10:00:00.000Z',
    ...overrides,
  };
}

function jsonResponse(status: number, body?: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  } as unknown as Response;
}

function installFetchMock(state: MockRouterState) {
  router = state;
  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = new URL(typeof input === 'string' ? input : input.toString());
    const method = (init?.method ?? 'GET').toUpperCase();
    const path = url.pathname;
    const bodyText = typeof init?.body === 'string' ? init.body : null;
    const body = bodyText ? (JSON.parse(bodyText) as Record<string, unknown>) : null;

    if (method === 'GET' && path === '/health') {
      return jsonResponse(200, router.health);
    }
    if (method === 'GET' && path === '/catalog') {
      return jsonResponse(200, CATALOG);
    }
    if (method === 'GET' && path === '/jobs') {
      return jsonResponse(200, { schema_version: '1.0.0', items: [] });
    }
    if (method === 'GET' && path === '/projects') {
      return jsonResponse(200, { schema_version: '1.0.0', items: router.projects });
    }
    if (method === 'POST' && path === '/projects') {
      const created = makeProject({
        id: 'proj-new',
        title: (body?.title as string | null) ?? (body?.topic as string),
        topic: body?.topic as string,
        created_at: '2026-12-26T12:00:00.000Z',
        updated_at: '2026-12-26T12:00:00.000Z',
      });
      router.projects = [...router.projects, created];
      return jsonResponse(201, created);
    }
    const coverMatch = /^\/projects\/([^/]+)\/cover$/.exec(path);
    if (coverMatch) {
      const projectId = decodeURIComponent(coverMatch[1]);
      const existing = router.projects.find((p) => p.id === projectId);
      if (!existing) {
        return jsonResponse(404, {
          schema_version: '1.0.0',
          code: 'NOT_FOUND',
          message: 'Proyecto no encontrado',
          details: null,
        });
      }
      if (method === 'POST') {
        const contentType =
          new Headers(init?.headers).get('Content-Type') ?? 'application/octet-stream';
        const ext =
          contentType === 'image/jpeg'
            ? 'cover.jpg'
            : contentType === 'image/webp'
              ? 'cover.webp'
              : 'cover.png';
        const updated: Project = {
          ...existing,
          cover_image_path: ext,
          updated_at: '2026-12-26T13:00:00.000Z',
        };
        router.projects = router.projects.map((p) => (p.id === projectId ? updated : p));
        return jsonResponse(200, updated);
      }
      if (method === 'DELETE') {
        const updated: Project = {
          ...existing,
          cover_image_path: null,
          updated_at: '2026-12-26T13:05:00.000Z',
        };
        router.projects = router.projects.map((p) => (p.id === projectId ? updated : p));
        return jsonResponse(200, updated);
      }
    }
    const singleMatch = /^\/projects\/([^/]+)$/.exec(path);
    if (singleMatch) {
      const projectId = decodeURIComponent(singleMatch[1]);
      const existing = router.projects.find((p) => p.id === projectId);
      if (!existing) {
        return jsonResponse(404, {
          schema_version: '1.0.0',
          code: 'NOT_FOUND',
          message: 'Proyecto no encontrado',
          details: null,
        });
      }
      if (method === 'GET') {
        return jsonResponse(200, existing);
      }
      if (method === 'PATCH') {
        const updated: Project = {
          ...existing,
          title: (body?.title as string | undefined) ?? existing.title,
          topic: (body?.topic as string | undefined) ?? existing.topic,
          storyboard: existing.storyboard
            ? {
                ...existing.storyboard,
                title: (body?.title as string | undefined) ?? existing.storyboard.title,
                topic: (body?.topic as string | undefined) ?? existing.storyboard.topic,
                stylePack:
                  (body?.stylePack as typeof existing.storyboard.stylePack | undefined) ??
                  existing.storyboard.stylePack,
                targetDurationSec:
                  (body?.targetDurationSec as number | undefined) ??
                  existing.storyboard.targetDurationSec,
                fps:
                  (body?.fps as 30 | 60 | undefined) ?? existing.storyboard.fps,
                voice:
                  (body?.voice as typeof existing.storyboard.voice | undefined) ??
                  existing.storyboard.voice,
              }
            : null,
          updated_at: '2026-12-26T12:30:00.000Z',
        };
        router.projects = router.projects.map((p) => (p.id === projectId ? updated : p));
        return jsonResponse(200, updated);
      }
      if (method === 'DELETE') {
        if (router.deleteConflict) {
          return jsonResponse(409, {
            schema_version: '1.0.0',
            code: 'CONFLICT',
            message: 'No se puede eliminar un proyecto con un trabajo activo.',
            details: 'job-123 en ejecución',
          });
        }
        router.projects = router.projects.filter((p) => p.id !== projectId);
        return jsonResponse(204);
      }
    }
    return jsonResponse(404, {
      schema_version: '1.0.0',
      code: 'NOT_FOUND',
      message: `Ruta no simulada: ${method} ${path}`,
      details: null,
    });
  });
  vi.stubGlobal('fetch', fetchMock);
}

beforeEach(() => {
  hoisted.tauri = false;
  hoisted.invokeMock.mockReset();
  hoisted.connection = READY_CONNECTION;
  MockWebSocket.instances = [];
  installFetchMock({
    projects: [makeProject()],
    deleteConflict: false,
    health: HEALTH,
  });
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function renderApp() {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByText('Proyecto inicial');
  return user;
}

describe('App — shell, proyectos y diagnóstico', () => {
  it('muestra el shell principal con proyectos cargados y estado de GPU', async () => {
    await renderApp();

    expect(
      screen.getByRole('heading', { level: 1, name: 'Laina Studio' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Proyectos' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Estudio' })).toBeInTheDocument();
    expect(screen.getByText('Proyecto inicial')).toBeInTheDocument();
    expect(screen.getByText(/GPU libre/)).toBeInTheDocument();
    expect(screen.getByText(/VRAM 6\.0 GB \/ 8\.0 GB/)).toBeInTheDocument();
    expect(screen.getByText('REST conectada')).toBeInTheDocument();
  });

  it('crea un proyecto con estilo de catálogo, duración, fps y aviso explícito de edge_tts', async () => {
    const user = await renderApp();

    await user.click(screen.getByRole('button', { name: 'Nuevo proyecto' }));
    const dialog = screen.getByRole('dialog', { name: 'Nuevo proyecto' });

    await user.type(within(dialog).getByLabelText(/Tema/), 'Historia de la imprenta');
    await user.type(within(dialog).getByLabelText(/Título/), 'Imprenta moderna');
    await user.selectOptions(within(dialog).getByLabelText(/Estilo visual/), 'neobrutalism');
    const durationInput = within(dialog).getByLabelText(/Duración objetivo/);
    await user.clear(durationInput);
    await user.type(durationInput, '50');
    await user.selectOptions(within(dialog).getByLabelText(/Cuadros por segundo/), '60');

    // Por defecto: kokoro + em_santa.
    expect(within(dialog).getByLabelText(/Voz$/, { selector: 'select' })).toHaveValue('em_santa');

    await user.selectOptions(within(dialog).getByLabelText(/Proveedor de voz/), 'edge_tts');
    expect(within(dialog).getByRole('note')).toHaveTextContent(/solo pruebas o uso personal/i);
    await user.selectOptions(
      within(dialog).getByLabelText(/^Voz$/),
      'es-MX-DaliaNeural',
    );

    await user.click(within(dialog).getByRole('button', { name: 'Crear proyecto' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Nuevo proyecto' })).not.toBeInTheDocument();
    });

    const postCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        new URL(String(input)).pathname === '/projects' &&
        (init?.method ?? 'GET').toUpperCase() === 'POST',
    );
    expect(postCall).toBeDefined();
    const sentBody = JSON.parse(String(postCall?.[1]?.body)) as Record<string, unknown>;
    expect(sentBody).toMatchObject({
      topic: 'Historia de la imprenta',
      title: 'Imprenta moderna',
      stylePack: 'neobrutalism',
      targetDurationSec: 50,
      fps: 60,
      voice: { provider: 'edge_tts', voiceId: 'es-MX-DaliaNeural', speed: 1 },
    });

    expect(await screen.findByText('Imprenta moderna')).toBeInTheDocument();
  });

  it('edita los ajustes del proyecto, advierte que cambiar la voz invalida el audio y envía PATCH', async () => {
    const user = await renderApp();

    await user.click(screen.getByRole('button', { name: 'Ajustes' }));
    const dialog = screen.getByRole('dialog', { name: 'Ajustes del proyecto' });

    expect(within(dialog).getByRole('note')).toHaveTextContent(
      /Cambiar la voz invalidará el audio de las escenas afectadas/i,
    );

    const titleInput = within(dialog).getByLabelText('Título');
    await user.clear(titleInput);
    await user.type(titleInput, 'Proyecto actualizado');
    await user.selectOptions(within(dialog).getByLabelText(/^Voz$/), 'em_alex');
    await user.selectOptions(within(dialog).getByLabelText(/Estilo visual/), 'neobrutalism');

    await user.click(within(dialog).getByRole('button', { name: 'Guardar cambios' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Ajustes del proyecto' })).not.toBeInTheDocument();
    });

    const patchCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        new URL(String(input)).pathname === '/projects/proj-1' &&
        (init?.method ?? 'GET').toUpperCase() === 'PATCH',
    );
    expect(patchCall).toBeDefined();
    const sentBody = JSON.parse(String(patchCall?.[1]?.body)) as Record<string, unknown>;
    expect(sentBody).toMatchObject({
      title: 'Proyecto actualizado',
      topic: 'Tema inicial de prueba',
      stylePack: 'neobrutalism',
      targetDurationSec: 45,
      fps: 30,
      voice: { provider: 'kokoro', voiceId: 'em_alex', speed: 1 },
    });

    expect(await screen.findByText('Proyecto actualizado')).toBeInTheDocument();
  });

  it('muestra mensaje legible ante 409 CONFLICT al eliminar y elimina tras confirmar sin conflicto', async () => {
    router.deleteConflict = true;
    const user = await renderApp();

    await user.click(screen.getByRole('button', { name: 'Eliminar' }));
    let confirmDialog = screen.getByRole('dialog', { name: 'Eliminar proyecto' });
    await user.click(within(confirmDialog).getByRole('button', { name: 'Eliminar' }));

    expect(
      await within(confirmDialog).findByText(/tiene un trabajo activo en la cola/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 3, name: 'Proyecto inicial' }),
    ).toBeInTheDocument();

    router.deleteConflict = false;
    await user.click(within(confirmDialog).getByRole('button', { name: 'Eliminar' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Eliminar proyecto' })).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.queryByText('Proyecto inicial')).not.toBeInTheDocument();
    });
    expect(screen.getByText(/Aún no hay proyectos/)).toBeInTheDocument();
  });

  it('muestra portada automática por Style Pack y primera escena, y permite subir/eliminar portada', async () => {
    router.projects = [
      makeProject({
        storyboard: makeStoryboard(
          [makeScene({ onScreenText: 'Idea clave de la primera escena' })],
          { stylePack: 'neobrutalism' },
        ) as unknown as Project['storyboard'],
      }),
    ];
    const user = await renderApp();

    const autoCover = screen.getByTestId('project-cover-auto-proj-1');
    expect(autoCover).toHaveAttribute('data-style-pack', 'neobrutalism');
    expect(within(autoCover).getByText('Idea clave de la primera escena')).toBeInTheDocument();

    const fileInput = screen.getByLabelText(
      'Seleccionar imagen de portada para Proyecto inicial',
    );
    await user.upload(
      fileInput,
      new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'foto.png', { type: 'image/png' }),
    );

    await waitFor(() => {
      expect(screen.getByTestId('project-cover-image-proj-1')).toBeInTheDocument();
    });
    const image = screen.getByTestId('project-cover-image-proj-1') as HTMLImageElement;
    expect(image.src).toContain('/projects/proj-1/media?path=cover.png&token=');
    expect(screen.getByRole('button', { name: 'Eliminar portada' })).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(
        ([input, init]) =>
          new URL(String(input)).pathname === '/projects/proj-1/cover' &&
          (init?.method ?? 'GET').toUpperCase() === 'POST',
      ),
    ).toBe(true);

    await user.click(screen.getByRole('button', { name: 'Eliminar portada' }));
    await waitFor(() => {
      expect(screen.getByTestId('project-cover-auto-proj-1')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('project-cover-image-proj-1')).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(
        ([input, init]) =>
          new URL(String(input)).pathname === '/projects/proj-1/cover' &&
          (init?.method ?? 'GET').toUpperCase() === 'DELETE',
      ),
    ).toBe(true);
  });

  it('rechaza en la UI portadas con tipo o tamaño no válidos sin llamar a la API', async () => {
    await renderApp();
    const fileInput = screen.getByLabelText(
      'Seleccionar imagen de portada para Proyecto inicial',
    );
    const beforeCalls = fetchMock.mock.calls.length;
    fireEvent.change(fileInput, {
      target: {
        files: [new File(['texto'], 'portada.txt', { type: 'text/plain' })],
      },
    });
    expect(
      await screen.findByText('Formato no admitido. Usa una imagen PNG, JPEG o WebP.'),
    ).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(beforeCalls);

    fireEvent.change(fileInput, {
      target: {
        files: [
          new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'grande.png', {
            type: 'image/png',
          }),
        ],
      },
    });
    expect(await screen.findByText('La portada no puede superar 5 MB.')).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(beforeCalls);
  });

  it('mantiene TopBar y la tarjeta del proyecto activo con el mismo estado tras refrescos y eventos WS', async () => {
    const user = await renderApp();
    await user.click(screen.getByRole('button', { name: 'Abrir estudio' }));
    const header = screen
      .getByRole('heading', { level: 1, name: 'Laina Studio' })
      .closest('header');
    if (!header) throw new Error('No se encontró la barra superior');
    expect(within(header).getByText('Proyecto inicial')).toBeInTheDocument();

    await waitFor(() => {
      expect(MockWebSocket.instances.length).toBeGreaterThan(0);
    });

    router.projects = [
      makeProject({
        title: 'Proyecto sincronizado',
        status: 'done',
        updated_at: '2026-12-26T14:00:00.000Z',
        output_video_path: 'output/video.mp4',
      }),
    ];
    const socket = MockWebSocket.instances[MockWebSocket.instances.length - 1];
    socket.onmessage?.(
      new MessageEvent('message', {
        data: JSON.stringify({
          schema_version: '1.0.0',
          seq: 1,
          event_id: 'evt-completed',
          type: 'job.completed',
          timestamp: '2026-12-26T14:00:00Z',
          message: 'Trabajo completado',
          job_id: 'job-1',
          project_id: 'proj-1',
          phase: 'completed',
          progress: 1,
          scene_id: null,
          payload: null,
        }),
      }),
    );

    await waitFor(() => {
      expect(within(header).getByText('Proyecto sincronizado')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Proyectos' }));
    const card = screen.getByTestId('project-card-proj-1');
    expect(within(card).getByText('Proyecto sincronizado')).toBeInTheDocument();
    expect(within(card).getByText('Completado')).toBeInTheDocument();
    expect(within(header).getByText('Proyecto sincronizado')).toBeInTheDocument();
    expect(within(header).getByText('Completado')).toBeInTheDocument();
    expect(screen.getAllByText('Completado')).toHaveLength(2);
  });

  it('muestra el diagnóstico en vivo de /health con GPU y las 6 dependencias', async () => {
    router.health = {
      ...HEALTH,
      status: 'degraded',
      data_dir_ready: false,
      gpu: { ...HEALTH.gpu, busy: true, vram_free_mb: 1024 },
    };
    const user = await renderApp();

    await user.click(screen.getByRole('button', { name: 'Diagnóstico' }));
    const dialog = screen.getByRole('dialog', { name: 'Diagnóstico del motor' });

    expect(await within(dialog).findByText('Estado: degraded')).toBeInTheDocument();
    expect(within(dialog).getByText(/Directorio de datos: no disponible/)).toBeInTheDocument();
    expect(within(dialog).getByText('busy (ocupada)')).toBeInTheDocument();

    for (const key of [
      'sqlite',
      'kokoro_model',
      'whisper_model',
      'node',
      'remotion_browser',
      'ffmpeg',
    ]) {
      expect(within(dialog).getByText(key)).toBeInTheDocument();
    }
    expect(within(dialog).getByText('SQLite WAL operativo')).toBeInTheDocument();
    expect(within(dialog).getByText('FFmpeg con NVENC')).toBeInTheDocument();
    expect(within(dialog).getByText('Ruta: D:/models/kokoro-v1.0.onnx')).toBeInTheDocument();
    expect(within(dialog).queryByText(/Configuración local \(Windows\)/)).not.toBeInTheDocument();
  });

  it('dentro de Tauri permite guardar rutas y actualizar la clave sin exponerla y reiniciar el motor', async () => {
    hoisted.tauri = true;
    hoisted.invokeMock.mockImplementation(async (command: string, args?: unknown) => {
      if (command === 'get_desktop_config') {
        return {
          overrides: { LAINA_DATA_DIR: 'D:/LainaData' },
          effective: {
            laina_data_dir: 'D:/LainaData',
            laina_models_dir: 'D:/models',
            hf_home: 'D:/hf',
            laina_gemini_model: 'gemini-flash-configurable',
          },
          sources: { laina_data_dir: 'file' },
          has_gemini_api_key: true,
        };
      }
      if (command === 'save_desktop_config') {
        void args;
        return undefined;
      }
      if (command === 'restart_engine') {
        return {
          base_url: 'http://127.0.0.1:9100',
          ws_url: 'ws://127.0.0.1:9100/ws/events',
          token: 'new-token',
          port: 9100,
          status: 'ready',
          last_error: null,
        };
      }
      throw new Error(`Comando no simulado: ${command}`);
    });

    const user = await renderApp();
    await user.click(screen.getByRole('button', { name: 'Configuración' }));
    const dialog = screen.getByRole('dialog', { name: 'Diagnóstico del motor' });

    expect(await within(dialog).findByText('Clave guardada en Credential Manager')).toBeInTheDocument();

    const keyInput = within(dialog).getByLabelText('GEMINI_API_KEY') as HTMLInputElement;
    expect(keyInput.type).toBe('password');
    expect(keyInput.value).toBe('');
    await user.type(keyInput, 'clave-temporal');
    await user.click(within(dialog).getByRole('button', { name: 'Guardar y reiniciar motor' }));

    expect(
      await within(dialog).findByText('Configuración guardada y motor reiniciado correctamente.'),
    ).toBeInTheDocument();

    const saveCall = hoisted.invokeMock.mock.calls.find(([command]) => command === 'save_desktop_config');
    expect(saveCall).toBeDefined();
    expect(saveCall?.[1]).toEqual({
      input: {
        laina_data_dir: 'D:/LainaData',
        laina_models_dir: '',
        hf_home: '',
        laina_gemini_model: '',
        laina_gemini_timeout_sec: '',
        gemini_api_key: 'clave-temporal',
      },
    });
    expect(
      hoisted.invokeMock.mock.calls.some(([command]) => command === 'restart_engine'),
    ).toBe(true);
    expect(keyInput.value).toBe('');
  });

  it('muestra el stderr redactado en <pre> copiable con botón de reinicio al fallar el arranque', async () => {
    hoisted.tauri = true;
    hoisted.connection = {
      base_url: '',
      ws_url: '',
      token: '',
      port: 0,
      status: 'error',
      last_error:
        'No se pudo iniciar el motor.\nTraceback (most recent call last):\n  ImportError: sin módulo',
    };
    hoisted.invokeMock.mockImplementation(async (command: string) => {
      if (command === 'restart_engine') {
        return READY_CONNECTION;
      }
      throw new Error(`Comando no simulado: ${command}`);
    });

    const user = userEvent.setup();
    render(<App />);
    await screen.findByText('Sin conexión con el motor local');

    await user.click(screen.getByRole('button', { name: 'Diagnóstico' }));
    const dialog = screen.getByRole('dialog', { name: 'Diagnóstico del motor' });

    const pre = dialog.querySelector('pre');
    expect(pre).not.toBeNull();
    expect(pre).toHaveTextContent('ImportError: sin módulo');
    expect(
      within(dialog).getByRole('button', { name: 'Reintentar arranque del motor' }),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Copiar' })).toBeInTheDocument();
  });
});
