import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../App';

// `render/` tiene su propia copia de `react` y `remotion` en node_modules.
// En la app real Vite las deduplica (`resolve.dedupe`); en esta prueba E2E
// redirigimos las importaciones de la composición visual a las copias que usa
// `@remotion/player` en `app-desktop` para compartir contexto y React.
vi.mock('../../../render/node_modules/react/index.js', async () => await import('react'));
vi.mock(
  '../../../render/node_modules/react/jsx-runtime.js',
  async () => await import('react/jsx-runtime'),
);
vi.mock(
  '../../../render/node_modules/react/jsx-dev-runtime.js',
  async () => await import('react/jsx-dev-runtime'),
);
vi.mock(
  '../../../render/node_modules/remotion/dist/esm/index.mjs',
  async () => await import('remotion'),
);

// ---------------------------------------------------------------------------
// Bootstrap del servidor FastAPI real con proveedores deterministas/mock.
// Se ejecuta como subproceso Python (sin GPU ni red) y anuncia su puerto por
// stdout con el mismo protocolo `engine.listening` que usa el host Rust.
// ---------------------------------------------------------------------------

const BOOTSTRAP_SOURCE = String.raw`
import json
import os
import threading
import wave
from pathlib import Path

import uvicorn

from engine.api import app as app_module
from engine.api.app import create_app
from engine.api.server import create_loopback_socket, format_listening_event
from engine.config import Settings
from engine.core.catalog_validator import CatalogValidator
from engine.core.hashing import hash_audio
from engine.core.models.storyboard import CaptionWord, SceneAudio
from engine.core.pipeline import Pipeline
from engine.providers.script_mock import MockScriptProvider

CATALOG_PATH = Path(os.environ["LAINA_E2E_CATALOG"])
FIXTURE_DIR = Path(os.environ["LAINA_E2E_FIXTURE_DIR"])
CALLS_LOG = FIXTURE_DIR / "provider_calls.jsonl"
_LOG_LOCK = threading.Lock()


def record_call(entry):
    with _LOG_LOCK:
        with CALLS_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")


class DeterministicScriptProvider:
    def __init__(self):
        self._inner = MockScriptProvider(catalog_path=CATALOG_PATH)

    async def generate(self, *, topic):
        record_call({"provider": "script", "op": "generate", "topic": topic})
        return await self._inner.generate(topic=topic)


class DeterministicTTSProvider:
    async def synthesize(self, *, scene, voice, output_dir):
        provider = getattr(voice.provider, "value", voice.provider)
        content_hash = hash_audio(
            narration=scene.narration,
            provider=str(provider),
            voice_id=voice.voiceId,
            speed=voice.speed,
        )
        filename = f"{scene.id}-{content_hash[:16]}.wav"
        target = Path(output_dir) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        if not existed:
            with wave.open(str(target), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(24000)
                wav.writeframes(b"\x00\x00" * 12000)
        record_call({
            "provider": "tts",
            "scene_id": scene.id,
            "outcome": "cache_hit" if existed else "synthesized",
            "path": filename,
        })
        return SceneAudio(
            path=filename,
            sampleRate=24000,
            durationSec=0.5,
            contentHash=content_hash,
        )


class DeterministicTranscriber:
    async def transcribe(self, *, audio):
        record_call({"provider": "transcribe", "audio": audio.path})
        return [
            CaptionWord(word="Hola", startSec=0.0, endSec=0.2, confidence=0.99),
            CaptionWord(word="mundo", startSec=0.25, endSec=0.45, confidence=0.98),
        ]


class DeterministicRenderer:
    async def render(self, *, storyboard, output_path):
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
        payload = header + bytes((i % 251 for i in range(8192 - len(header))))
        target.write_bytes(payload)
        record_call({
            "provider": "render",
            "scenes": [scene.id for scene in storyboard.scenes],
            "output": target.name,
            "size": len(payload),
        })
        return str(target)


class DeterministicProviderFactory:
    def __init__(self):
        self._validator = CatalogValidator.from_catalog_file(CATALOG_PATH)

    def build_pipeline(
        self,
        *,
        workspace,
        storyboard=None,
        on_event=None,
        cancel_check=None,
        on_checkpoint=None,
        job_id=None,
        project_id=None,
        **_kwargs,
    ):
        return Pipeline(
            script_provider=DeterministicScriptProvider(),
            tts_provider=DeterministicTTSProvider(),
            transcriber=DeterministicTranscriber(),
            renderer=DeterministicRenderer(),
            workspace=workspace,
            validator=self._validator,
            on_event=on_event,
            cancel_check=cancel_check,
            on_checkpoint=on_checkpoint,
            job_id=job_id,
            project_id=project_id,
        )


def main():
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    app_module.ProviderFactory = lambda **_kwargs: DeterministicProviderFactory()
    settings = Settings()
    sock = create_loopback_socket(settings.laina_engine_port)
    port = int(sock.getsockname()[1])
    app = create_app(settings=settings)
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)

    def _request_shutdown():
        server.should_exit = True

    app.state.shutdown_hook = _request_shutdown
    print(format_listening_event(port), flush=True)
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
`;

