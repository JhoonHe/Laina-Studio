import { useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { Project } from '../../api/client';
import { isTauri } from '../../api/bridge';
import { ErrorBanner } from '../../components/ErrorBanner';
import { Modal } from '../../components/Modal';
import { useStudio } from '../../state/StudioContext';

export interface OutputVideoPanelProps {
  project: Project;
}

/**
 * Pestaña «MP4 Final»: reproduce el archivo servido por
 * `GET /projects/{id}/media` con soporte `Range` (el `<video>` usa la URL con
 * `?path=` y `?token=`) y expone «Abrir en Explorador» vía IPC `reveal_project_output`.
 */
export function OutputVideoPanel({ project }: OutputVideoPanelProps) {
  const { client } = useStudio();
  const [revealError, setRevealError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [videoError, setVideoError] = useState(false);
  const inlineVideoRef = useRef<HTMLVideoElement>(null);
  const expandedVideoRef = useRef<HTMLVideoElement>(null);
  const lastTimeRef = useRef(0);

  const outputPath = project.output_video_path;
  const mediaUrl = outputPath
    ? `${client?.buildMediaUrl(project.id, outputPath) ?? ''}&v=${encodeURIComponent(project.updated_at)}`
    : '';

  function handleVideoError() {
    setVideoError(true);
  }

  async function handleReveal() {
    if (!outputPath) return;
    setRevealError(null);
    try {
      await invoke<void>('reveal_project_output', {
        projectId: project.id,
        relativePath: outputPath,
      });
    } catch (error) {
      setRevealError(error instanceof Error ? error.message : String(error));
    }
  }

  function restoreTime(video: HTMLVideoElement | null) {
    if (!video) return;
    if (lastTimeRef.current > 0 && Number.isFinite(lastTimeRef.current)) {
      try {
        video.currentTime = lastTimeRef.current;
      } catch {
        // Ignora errores de seek en navegadores que aún no tienen metadatos.
      }
    }
  }

  function handleExpand() {
    const video = inlineVideoRef.current;
    if (video) lastTimeRef.current = video.currentTime;
    setExpanded(true);
  }

  function handleCollapse() {
    const video = expandedVideoRef.current;
    if (video) lastTimeRef.current = video.currentTime;
    setExpanded(false);
  }

  if (!outputPath) {
    return (
      <p className="rounded-md border border-slate-700 bg-slate-950/50 px-3 py-2 text-xs text-slate-400">
        Aún no hay un MP4 final. Ejecuta el paso de render para generar el video.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {revealError ? (
        <ErrorBanner
          title="No se pudo abrir el Explorador"
          message={revealError}
          onDismiss={() => setRevealError(null)}
        />
      ) : null}

      {videoError ? (
        <ErrorBanner
          title="No se pudo reproducir el MP4"
          message="El archivo de video no se pudo cargar. Puede estar dañado, vacío (0 bytes) o haberse movido."
          details="Vuelve a ejecutar la fase de render (Render) para regenerar el MP4 final."
          onDismiss={() => setVideoError(false)}
        />
      ) : null}

      {client ? (
        expanded ? (
          <Modal title="MP4 Final ampliado" onClose={handleCollapse} maxWidthClass="max-w-5xl">
            {/* Contenedor aislado: sin transiciones ni animaciones heredables. */}
            <div className="overflow-hidden rounded-lg border border-slate-700 bg-black">
              <video
                ref={expandedVideoRef}
                controls
                src={mediaUrl}
                onLoadedMetadata={(event) => restoreTime(event.currentTarget)}
                onTimeUpdate={(event) => {
                  lastTimeRef.current = event.currentTarget.currentTime;
                }}
                onError={handleVideoError}
                className="w-full bg-black"
                data-testid="output-video"
              >
                Tu navegador no soporta la reproducción de video.
              </video>
            </div>
          </Modal>
        ) : (
          <>
            <video
              ref={inlineVideoRef}
              controls
              src={mediaUrl}
              onLoadedMetadata={(event) => restoreTime(event.currentTarget)}
              onTimeUpdate={(event) => {
                lastTimeRef.current = event.currentTarget.currentTime;
              }}
              onError={handleVideoError}
              className="w-full rounded-lg border border-slate-700 bg-black"
              data-testid="output-video"
            >
              Tu navegador no soporta la reproducción de video.
            </video>

            <button
              type="button"
              onClick={handleExpand}
              className="w-full rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800"
            >
              Expandir
            </button>
          </>
        )
      ) : (
        <p className="text-xs text-slate-400">
          Conectando con el motor local para reproducir el MP4…
        </p>
      )}

      {isTauri() ? (
        <button
          type="button"
          onClick={() => void handleReveal()}
          className="w-full rounded-md border border-slate-500 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800"
        >
          Abrir en Explorador
        </button>
      ) : null}
    </div>
  );
}
