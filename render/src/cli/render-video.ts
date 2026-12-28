import {bundle} from '@remotion/bundler';
import {renderMedia, selectComposition, RenderInternals} from '@remotion/renderer';
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

/**
 * CLI de render headless de Laina Studio.
 *
 * Empaqueta la composición Remotion con `@remotion/bundler`, selecciona la
 * composición con `selectComposition` y codifica el MP4 con `renderMedia`
 * usando `codec: 'h264'`, `chromeMode: 'headless-shell'`,
 * `hardwareAcceleration: 'if-possible'` y `videoBitrate` (nunca `crf` junto a
 * NVENC). El render visual se hace sin audio (`muted`) y, al terminar, se
 * multiplexa la pista de locución a partir de los WAV de cada escena
 * (`scene.audio.path`) con el binario FFmpeg que trae `@remotion/renderer`.
 * Emite el progreso como JSON, una línea por evento, en stdout.
 *
 * Invocación:
 *
 *     node render/src/cli/render-video.ts <request.json>
 *
 * La petición (JSON) tiene la forma:
 *
 *     {
 *       "storyboard": { ... Storyboard según contracts/storyboard.schema.json },
 *       "outputPath": "C:/.../video.mp4",
 *       "entryPoint": "C:/.../render/src/index.ts",   // opcional
 *       "compositionId": "DemoEditorial",             // opcional (se infiere del stylePack)
 *       "codec": "h264",                              // opcional
 *       "chromeMode": "headless-shell",               // opcional
 *       "hardwareAcceleration": "if-possible",        // "if-possible" | "disable"
 *       "videoBitrate": "8M",                         // opcional
 *       "concurrency": 4,                             // opcional (entero >= 1)
 *       "audioBaseDir": "C:/.../run",                 // opcional (workspace; se infiere de outputPath)
 *       "browserExecutable": "C:/.../chrome-headless-shell.exe" // opcional
 *     }
 *
 * Cada línea de stdout es un objeto JSON con `type`:
 *   - `bundle-progress`  -> `{ "type": "bundle-progress", "progress": 0..1 }`
 *   - `progress`         -> `{ "type": "progress", "renderedFrames", "encodedFrames", "progress": 0..1, "stage" }`
 *   - `done`             -> `{ "type": "done", "output": "C:/.../video.mp4" }`
 *   - `error`            -> `{ "type": "error", "code", "message", "gpu": bool }`
 *
 * Ante un fallo de NVENC/GPU se emite `error` con `gpu: true` y el proceso
 * termina con código distinto de cero, para que el proveedor Python reintente
 * una única vez con `hardwareAcceleration: 'disable'` y concurrencia 1.
 */

type Codec =
  | 'h264'
  | 'h265'
  | 'vp8'
  | 'vp9'
  | 'av1'
  | 'mp3'
  | 'aac'
  | 'wav'
  | 'prores'
  | 'h264-mkv'
  | 'h264-ts'
  | 'gif';
type ChromeMode = 'headless-shell' | 'chrome-for-testing';
type HardwareAcceleration = 'disable' | 'if-possible' | 'required';
type VideoBitrate = `${number}${'k' | 'K' | 'M'}`;

interface RenderRequest {
  storyboard: Record<string, unknown>;
  outputPath: string;
  entryPoint?: string | null;
  compositionId?: string | null;
  codec?: Codec | null;
  chromeMode?: ChromeMode | null;
  hardwareAcceleration?: HardwareAcceleration | null;
  videoBitrate?: VideoBitrate | null;
  concurrency?: number | null;
  audioBaseDir?: string | null;
  browserExecutable?: string | null;
}

interface ResolvedRequest {
  storyboard: Record<string, unknown>;
  outputPath: string;
  entryPoint: string;
  compositionId: string;
  codec: Codec;
  chromeMode: ChromeMode;
  hardwareAcceleration: HardwareAcceleration;
  videoBitrate: VideoBitrate;
  concurrency: number;
  audioBaseDir: string;
  browserExecutable: string | null;
}

const DIR = path.dirname(fileURLToPath(import.meta.url));
const RENDER_ROOT = path.resolve(DIR, '..', '..');

