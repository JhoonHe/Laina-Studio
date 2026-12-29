import { vi } from 'vitest';
import type { CatalogResponse, HealthResponse, Project } from '../../api/client';
import type { Job, JobType } from '../../types/job.generated';
import type {
  CaptionWord,
  Scene,
  SceneComposition,
  Storyboard,
} from '../../types/storyboard.generated';

export const TEST_CATALOG = {
  schema_version: '1.0.0',
  stylePacks: [
    {
      id: 'editorial',
      label: 'Editorial',
      description: 'Crema y coral',
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
      angles: ['front', 'side', '3/4'],
    },
    {
      id: 'neobrutalism',
      label: 'Neobrutalism',
      description: 'Amarillo y azul eléctrico',
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
      angles: ['front', 'side', '3/4'],
    },
  ],
  templates: [
    {
      id: 'vertical-explainer',
      description: 'Escena vertical con personaje, props, tarjeta y subtítulos.',
      slots: {
        character: { required: true, accepts: ['lumi'] },
        'prop-left': { required: false, accepts: ['lightbulb', 'megaphone'] },
        'prop-right': { required: false, accepts: ['lightbulb', 'megaphone'] },
        card: { required: false, accepts: ['headline-card'] },
        captions: { required: false, mode: 'word-by-word' },
      },
    },
  ],
  characters: [
    {
      id: 'lumi',
      description: 'Personaje robot con antena de foco.',
      angles: ['front', 'side', '3/4'],
      expressions: ['neutral', 'happy', 'surprised', 'thinking'],
      poses: ['standing', 'wave', 'point', 'think'],
      variants: ['classic', 'hoodie'],
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
    },
  ],
  props: [
    {
      id: 'lightbulb',
      description: 'Foco de idea.',
      angles: ['front', 'side', '3/4'],
      variants: ['classic', 'spark'],
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
    },
    {
      id: 'megaphone',
      description: 'Megáfono con ondas.',
      angles: ['front', 'side', '3/4'],
      variants: ['bold', 'wave'],
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
    },
  ],
  cards: [
    {
      id: 'headline-card',
      description: 'Tarjeta gráfica con titular.',
      variants: ['note', 'stat'],
      colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
    },
  ],
  colorTokens: ['background', 'surface', 'ink', 'primary', 'accent', 'highlight', 'muted'],
  angles: ['front', 'side', '3/4'],
  expressions: ['neutral', 'happy', 'surprised', 'thinking'],
  poses: ['standing', 'wave', 'point', 'think'],
} as unknown as CatalogResponse;

export const TEST_HEALTH: HealthResponse = {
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
    kokoro_model: {
      available: true,
      path: 'D:/models/kokoro-v1.0.onnx',
      detail: 'Modelo Kokoro presente',
    },
    whisper_model: { available: true, path: 'D:/models/whisper', detail: 'Modelo Whisper presente' },
    node: { available: true, path: 'C:/Program Files/nodejs/node.exe', detail: 'Node v24' },
    remotion_browser: {
      available: true,
      path: 'D:/cache/chrome-headless',
      detail: 'Headless Shell listo',
    },
    ffmpeg: { available: true, path: 'C:/remotion/ffmpeg.exe', detail: 'FFmpeg con NVENC' },
  },
};

const BASE_COMPOSITION: SceneComposition = {
  stylePack: 'editorial',
  template: 'vertical-explainer',
  character: 'lumi',
  angle: 'front',
  expression: 'happy',
  pose: 'wave',
  characterVariant: 'classic',
  characterColorToken: 'primary',
  props: [
    {
      id: 'lightbulb',
      variant: 'classic',
      angle: 'front',
      color: 'highlight',
      slot: 'prop-left',
    },
  ] as SceneComposition['props'],
  card: null,
};

export function makeScene(
  overrides: Partial<Omit<Scene, 'composition'>> & {
    composition?: Partial<SceneComposition>;
  } = {},
): Scene {
  const { composition: compositionOverrides, ...rest } = overrides;
  return {
    id: 'scene-1',
    order: 0,
    narration: 'Locución inicial de la escena.',
    onScreenText: 'Idea clave',
    durationSec: 5,
    actualDurationSec: null,
    composition: { ...BASE_COMPOSITION, ...compositionOverrides },
    audio: null,
    captions: [],
    ...rest,
  };
}

export function makeStoryboard(
  scenes: Scene[],
  overrides: Partial<Storyboard> = {},
): Storyboard {
  return {
    schema_version: '1.0.0',
    id: 'proj-1',
    topic: 'Tema de prueba',
    title: 'Proyecto Editorial',
    language: 'es',
    fps: 30,
    resolution: { width: 1080, height: 1920 },
    stylePack: 'editorial',
    voice: { provider: 'kokoro', voiceId: 'em_santa', speed: 1 },
    targetDurationSec: 45,
    scenes: scenes as unknown as Storyboard['scenes'],
    ...overrides,
  };
}