interface EngineProcess {
  child: ChildProcess;
  baseUrl: string;
  port: number;
  token: string;
  stderr: () => string;
}

interface ProviderCall {
  provider: string;
  op?: string;
  topic?: string;
  scene_id?: string;
  outcome?: string;
  path?: string;
  audio?: string;
  scenes?: string[];
  output?: string;
  size?: number;
}

interface ProjectDto {
  id: string;
  title: string;
  status: string;
  output_video_path: string | null;
  storyboard: { scenes: Array<{ id: string }> } | null;
}

interface SceneDto {
  id: string;
  narration: string;
  onScreenText: string;
  audio: { path: string } | null;
  captions: Array<{ word: string }>;
  composition: Record<string, unknown>;
}

interface JobDto {
  id: string;
  type: string;
  status: string;
  phase: string;
  scene_ids: string[] | null;
  progress: number;
}

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const engineDir = path.join(repoRoot, 'engine');
const catalogPath = path.join(repoRoot, 'render', 'src', 'remotion', 'catalog.json');

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForCondition<T>(
  probe: () => Promise<T | null | undefined | false> | T | null | undefined | false,
  timeoutMs: number,
  message: string,
): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown = null;
  while (Date.now() < deadline) {
    try {
      const value = await probe();
      if (value) return value;
    } catch (error) {
      lastError = error;
    }
    await wait(75);
  }
  throw new Error(
    `${message}${lastError instanceof Error ? ` (último error: ${lastError.message})` : ''}`,
  );
}

function resolveWsWebSocket(): typeof WebSocket {
  const require = createRequire(import.meta.url);
  const candidates = [
    'ws',
    path.join(repoRoot, 'render', 'node_modules', 'ws'),
    path.join(repoRoot, 'node_modules', 'ws'),
  ];
  for (const candidate of candidates) {
    try {
      const loaded = require(candidate) as { WebSocket?: typeof WebSocket } | typeof WebSocket;
      const ctor =
        typeof loaded === 'function'
          ? loaded
          : (loaded as { WebSocket?: typeof WebSocket }).WebSocket;
      if (typeof ctor === 'function') return ctor;
    } catch {
      // Probar el siguiente candidato.
    }
  }
  throw new Error('No se encontró una implementación WebSocket compatible (ws).');
}

