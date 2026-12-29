import { useEffect, useMemo, useRef, useState } from 'react';
import { Player } from '@remotion/player';
import type { PlayerRef } from '@remotion/player';
import type { Project } from '../../api/client';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';
import type { Scene } from '../../types/storyboard.generated';
import type { Storyboard as RemotionStoryboard } from '../../../../render/src/remotion/templates/types';
import {
  buildSceneFrameSpans,
  FALLBACK_FPS,
  sceneDurationInFrames,
  totalDurationInFrames,
  type SceneFrameSpan,
} from './frameTimeline';
import { OutputVideoPanel } from './OutputVideoPanel';
import { PreviewComposition } from './PreviewComposition';

export interface PreviewPanelProps {
  project: Project;
  /** Escenas ordenadas del proyecto (persistidas). */
  scenes: Scene[];
  selectedSceneId: string | null;
  /** Borrador local de la escena seleccionada, o null si no hay cambios sin guardar. */
  draftScene: Scene | null;
}

type PreviewMode = 'full' | 'single';
type PreviewTab = 'preview' | 'mp4';

function sortScenes(scenes: Scene[]): Scene[] {
  return [...scenes].sort((a, b) => a.order - b.order);
}

export function PreviewPanel({
  project,
  scenes,
  selectedSceneId,
  draftScene,
}: PreviewPanelProps) {
  const { client } = useStudio();
  const inlinePlayerRef = useRef<PlayerRef>(null);
  const expandedPlayerRef = useRef<PlayerRef>(null);
  const expandedStartFrameRef = useRef(0);
  const pendingInlineSeekRef = useRef<number | null>(null);

  const [mode, setMode] = useState<PreviewMode>('full');
  const [enableAudio, setEnableAudio] = useState(false);
  const [loop, setLoop] = useState(false);
  const [tab, setTab] = useState<PreviewTab>('preview');
  const [expanded, setExpanded] = useState(false);
  const [currentFrame, setCurrentFrame] = useState(0);

  const storyboard = project.storyboard;
  const fps = storyboard?.fps ?? FALLBACK_FPS;

  const orderedScenes = useMemo(() => sortScenes(scenes), [scenes]);

  // Superpone el borrador local de la escena seleccionada sobre el storyboard.
  const effectiveScenes = useMemo(
    () =>
      orderedScenes.map((scene) =>
        draftScene && draftScene.id === scene.id ? draftScene : scene,
      ),
    [orderedScenes, draftScene],
  );

  const selectedScene = useMemo(
    () => effectiveScenes.find((scene) => scene.id === selectedSceneId) ?? null,
    [effectiveScenes, selectedSceneId],
  );

  const displayScenes = mode === 'single' ? (selectedScene ? [selectedScene] : []) : effectiveScenes;
  const durationInFrames =
    mode === 'single'
      ? selectedScene
        ? sceneDurationInFrames(selectedScene.durationSec, fps)
        : 1
      : totalDurationInFrames(effectiveScenes, fps) || 1;

  const previewStoryboard = useMemo<RemotionStoryboard | null>(() => {
    if (!storyboard) return null;
    return {
      ...storyboard,
      scenes: displayScenes,
    } as unknown as RemotionStoryboard;
  }, [storyboard, displayScenes]);

  // Mantiene los tramos actuales disponibles para el salto automático sin
  // reintroducir `effectiveScenes`/`fps` en las dependencias del efecto.
  const spansRef = useRef<SceneFrameSpan[]>([]);
  useEffect(() => {
    spansRef.current = buildSceneFrameSpans(effectiveScenes, fps);
  }, [effectiveScenes, fps]);

  // Salto automático al inicio de la escena al seleccionarla en SceneListPanel.
  useEffect(() => {
    if (mode !== 'full' || !selectedSceneId) return;
    const span = spansRef.current.find((candidate) => candidate.sceneId === selectedSceneId);
    inlinePlayerRef.current?.seekTo(span?.from ?? 0);
    expandedPlayerRef.current?.seekTo?.(span?.from ?? 0);
  }, [selectedSceneId, mode]);

  // Mantiene el fotograma actual del reproductor en línea cuando el modal está cerrado.
  useEffect(() => {
    if (expanded || tab !== 'preview') return;
    const player = inlinePlayerRef.current;
    if (!player || typeof player.addEventListener !== 'function') return;
    const handleFrame = (event: { detail: { frame: number } }) => {
      setCurrentFrame(event.detail.frame);
    };
    player.addEventListener('frameupdate', handleFrame);
    return () => {
      if (typeof player.removeEventListener === 'function') {
        player.removeEventListener('frameupdate', handleFrame);
      }
    };
  }, [expanded, tab, previewStoryboard, mode]);

  // Mantiene el fotograma actual del reproductor expandido.
  useEffect(() => {
    if (!expanded) return;
    const player = expandedPlayerRef.current;
    if (!player || typeof player.addEventListener !== 'function') return;
    const handleFrame = (event: { detail: { frame: number } }) => {
      setCurrentFrame(event.detail.frame);
    };
    player.addEventListener('frameupdate', handleFrame);
    return () => {
      if (typeof player.removeEventListener === 'function') {
        player.removeEventListener('frameupdate', handleFrame);
      }
    };
  }, [expanded, previewStoryboard, mode]);

  // Al abrir el modal, posiciona el reproductor expandido en el fotograma visible.
  useEffect(() => {
    if (!expanded) return;
    const player = expandedPlayerRef.current;
    if (typeof player?.seekTo === 'function') {
      player.seekTo(expandedStartFrameRef.current);
    }
  }, [expanded]);

  // Al cerrar el modal, devuelve el fotograma actual al reproductor en línea.
  useEffect(() => {
    if (expanded) return;
    const target = pendingInlineSeekRef.current;
    if (target === null) return;
    pendingInlineSeekRef.current = null;
    if (typeof inlinePlayerRef.current?.seekTo === 'function') {
      inlinePlayerRef.current.seekTo(target);
    }
  }, [expanded]);

  function handleExpand() {
    const player = inlinePlayerRef.current;
    const frame =
      typeof player?.getCurrentFrame === 'function' ? player.getCurrentFrame() : currentFrame;
    expandedStartFrameRef.current = frame;
    setCurrentFrame(frame);
    if (typeof player?.pause === 'function') player.pause();
    setExpanded(true);
  }

  function handleCollapse() {
    const player = expandedPlayerRef.current;
    const frame =
      typeof player?.getCurrentFrame === 'function' ? player.getCurrentFrame() : currentFrame;
    pendingInlineSeekRef.current = frame;
    setCurrentFrame(frame);
    if (typeof player?.pause === 'function') player.pause();
    setExpanded(false);
  }

  const buildAudioUrl = (relativePath: string): string =>
    client ? client.buildMediaUrl(project.id, relativePath) : '';

  const inputProps = {
    storyboard: previewStoryboard,
    enableAudio,
    buildAudioUrl,
  };

  const hasOutput = Boolean(project.output_video_path);
  const hasPreview = previewStoryboard !== null && displayScenes.length > 0;

  const modeControls = (
    <>
      <div className="flex overflow-hidden rounded-md border border-slate-600">
        <button
          type="button"
          aria-pressed={mode === 'full'}
          onClick={() => setMode('full')}
          className={`px-3 py-1 text-xs font-medium ${
            mode === 'full' ? 'bg-sky-600 text-white' : 'bg-slate-950 text-slate-200'
          }`}
        >
          Video completo
        </button>
        <button
          type="button"
          aria-pressed={mode === 'single'}
          onClick={() => setMode('single')}
          disabled={!selectedScene}
          className={`px-3 py-1 text-xs font-medium disabled:opacity-50 ${
            mode === 'single' ? 'bg-sky-600 text-white' : 'bg-slate-950 text-slate-200'
          }`}
        >
          Solo escena actual
        </button>
      </div>

      <label className="inline-flex items-center gap-1.5 text-xs text-slate-200">
        <input
          type="checkbox"
          checked={enableAudio}
          onChange={(event) => setEnableAudio(event.target.checked)}
        />
        Audio
      </label>

      {mode === 'single' ? (
        <label className="inline-flex items-center gap-1.5 text-xs text-slate-200">
          <input
            type="checkbox"
            checked={loop}
            onChange={(event) => setLoop(event.target.checked)}
          />
          Bucle
        </label>
      ) : null}
    </>
  );

  return (
    <section
      aria-label="Vista previa"
      className="rounded-xl border border-slate-700 bg-slate-900 p-4"
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-white">Vista previa</h2>
        <div className="flex flex-wrap items-center gap-2">
          {draftScene ? <StatusBadge tone="warning">Borrador sin guardar</StatusBadge> : null}
          {tab === 'preview' && hasPreview ? (
            <button
              type="button"
              onClick={handleExpand}
              className="rounded-md border border-slate-600 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              Expandir
            </button>
          ) : null}
        </div>
      </header>

      <div className="mt-3 flex flex-wrap items-center gap-2" role="tablist" aria-label="Pestañas de vista previa">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'preview'}
          onClick={() => setTab('preview')}
          className={`rounded-md px-3 py-1 text-xs font-medium ${
            tab === 'preview'
              ? 'bg-sky-600 text-white'
              : 'border border-slate-600 text-slate-200 hover:bg-slate-800'
          }`}
        >
          Vista previa
        </button>
        {hasOutput ? (
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'mp4'}
            onClick={() => setTab('mp4')}
            className={`rounded-md px-3 py-1 text-xs font-medium ${
              tab === 'mp4'
                ? 'bg-sky-600 text-white'
                : 'border border-slate-600 text-slate-200 hover:bg-slate-800'
            }`}
          >
            MP4 Final
          </button>
        ) : null}
      </div>

      {tab === 'mp4' ? (
        <div className="mt-3">
          <OutputVideoPanel project={project} />
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          {!hasPreview ? (
            <p className="rounded-md border border-dashed border-slate-700 bg-slate-900/50 p-4 text-sm text-slate-400">
              Genera un guion para ver la composición en vivo.
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">{modeControls}</div>

              {/* Contenedor aislado: sin transition-* ni animaciones CSS heredables. */}
              <div className="overflow-hidden rounded-lg border border-slate-700 bg-black">
                <Player
                  ref={inlinePlayerRef}
                  component={PreviewComposition}
                  inputProps={inputProps}
                  durationInFrames={durationInFrames}
                  compositionWidth={1080}
                  compositionHeight={1920}
                  fps={fps}
                  controls
                  loop={mode === 'single' && loop}
                  acknowledgeRemotionLicense
                  style={{ width: '100%' }}
                />
              </div>

              <p className="text-xs text-slate-400">
                {mode === 'full'
                  ? `${durationInFrames} fotogramas · ${fps} fps`
                  : `Escena ${selectedScene ? selectedScene.order + 1 : '—'} · ${durationInFrames} fotogramas`}
              </p>
            </>
          )}
        </div>
      )}

      {expanded && tab === 'preview' && hasPreview ? (
        <Modal
          title="Vista previa expandida"
          onClose={handleCollapse}
          maxWidthClass="max-w-5xl"
        >
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">{modeControls}</div>

            {/* Contenedor aislado: sin transition-* ni animaciones CSS heredables. */}
            <div className="overflow-hidden rounded-lg border border-slate-700 bg-black">
              <Player
                ref={expandedPlayerRef}
                component={PreviewComposition}
                inputProps={inputProps}
                durationInFrames={durationInFrames}
                compositionWidth={1080}
                compositionHeight={1920}
                fps={fps}
                controls
                loop={mode === 'single' && loop}
                acknowledgeRemotionLicense
                style={{ width: '100%' }}
              />
            </div>

            <p className="text-xs text-slate-400">
              Fotograma actual: {currentFrame} / {durationInFrames} · {mode === 'single' ? 'Solo escena actual' : 'Video completo'} ·{' '}
              {enableAudio ? 'Audio activado' : 'Audio desactivado'}
            </p>
          </div>
        </Modal>
      ) : null}
    </section>
  );
}
