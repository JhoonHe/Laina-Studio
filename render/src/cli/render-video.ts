import {bundle} from '@remotion/bundler';
import {renderMedia, selectComposition} from '@remotion/renderer';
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
 * NVENC). Emite el progreso como JSON, una línea por evento, en stdout.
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
 *       "concurrency": 4                              // opcional (entero >= 1)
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

  return {
    storyboard,
    outputPath: path.resolve(request.outputPath),
    entryPoint: request.entryPoint ?? DEFAULT_ENTRY_POINT,
    compositionId: resolveCompositionId(request),
    codec: request.codec ?? DEFAULT_CODEC,
    chromeMode: request.chromeMode ?? DEFAULT_CHROME_MODE,
    hardwareAcceleration:
      request.hardwareAcceleration ?? DEFAULT_HARDWARE_ACCELERATION,
    videoBitrate: request.videoBitrate ?? DEFAULT_VIDEO_BITRATE,
    concurrency: request.concurrency ?? DEFAULT_CONCURRENCY,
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
  let composition;
  try {
    composition = await selectComposition({
      serveUrl,
      id: request.compositionId,
      inputProps,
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