const DEFAULT_ENTRY_POINT = path.join(RENDER_ROOT, 'src', 'index.ts');
const DEFAULT_PUBLIC_DIR = path.join(RENDER_ROOT, 'public');
const DEFAULT_CODEC: Codec = 'h264';
const DEFAULT_CHROME_MODE: ChromeMode = 'headless-shell';
const DEFAULT_HARDWARE_ACCELERATION: HardwareAcceleration = 'if-possible';
const DEFAULT_VIDEO_BITRATE: VideoBitrate = '8M';
const DEFAULT_CONCURRENCY = 4;

/** Composición Remotion registrada en `src/remotion/Root.tsx` por Style Pack. */
const COMPOSITION_BY_STYLE_PACK: Record<string, string> = {
  editorial: 'DemoEditorial',
  neobrutalism: 'DemoNeobrutalism',
};

const GPU_ERROR_MARKERS = [
  'nvenc',
  'h264_nvenc',
  'hevc_nvenc',
  'cuda',
  'cudnn',
  'cublas',
  'out of memory',
  'oom',
  'hardware acceleration',
  'hardwareacceleration',
  'gpu',
];

function emit(event: unknown): void {
  process.stdout.write(JSON.stringify(event) + '\n');
}

function isGpuError(message: string): boolean {
  const lower = message.toLowerCase();
  return GPU_ERROR_MARKERS.some((marker) => lower.includes(marker));
}

class RenderFailure extends Error {
  readonly code: string;
  readonly gpu: boolean;

  constructor(code: string, gpu: boolean, message: string) {
    super(message);
    this.code = code;
    this.gpu = gpu;
  }
}

function fail(code: string, message: string, gpu = false): never {
  throw new RenderFailure(code, gpu, message);
}

const FFMPEG_SAMPLE_RATE = 24000;
const AUDIO_CODEC = 'aac';
const AUDIO_BITRATE = '192k';

interface SceneAudioRef {
  path?: unknown;
}

interface StoryboardSceneRef {
  durationSec?: unknown;
  audio?: SceneAudioRef | null;
}

interface AudioMuxPlan {
  inputs: string[];
  filterGraph: string;
}

/**
 * Resuelve el workspace base de las rutas de audio.
 *
 * Cada `scene.audio.path` es relativo al workspace del proyecto e incluye la
 * subcarpeta `audio/` (por ejemplo `audio/escena-01-<hash>.wav`), tal como
 * define `contracts/storyboard.schema.json`. Si la petición no trae
 * `audioBaseDir` explícito, se infiere de la convención del pipeline: el MP4
 * vive en `<workspace>/output/video.mp4`.
 */
function resolveAudioBaseDir(request: RenderRequest, outputPath: string): string {
  if (
    typeof request.audioBaseDir === 'string' &&
    request.audioBaseDir.trim().length > 0
  ) {
    return path.resolve(request.audioBaseDir);
  }
  return path.resolve(path.dirname(outputPath), '..');
}

/**
 * Construye el plan de multiplexado: la lista de WAV por escena y el grafo de
 * filtros que coloca cada locución en su instante exacto dentro de la línea de
 * tiempo (adelay + amix sin normalizar) y ajusta la pista a la duración del
 * video (apad + atrim). Devuelve `null` si ninguna escena trae audio.
 */
function planAudioMux(
  storyboard: Record<string, unknown>,
  audioBaseDir: string,
): AudioMuxPlan | null {
  const fps =
    typeof storyboard.fps === 'number' && storyboard.fps > 0
      ? storyboard.fps
      : 30;
  const scenes = Array.isArray(storyboard.scenes) ? storyboard.scenes : [];

  const entries: Array<{wavPath: string; delayMs: number}> = [];
  let frameCursor = 0;

  for (const rawScene of scenes) {
    const scene = rawScene as StoryboardSceneRef;
    const durationSec =
      typeof scene.durationSec === 'number' && scene.durationSec > 0
        ? scene.durationSec
        : 0;
    const sceneFrames = Math.max(1, Math.round(durationSec * fps));
    const audio = scene.audio as SceneAudioRef | null | undefined;
    if (audio && typeof audio.path === 'string' && audio.path.length > 0) {
      const wavPath = path.isAbsolute(audio.path)
        ? audio.path
        : path.resolve(audioBaseDir, audio.path);
      entries.push({
        wavPath,
        delayMs: Math.round((frameCursor / fps) * 1000),
      });
    }
    frameCursor += sceneFrames;
  }

  if (entries.length === 0) {
    return null;
  }

  const videoDurationSec = frameCursor / fps;
  const filterParts = entries.map(
    (entry, index) =>
      `[${index}:a]aresample=${FFMPEG_SAMPLE_RATE},adelay=${entry.delayMs}:all=1[a${index}]`,
  );
  const mixLabels = entries.map((_, index) => `[a${index}]`).join('');
  const filterGraph = [
    ...filterParts,
    `${mixLabels}amix=inputs=${entries.length}:normalize=0,apad=whole_dur=${videoDurationSec},atrim=0:${videoDurationSec}[aout]`,
  ].join(';');

  return {
    inputs: entries.map((entry) => entry.wavPath),
    filterGraph,
  };
}