export function makeProject(
  overrides: Partial<Omit<Project, 'storyboard'>> & {
    storyboard?: Storyboard | null;
  } = {},
): Project {
  const { storyboard, ...rest } = overrides;
  return {
    schema_version: '1.0.0',
    id: 'proj-1',
    title: 'Proyecto Editorial',
    topic: 'Tema de prueba',
    status: 'draft',
    output_video_path: null,
    created_at: '2026-12-26T10:00:00.000Z',
    updated_at: '2026-12-26T10:00:00.000Z',
    ...rest,
    storyboard: (storyboard ?? null) as unknown as Project['storyboard'],
  };
}

export function makeJob(
  overrides: Partial<Job> & { id: string; project_id?: string; type?: JobType },
): Job {
  return {
    schema_version: '1.0.0',
    project_id: 'proj-1',
    type: 'script',
    status: 'pending',
    phase: 'queued',
    progress: 0,
    scene_ids: null,
    attempt: 1,
    max_oom_retries: 1,
    oom_retried: false,
    created_at: '2026-12-26T10:00:00.000Z',
    updated_at: '2026-12-26T10:00:00.000Z',
    ...overrides,
  };
}

export interface MockRouterState {
  projects: Project[];
  jobs: Job[];
  catalog: CatalogResponse;
  scenes: Scene[];
  patchError: { status: number; body: unknown } | null;
  scriptImportError: { status: number; body: unknown } | null;
  patchCalls: Array<{ projectId: string; sceneId: string; body: Record<string, unknown> }>;
  scriptGenerateCalls: Array<{ projectId: string; body: Record<string, unknown> }>;
  scriptImportCalls: Array<{ projectId: string; body: unknown }>;
  createJobCalls: Array<{ body: Record<string, unknown> }>;
  regenerateCalls: Array<{ projectId: string; sceneId: string; body: Record<string, unknown> }>;
  jobCounter: number;
}

export function createRouterState(overrides: Partial<MockRouterState> = {}): MockRouterState {
  return {
    projects: [],
    jobs: [],
    catalog: TEST_CATALOG,
    scenes: [],
    patchError: null,
    scriptImportError: null,
    patchCalls: [],
    scriptGenerateCalls: [],
    scriptImportCalls: [],
    createJobCalls: [],
    regenerateCalls: [],
    jobCounter: 0,
    ...overrides,
  };
}

export function jsonResponse(status: number, body?: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  } as unknown as Response;
}

function errorResponse(status: number, code: string, message: string, details: string | null) {
  return jsonResponse(status, {
    schema_version: '1.0.0',
    code,
    message,
    details,
  });
}

function enqueueJob(
  state: MockRouterState,
  input: { project_id: string; type: JobType; scene_ids?: string[] | null },
): Job {
  state.jobCounter += 1;
  const job = makeJob({
    id: `job-${state.jobCounter}`,
    project_id: input.project_id,
    type: input.type,
    status: 'pending',
    phase: 'queued',
    scene_ids: input.scene_ids ?? null,
  });
  state.jobs = [job, ...state.jobs];
  return job;
}