function installBrowserPolyfills(): void {
  // En jsdom + Node 24 el WebSocket global de undici choca con el Event de
  // jsdom; usamos la implementación ws (la misma que usa el entorno de render)
  // para el canal real /ws/events del motor.
  vi.stubGlobal('WebSocket', resolveWsWebSocket());

  if (typeof globalThis.ResizeObserver === 'undefined') {
    class ResizeObserverStub {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    }
    Object.defineProperty(globalThis, 'ResizeObserver', {
      configurable: true,
      value: ResizeObserverStub,
    });
  }
  if (typeof globalThis.matchMedia === 'undefined') {
    Object.defineProperty(globalThis, 'matchMedia', {
      configurable: true,
      value: () => ({
        matches: false,
        media: '',
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }
  if (!document.fonts) {
    Object.defineProperty(document, 'fonts', {
      configurable: true,
      value: {
        load: async () => [],
        ready: Promise.resolve(),
      },
    });
  }
}

function pythonCommand(bootstrapPath: string): { command: string; args: string[]; cwd: string } {
  const venvPython =
    process.platform === 'win32'
      ? path.join(engineDir, '.venv', 'Scripts', 'python.exe')
      : path.join(engineDir, '.venv', 'bin', 'python');
  if (fs.existsSync(venvPython)) {
    return { command: venvPython, args: [bootstrapPath], cwd: engineDir };
  }
  return {
    command: 'uv',
    args: ['run', '--directory', engineDir, 'python', bootstrapPath],
    cwd: engineDir,
  };
}

async function startEngine(tempDir: string, token: string): Promise<EngineProcess> {
  const dataDir = path.join(tempDir, 'data');
  const fixtureDir = path.join(tempDir, 'fixtures');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(fixtureDir, { recursive: true });
  const bootstrapPath = path.join(tempDir, 'e2e_bootstrap.py');
  fs.writeFileSync(bootstrapPath, BOOTSTRAP_SOURCE, 'utf-8');

  const launch = pythonCommand(bootstrapPath);
  const child = spawn(launch.command, launch.args, {
    cwd: launch.cwd,
    env: {
      ...process.env,
      LAINA_DATA_DIR: dataDir,
      LAINA_SESSION_TOKEN: token,
      LAINA_ENGINE_PORT: '0',
      LAINA_WS_HEARTBEAT_SEC: '60',
      LAINA_E2E_CATALOG: catalogPath,
      LAINA_E2E_FIXTURE_DIR: fixtureDir,
      PYTHONUNBUFFERED: '1',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });

  let stderr = '';
  child.stderr.on('data', (chunk: Buffer) => {
    stderr += chunk.toString('utf-8');
  });

  const port = await new Promise<number>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`Timeout esperando engine.listening. stderr=${stderr}`));
    }, 30_000);
    const lines = readline.createInterface({ input: child.stdout });
    let settled = false;
    lines.on('line', (line) => {
      if (settled) return;
      try {
        const parsed = JSON.parse(line) as {
          event?: string;
          host?: string;
          port?: number;
        };
        if (
          parsed.event === 'engine.listening' &&
          parsed.host === '127.0.0.1' &&
          typeof parsed.port === 'number' &&
          parsed.port > 0
        ) {
          settled = true;
          clearTimeout(timer);
          resolve(parsed.port);
        }
      } catch {
        // Línea informativa de Python/uvicorn: ignorar.
      }
    });
    child.once('error', (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(error);
    });
    child.once('exit', (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(new Error(`El motor terminó antes del handshake (code=${code}). stderr=${stderr}`));
    });
  });

  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForCondition(
    async () => {
      try {
        const response = await fetch(`${baseUrl}/health`);
        return response.ok ? true : false;
      } catch {
        return false;
      }
    },
    20_000,
    'El motor FastAPI no respondió 200 en GET /health',
  );

  return { child, baseUrl, port, token, stderr: () => stderr };
}