/**
 * Multiplexa la pista de audio sobre el MP4 visual usando el binario FFmpeg que
 * trae `@remotion/renderer` (cero rutas fijas y cero dependencias externas).
 */
function muxAudio(
  ffmpegPath: string,
  plan: AudioMuxPlan,
  videoPath: string,
): void {
  const tempOutput = `${videoPath}.with-audio.mp4`;
  const videoInputIndex = plan.inputs.length;
  const args: string[] = ['-y', '-hide_banner', '-loglevel', 'error'];
  for (const wavPath of plan.inputs) {
    args.push('-i', wavPath);
  }
  args.push(
    '-i', videoPath,
    '-filter_complex', plan.filterGraph,
    '-map', `${videoInputIndex}:v:0`,
    '-map', '[aout]',
    '-c:v', 'copy',
    '-c:a', AUDIO_CODEC,
    '-b:a', AUDIO_BITRATE,
    tempOutput,
  );

  const result = spawnSync(ffmpegPath, args, {encoding: 'utf8'});
  if (result.error) {
    fail(
      'RENDER_AUDIO_MUX_ERROR',
      `No se pudo ejecutar FFmpeg para multiplexar el audio: ${result.error.message}`,
    );
  }
  if (result.status !== 0) {
    const detail = (result.stderr ?? '').trim();
    fail(
      'RENDER_AUDIO_MUX_ERROR',
      `FFmpeg falló al multiplexar el audio${detail ? `: ${detail}` : ''}.`,
    );
  }

  fs.rmSync(videoPath, {force: true});
  fs.renameSync(tempOutput, videoPath);
}

/** Añade la pista de audio de las escenas al MP4 visual recién renderizado. */
function muxSceneAudio(request: ResolvedRequest): void {
  const plan = planAudioMux(request.storyboard, request.audioBaseDir);
  if (plan === null) {
    return;
  }
  const ffmpegPath = RenderInternals.getExecutablePath({
    type: 'ffmpeg',
    indent: false,
    logLevel: 'error',
    binariesDirectory: null,
  });
  muxAudio(ffmpegPath, plan, request.outputPath);
}

function readRequest(): RenderRequest {
  const requestPath = process.argv[2];
  if (!requestPath) {
    fail('RENDER_INVALID_ARGS', 'Falta la ruta del archivo de petición JSON.');
  }

  let raw: unknown;
  try {
    raw = JSON.parse(fs.readFileSync(requestPath, 'utf8')) as unknown;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    fail('RENDER_INVALID_REQUEST', `No se pudo leer la petición: ${message}`);
  }

  if (typeof raw !== 'object' || raw === null) {
    fail('RENDER_INVALID_REQUEST', 'La petición debe ser un objeto JSON.');
  }
  return raw as RenderRequest;
}

function resolveCompositionId(request: RenderRequest): string {
  if (request.compositionId) {
    return request.compositionId;
  }
  const stylePack = request.storyboard?.stylePack;
  if (typeof stylePack === 'string' && COMPOSITION_BY_STYLE_PACK[stylePack]) {
    return COMPOSITION_BY_STYLE_PACK[stylePack];
  }
  fail(
    'RENDER_INVALID_REQUEST',
    `No se pudo determinar el composition id: falta "compositionId" o el "storyboard.stylePack" no está registrado (${String(
      stylePack,
    )}).`,
  );
}