export function installFetchMock(state: MockRouterState) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const url = new URL(typeof input === 'string' ? input : input.toString());
      const method = (init?.method ?? 'GET').toUpperCase();
      const path = url.pathname;
      const bodyText = typeof init?.body === 'string' ? init.body : null;
      const body = bodyText ? (JSON.parse(bodyText) as Record<string, unknown>) : null;

      if (method === 'GET' && path === '/health') {
        return jsonResponse(200, TEST_HEALTH);
      }
      if (method === 'GET' && path === '/catalog') {
        return jsonResponse(200, state.catalog);
      }
      if (method === 'GET' && path === '/jobs') {
        return jsonResponse(200, { schema_version: '1.0.0', items: state.jobs });
      }
      if (method === 'GET' && path === '/projects') {
        return jsonResponse(200, { schema_version: '1.0.0', items: state.projects });
      }
      if (method === 'POST' && path === '/jobs') {
        state.createJobCalls.push({ body: body ?? {} });
        const job = enqueueJob(state, {
          project_id: String(body?.project_id ?? ''),
          type: String(body?.type ?? 'full_pipeline') as JobType,
          scene_ids: Array.isArray(body?.scene_ids) ? (body.scene_ids as string[]) : null,
        });
        return jsonResponse(202, job);
      }

      const scriptMatch = /^\/projects\/([^/]+)\/script:generate$/.exec(path);
      if (method === 'POST' && scriptMatch) {
        const projectId = decodeURIComponent(scriptMatch[1]);
        state.scriptGenerateCalls.push({ projectId, body: body ?? {} });
        const job = enqueueJob(state, { project_id: projectId, type: 'script' });
        return jsonResponse(202, job);
      }

      const scriptImportMatch = /^\/projects\/([^/]+)\/script:import$/.exec(path);
      if (method === 'POST' && scriptImportMatch) {
        const projectId = decodeURIComponent(scriptImportMatch[1]);
        state.scriptImportCalls.push({ projectId, body });
        if (state.scriptImportError) {
          return jsonResponse(
            state.scriptImportError.status,
            state.scriptImportError.body,
          );
        }
        const existing = state.projects.find((item) => item.id === projectId);
        if (!existing) {
          return errorResponse(404, 'NOT_FOUND', 'Proyecto no encontrado.', null);
        }
        const importedStoryboard = body as unknown as Storyboard;
        const importedScenes = Array.isArray(importedStoryboard?.scenes)
          ? (importedStoryboard.scenes as unknown as Scene[])
          : [];
        state.scenes = [...importedScenes].sort((a, b) => a.order - b.order);
        const updated: Project = {
          ...existing,
          title:
            typeof importedStoryboard?.title === 'string'
              ? importedStoryboard.title
              : existing.title,
          topic:
            typeof importedStoryboard?.topic === 'string'
              ? importedStoryboard.topic
              : existing.topic,
          status: 'ready',
          storyboard: importedStoryboard as unknown as Project['storyboard'],
          updated_at: '2026-12-26T10:05:00.000Z',
        };
        state.projects = state.projects.map((item) =>
          item.id === projectId ? updated : item,
        );
        return jsonResponse(200, updated);
      }

      const scenesMatch = /^\/projects\/([^/]+)\/scenes$/.exec(path);
      if (method === 'GET' && scenesMatch) {
        const projectId = decodeURIComponent(scenesMatch[1]);
        return jsonResponse(200, {
          schema_version: '1.0.0',
          project_id: projectId,
          items: [...state.scenes].sort((a, b) => a.order - b.order),
        });
      }

      const regenerateMatch = /^\/projects\/([^/]+)\/scenes\/([^/]+)\/regenerate$/.exec(path);
      if (method === 'POST' && regenerateMatch) {
        const projectId = decodeURIComponent(regenerateMatch[1]);
        const sceneId = decodeURIComponent(regenerateMatch[2]);
        state.regenerateCalls.push({ projectId, sceneId, body: body ?? {} });
        const job = enqueueJob(state, {
          project_id: projectId,
          type: 'scene_regenerate',
          scene_ids: [sceneId],
        });
        return jsonResponse(202, job);
      }

      const sceneMatch = /^\/projects\/([^/]+)\/scenes\/([^/]+)$/.exec(path);
      if (method === 'PATCH' && sceneMatch) {
        const projectId = decodeURIComponent(sceneMatch[1]);
        const sceneId = decodeURIComponent(sceneMatch[2]);
        state.patchCalls.push({ projectId, sceneId, body: body ?? {} });
        if (state.patchError) {
          return jsonResponse(state.patchError.status, state.patchError.body);
        }
        const existing = state.scenes.find((scene) => scene.id === sceneId);
        if (!existing) {
          return errorResponse(404, 'NOT_FOUND', 'Escena no encontrada.', null);
        }
        const updated = { ...existing, ...(body ?? {}) } as Scene;
        state.scenes = state.scenes.map((scene) =>
          scene.id === sceneId ? updated : scene,
        );
        state.projects = state.projects.map((project) => {
          if (project.id !== projectId || !project.storyboard) return project;
          const storyboard = project.storyboard as unknown as Storyboard;
          const scenes = (storyboard.scenes as unknown as Scene[]).map((scene) =>
            scene.id === sceneId ? updated : scene,
          );
          return {
            ...project,
            storyboard: { ...storyboard, scenes } as unknown as Project['storyboard'],
          };
        });
        return jsonResponse(200, updated);
      }

      const projectMatch = /^\/projects\/([^/]+)$/.exec(path);
      if (projectMatch) {
        const projectId = decodeURIComponent(projectMatch[1]);
        const project = state.projects.find((item) => item.id === projectId);
        if (!project) {
          return errorResponse(404, 'NOT_FOUND', 'Proyecto no encontrado.', null);
        }
        if (method === 'GET' || method === 'PATCH') {
          return jsonResponse(200, project);
        }
      }

      return errorResponse(404, 'NOT_FOUND', `Ruta no simulada: ${method} ${path}`, null);
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

export class MockWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readyState = MockWebSocket.CONNECTING;

  constructor(public readonly url: string) {}

  close(): void {
    this.readyState = MockWebSocket.CLOSED;
  }

  send(): void {}
}

export const SAMPLE_CAPTIONS: CaptionWord[] = [
  { word: 'Hola', startSec: 0.1, endSec: 0.45, confidence: 0.98 },
  { word: 'mundo', startSec: 0.5, endSec: 0.95, confidence: null },
];
