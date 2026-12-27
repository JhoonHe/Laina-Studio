import { useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { Project } from '../../api/client';
import { isTauri } from '../../api/bridge';
import { ErrorBanner } from '../../components/ErrorBanner';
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

  const outputPath = project.output_video_path;
  const mediaUrl = outputPath
    ? `${client?.buildMediaUrl(project.id, outputPath) ?? ''}&v=${encodeURIComponent(project.updated_at)}`
    : '';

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

      {client ? (
        <video
          controls
          src={mediaUrl}
          className="w-full rounded-lg border border-slate-700 bg-black"
          data-testid="output-video"
        >
          Tu navegador no soporta la reproducción de video.
        </video>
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