function resolveRequest(request: RenderRequest): ResolvedRequest {
  const storyboard = request.storyboard;
  if (typeof storyboard !== 'object' || storyboard === null) {
    fail('RENDER_INVALID_REQUEST', 'La petición no incluye un "storyboard" válido.');
  }
  if (!request.outputPath || typeof request.outputPath !== 'string') {
    fail('RENDER_INVALID_REQUEST', 'La petición no incluye un "outputPath" válido.');
  }
  if (request.concurrency !== undefined && request.concurrency !== null) {
    if (!Number.isInteger(request.concurrency) || request.concurrency < 1) {
      fail('RENDER_INVALID_REQUEST', `"concurrency" inválida: ${String(request.concurrency)}.`);
    }
  }

  const outputPath = path.resolve(request.outputPath);
  const browserExecutable =
    typeof request.browserExecutable === 'string' &&
    request.browserExecutable.trim().length > 0
      ? request.browserExecutable
      : null;
  return {
    storyboard,
    outputPath,
    entryPoint: request.entryPoint ?? DEFAULT_ENTRY_POINT,
    compositionId: resolveCompositionId(request),
    codec: request.codec ?? DEFAULT_CODEC,
    chromeMode: request.chromeMode ?? DEFAULT_CHROME_MODE,
    hardwareAcceleration:
      request.hardwareAcceleration ?? DEFAULT_HARDWARE_ACCELERATION,
    videoBitrate: request.videoBitrate ?? DEFAULT_VIDEO_BITRATE,
    concurrency: request.concurrency ?? DEFAULT_CONCURRENCY,
    audioBaseDir: resolveAudioBaseDir(request, outputPath),
    browserExecutable,
  };
}

async function render(): Promise<void> {
  const request = resolveRequest(readRequest());

  const outputDir = path.dirname(request.outputPath);
  fs.mkdirSync(outputDir, {recursive: true});

  let serveUrl: string;
  try {
    serveUrl = await bundle({
      entryPoint: request.entryPoint,
      publicDir: DEFAULT_PUBLIC_DIR,
      onProgress: (progress: number) => {
        emit({type: 'bundle-progress', progress: progress / 100});
      },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    fail('RENDER_BUNDLE_ERROR', `Fallo al empaquetar la composición: ${message}`);
  }

  const inputProps = request.storyboard;
  const browserOptions =
    request.browserExecutable !== null
      ? {browserExecutable: request.browserExecutable}
      : {};
  let composition;
  try {
    composition = await selectComposition({
      serveUrl,
      id: request.compositionId,
      inputProps,
      ...browserOptions,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    fail(
      'RENDER_COMPOSITION_ERROR',
      `No se pudo seleccionar la composición '${request.compositionId}': ${message}`,
    );
  }

  try {
    await renderMedia({
      composition,
      serveUrl,
      codec: request.codec,
      outputLocation: request.outputPath,
      inputProps,
      chromeMode: request.chromeMode,
      hardwareAcceleration: request.hardwareAcceleration,
      videoBitrate: request.videoBitrate,
      concurrency: request.concurrency,
      overwrite: true,
      muted: true,
      ...browserOptions,
      onProgress: ({renderedFrames, encodedFrames, progress, stitchStage}) => {
        emit({
          type: 'progress',
          renderedFrames,
          encodedFrames,
          progress,
          stage: stitchStage,
        });
      },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    const gpu = isGpuError(message);
    emit({
      type: 'error',
      code: gpu ? 'RENDER_GPU_ERROR' : 'RENDER_ENCODE_ERROR',
      message,
      gpu,
    });
    process.exitCode = 1;
    return;
  }

  try {
    muxSceneAudio(request);
  } catch (err) {
    if (err instanceof RenderFailure) {
      emit({type: 'error', code: err.code, message: err.message, gpu: err.gpu});
    } else {
      const message = err instanceof Error ? err.message : String(err);
      emit({type: 'error', code: 'RENDER_AUDIO_MUX_ERROR', message, gpu: false});
    }
    process.exitCode = 1;
    return;
  }

  emit({type: 'done', output: request.outputPath});
}

async function main(): Promise<void> {
  try {
    await render();
  } catch (err) {
    if (err instanceof RenderFailure) {
      emit({type: 'error', code: err.code, message: err.message, gpu: err.gpu});
      process.exitCode = 1;
      return;
    }
    const message = err instanceof Error ? err.message : String(err);
    emit({
      type: 'error',
      code: 'RENDER_UNEXPECTED_ERROR',
      message,
      gpu: isGpuError(message),
    });
    process.exitCode = 1;
  }
}

void main();