async function stopEngine(engine: EngineProcess): Promise<void> {
  if (engine.child.exitCode === null) {
    try {
      await fetch(`${engine.baseUrl}/shutdown`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${engine.token}` },
      });
    } catch {
      // El servidor pudo cerrarse antes de responder.
    }
  }
  await new Promise<void>((resolve) => {
    if (engine.child.exitCode !== null) {
      resolve();
      return;
    }
    const timer = setTimeout(() => {
      engine.child.kill();
      resolve();
    }, 8_000);
    engine.child.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

function readProviderCalls(fixtureDir: string): ProviderCall[] {
  const file = path.join(fixtureDir, 'provider_calls.jsonl');
  if (!fs.existsSync(file)) return [];
  return fs
    .readFileSync(file, 'utf-8')
    .split(/\r?\n/)
    .filter((line) => line.trim() !== '')
    .map((line) => JSON.parse(line) as ProviderCall);
}

describe('E2E Fase 3 — Frontend ↔ motor FastAPI real', () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it(
    'recorre crear proyecto → guion → editar escena → vista previa → regenerar escena → render → WS → MP4 Final (Range/206)',
    async () => {
      installBrowserPolyfills();
      const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'laina-phase3-e2e-'));
      const fixtureDir = path.join(tempDir, 'fixtures');
      const token = `phase3-e2e-${crypto.randomUUID()}`;
      let engine: EngineProcess | null = null;
      let unmount: (() => void) | null = null;

      try {
        engine = await startEngine(tempDir, token);

        vi.stubEnv('VITE_LAINA_ENGINE_URL', engine.baseUrl);
        vi.stubEnv('VITE_LAINA_SESSION_TOKEN', token);

        const apiFetch = async <T,>(pathname: string, init?: RequestInit): Promise<T> => {
          const headers = new Headers(init?.headers);
          headers.set('Authorization', `Bearer ${token}`);
          if (init?.body !== undefined && !headers.has('Content-Type')) {
            headers.set('Content-Type', 'application/json');
          }
          const response = await fetch(`${engine!.baseUrl}${pathname}`, {
            ...init,
            headers,
          });
          const text = await response.text();
          if (!response.ok) {
            throw new Error(`${init?.method ?? 'GET'} ${pathname} → ${response.status}: ${text}`);
          }
          return (text ? JSON.parse(text) : null) as T;
        };

        const user = userEvent.setup({ delay: null });
        const view = render(<App />);
        unmount = view.unmount;

        // Conexión real: REST + WebSocket /ws/events.
        await screen.findByText('REST conectada');
        await screen.findByText('WS conectado', undefined, { timeout: 15_000 });
        expect(await screen.findByText(/Aún no hay proyectos/)).toBeInTheDocument();

        // 1) Crear proyecto desde la interfaz.
        await user.click(screen.getByRole('button', { name: 'Nuevo proyecto' }));
        const createDialog = screen.getByRole('dialog', { name: 'Nuevo proyecto' });
        await waitFor(() =>
          expect(
            within(createDialog).getByLabelText(/Estilo visual/).querySelectorAll('option')
              .length,
          ).toBeGreaterThanOrEqual(2),
        );
        await user.type(
          within(createDialog).getByLabelText(/Tema/),
          'La energía solar en casa',
        );
        await user.type(within(createDialog).getByLabelText(/Título/), 'Energía solar');
        await user.click(within(createDialog).getByRole('button', { name: 'Crear proyecto' }));
        await waitFor(() =>
          expect(screen.queryByRole('dialog', { name: 'Nuevo proyecto' })).not.toBeInTheDocument(),
        );
        expect(await screen.findByRole('heading', { name: 'Energía solar' })).toBeInTheDocument();

        const projects = await apiFetch<{ items: ProjectDto[] }>('/projects');
        expect(projects.items).toHaveLength(1);
        const projectId = projects.items[0].id;
        expect(projects.items[0].storyboard).toBeNull();

        await user.click(screen.getByRole('button', { name: 'Abrir estudio' }));
        expect(
          await screen.findByRole('region', { name: 'Estudio del proyecto' }),
        ).toBeInTheDocument();
        expect(
          screen.getByText('Genera un guion para ver la composición en vivo.'),
        ).toBeInTheDocument();

        // 2) Generar guion: trabajo real en cola + eventos WS reales.
        await user.click(screen.getByRole('button', { name: 'Generar guion' }));
        expect(await screen.findByText('Generación de guion encolada.')).toBeInTheDocument();

        const sceneList = await screen.findByRole(
          'list',
          { name: 'Lista de escenas' },
          { timeout: 30_000 },
        );
        expect(within(sceneList).getAllByRole('listitem')).toHaveLength(4);

        const scenesAfterScript = await apiFetch<{ items: SceneDto[] }>(
          `/projects/${projectId}/scenes`,
        );
        expect(scenesAfterScript.items).toHaveLength(4);
        const scene1 = scenesAfterScript.items.find((scene) => scene.id === 'scene-01');
        expect(scene1).toBeDefined();

        // 3) Vista previa con Remotion Player real: 4 escenas × 10 s × 30 fps.
        expect(await screen.findByText('1200 fotogramas · 30 fps')).toBeInTheDocument();
        const previewRegion = screen.getByRole('region', { name: 'Vista previa' });
        expect(previewRegion).toBeInTheDocument();
        // La composición real de `render/src/remotion/` está montada en el Player.
        expect(
          await within(previewRegion).findByText('Laina Studio · Demo visual'),
        ).toBeInTheDocument();
        expect(within(previewRegion).getByText('LAINA STUDIO')).toBeInTheDocument();

        // 4) Editar escena con composición derivada de catalog.json.
        const editorRegion = screen.getByRole('region', { name: 'Editor de escena' });
        const stylePackSelect = within(editorRegion).getByLabelText(
          /Style Pack \(stylePack\)/,
        ) as HTMLSelectElement;
        const stylePackValues = Array.from(stylePackSelect.options).map((option) => option.value);
        expect(stylePackValues).toContain('editorial');
        expect(stylePackValues).toContain('neobrutalism');
        expect(stylePackValues).not.toContain('#ff0000');

        const narration = within(editorRegion).getByLabelText(/Narración \(narration\)/);
        const editedNarration = 'Nueva narración editada sobre la energía solar en casa.';
        await user.clear(narration);
        await user.type(narration, editedNarration);

        // Borrador local visible en editor y vista previa.
        await waitFor(() => {
          expect(within(editorRegion).getByText('Borrador sin guardar')).toBeInTheDocument();
          expect(within(previewRegion).getByText('Borrador sin guardar')).toBeInTheDocument();
        });

        await user.click(within(editorRegion).getByRole('button', { name: 'Guardar cambios' }));
        expect(await within(editorRegion).findByText('Cambios guardados correctamente.')).toBeInTheDocument();
        await waitFor(() =>
          expect(within(previewRegion).queryByText('Borrador sin guardar')).not.toBeInTheDocument(),
        );

        const savedScenes = await apiFetch<{ items: SceneDto[] }>(
          `/projects/${projectId}/scenes`,
        );
        expect(savedScenes.items.find((scene) => scene.id === 'scene-01')?.narration).toBe(
          editedNarration,
        );

        // Validación de catálogo real en el motor: un color #hex se rechaza con 422.
        const invalidPayload = {
          composition: {
            ...scene1!.composition,
            characterColorToken: '#ff0000',
          },
        };
        const invalidResponse = await fetch(
          `${engine.baseUrl}/projects/${projectId}/scenes/scene-01`,
          {
            method: 'PATCH',
            headers: {
              Authorization: `Bearer ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify(invalidPayload),
          },
        );
        expect(invalidResponse.status).toBe(422);
        const invalidBody = (await invalidResponse.json()) as { code?: string };
        expect(invalidBody.code).toBe('CATALOG_VALIDATION_ERROR');

        // 5) Regenerar solo la escena editada (tts + transcribe, sin render).
        const renderStepCheckbox = within(editorRegion).getByRole('checkbox', {
          name: 'render (video)',
        });
        await user.click(renderStepCheckbox);
        await user.click(within(editorRegion).getByRole('button', { name: 'Regenerar escena' }));
        expect(
          await within(editorRegion).findByText('Regeneración de escena encolada.'),
        ).toBeInTheDocument();

        await waitForCondition(
          async () => {
            const jobs = await apiFetch<{ items: JobDto[] }>(
              `/jobs?project_id=${encodeURIComponent(projectId)}`,
            );
            const regenerateJob = jobs.items.find((job) => job.type === 'scene_regenerate');
            return regenerateJob?.status === 'done' ? true : false;
          },
          30_000,
          'El trabajo scene_regenerate no terminó en done',
        );

        await waitForCondition(
          async () => {
            const scenes = await apiFetch<{ items: SceneDto[] }>(
              `/projects/${projectId}/scenes`,
            );
            const target = scenes.items.find((scene) => scene.id === 'scene-01');
            return target?.audio && target.captions.length > 0 ? true : false;
          },
          10_000,
          'La escena regenerada no persistió audio/captions',
        );

        const callsAfterRegenerate = readProviderCalls(fixtureDir);
        expect(callsAfterRegenerate.filter((call) => call.provider === 'script')).toHaveLength(1);
        expect(
          callsAfterRegenerate.filter((call) => call.provider === 'tts'),
        ).toEqual([
          expect.objectContaining({ scene_id: 'scene-01', outcome: 'synthesized' }),
        ]);
        expect(
          callsAfterRegenerate.filter((call) => call.provider === 'transcribe'),
        ).toHaveLength(1);
        expect(
          callsAfterRegenerate.filter((call) => call.provider === 'render'),
        ).toHaveLength(0);

        const scenesAfterRegenerate = await apiFetch<{ items: SceneDto[] }>(
          `/projects/${projectId}/scenes`,
        );
        expect(
          scenesAfterRegenerate.items.find((scene) => scene.id === 'scene-01')?.audio,
        ).not.toBeNull();
        expect(
          scenesAfterRegenerate.items
            .filter((scene) => scene.id !== 'scene-01')
            .every((scene) => scene.audio === null),
        ).toBe(true);

        // La UI refleja voz y subtítulos de la escena regenerada.
        await waitFor(() => {
          const sceneListItems = within(sceneList).getAllByRole('listitem');
          expect(within(sceneListItems[0]).getByText('Voz lista')).toBeInTheDocument();
          expect(within(sceneListItems[0]).getByText('Subtítulos listos')).toBeInTheDocument();
        });

        // 6) Completar render: MP4 final + evento job.completed por WS.
        const renderButton = screen.getByRole('button', { name: 'Render (render)' });
        await waitFor(() => expect(renderButton).not.toBeDisabled());
        await user.click(renderButton);

        await waitForCondition(
          async () => {
            const jobs = await apiFetch<{ items: JobDto[] }>(
              `/jobs?project_id=${encodeURIComponent(projectId)}`,
            );
            const renderJob = jobs.items.find((job) => job.type === 'render');
            return renderJob?.status === 'done' ? true : false;
          },
          30_000,
          'El trabajo render no terminó en done',
        );

        const projectAfterRender = await apiFetch<ProjectDto>(`/projects/${projectId}`);
        expect(projectAfterRender.output_video_path).toBe('output/video.mp4');
        expect(projectAfterRender.status).toBe('done');

        const callsAfterRender = readProviderCalls(fixtureDir);
        const renderCalls = callsAfterRender.filter((call) => call.provider === 'render');
        expect(renderCalls).toHaveLength(1);
        expect(renderCalls[0].scenes).toEqual([
          'scene-01',
          'scene-02',
          'scene-03',
          'scene-04',
        ]);

        // 7) Eventos reales por /ws/events visibles en la UI.
        const eventLogButton = screen.getByRole('button', { name: /Ver log de eventos/i });
        await user.click(eventLogButton);
        const logDialog = await screen.findByRole('dialog', { name: 'Log de eventos' });
        await waitFor(() => {
          expect(within(logDialog).getAllByText('job.created').length).toBeGreaterThanOrEqual(3);
          expect(within(logDialog).getAllByText('job.completed').length).toBeGreaterThanOrEqual(3);
          expect(within(logDialog).getAllByText('job.scene_completed').length).toBeGreaterThanOrEqual(2);
        });
        await user.click(within(logDialog).getByRole('button', { name: 'Cerrar' }));

        // 8) Pestaña MP4 Final: <video> servido con streaming Range/206.
        const mp4Tab = await screen.findByRole(
          'tab',
          { name: 'MP4 Final' },
          { timeout: 15_000 },
        );
        await user.click(mp4Tab);
        const video = await screen.findByTestId('output-video');
        const mediaSrc = video.getAttribute('src') ?? '';
        expect(mediaSrc).toContain(`/projects/${encodeURIComponent(projectId)}/media`);
        expect(mediaSrc).toContain('path=output%2Fvideo.mp4');
        expect(mediaSrc).toContain(`token=${encodeURIComponent(token)}`);

        const rangeResponse = await fetch(mediaSrc, {
          headers: { Range: 'bytes=0-1023' },
        });
        expect(rangeResponse.status).toBe(206);
        expect(rangeResponse.headers.get('accept-ranges')).toBe('bytes');
        expect(rangeResponse.headers.get('content-range')).toBe('bytes 0-1023/8192');
        expect(rangeResponse.headers.get('content-type')).toContain('video/mp4');
        const chunk = new Uint8Array(await rangeResponse.arrayBuffer());
        expect(chunk).toHaveLength(1024);
        expect(new TextDecoder().decode(chunk.slice(4, 8))).toBe('ftyp');

        const fullResponse = await fetch(mediaSrc);
        expect(fullResponse.status).toBe(200);
        expect(fullResponse.headers.get('accept-ranges')).toBe('bytes');
        const fullBytes = new Uint8Array(await fullResponse.arrayBuffer());
        expect(fullBytes).toHaveLength(8192);

        expect(engine.stderr()).not.toContain(token);
      } finally {
        unmount?.();
        if (engine) {
          await stopEngine(engine);
        }
        vi.unstubAllEnvs();
        vi.unstubAllGlobals();
        try {
          fs.rmSync(tempDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
        } catch {
          // Limpieza best-effort del directorio temporal en Windows.
        }
      }
    },
    120_000,
  );
});
