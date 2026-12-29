import type { HealthResponse, Project } from '../api/client';
import type { WsStatus } from '../api/wsClient';
import { PROJECT_STATUS_META, StatusBadge } from './StatusBadge';

export type MainView = 'projects' | 'studio';

export interface TopBarProps {
  view: MainView;
  onNavigate: (view: MainView) => void;
  activeProject: Project | null;
  restConnected: boolean;
  wsStatus: WsStatus;
  health: HealthResponse | null;
  onOpenDiagnostics: () => void;
  onOpenConfig: () => void;
}

const WS_LABELS: Record<WsStatus, { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }> = {
  idle: { label: 'WS inactivo', tone: 'neutral' },
  connecting: { label: 'WS conectando', tone: 'warning' },
  connected: { label: 'WS conectado', tone: 'success' },
  reconnecting: { label: 'WS reconectando', tone: 'warning' },
  shutting_down: { label: 'WS apagándose', tone: 'warning' },
  closed: { label: 'WS desconectado', tone: 'danger' },
};

function formatVram(mb: number): string {
  return `${(mb / 1024).toFixed(1)} GB`;
}

export function TopBar({
  view,
  onNavigate,
  activeProject,
  restConnected,
  wsStatus,
  health,
  onOpenDiagnostics,
  onOpenConfig,
}: TopBarProps) {
  const ws = WS_LABELS[wsStatus];
  const gpu = health?.gpu ?? null;

  let gpuLabel = 'GPU sin datos';
  let gpuTitle = 'Estado de GPU no disponible';
  let gpuTone: 'success' | 'warning' | 'neutral' = 'neutral';

  if (gpu) {
    if (gpu.busy) {
      gpuLabel = 'GPU ocupada';
      gpuTone = 'warning';
    } else {
      gpuLabel = 'GPU libre';
      gpuTone = 'success';
    }
    if (gpu.vram_free_mb !== null && gpu.vram_total_mb !== null) {
      gpuLabel += ` · VRAM ${formatVram(gpu.vram_free_mb)} / ${formatVram(gpu.vram_total_mb)}`;
    }
    gpuTitle = [
      gpu.name ? `GPU: ${gpu.name}` : 'GPU sin nombre',
      gpu.cuda_available ? 'CUDA disponible' : 'CUDA no disponible',
      gpu.busy ? 'ocupada por un trabajo' : 'libre',
    ].join(' · ');
  }

  const projectMeta = activeProject
    ? PROJECT_STATUS_META[activeProject.status as keyof typeof PROJECT_STATUS_META]
    : null;

  return (
    <header className="flex flex-wrap items-center gap-3 border-b border-slate-800 bg-slate-900 px-4 py-3">
      <h1 className="text-xl font-semibold text-white">Laina Studio</h1>

      <nav aria-label="Navegación principal" className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => onNavigate('projects')}
          aria-pressed={view === 'projects'}
          className={`rounded-md px-3 py-1.5 text-sm font-medium ${
            view === 'projects'
              ? 'bg-sky-600 text-white'
              : 'text-slate-300 hover:bg-slate-800'
          }`}
        >
          Proyectos
        </button>
        <button
          type="button"
          onClick={() => onNavigate('studio')}
          aria-pressed={view === 'studio'}
          className={`rounded-md px-3 py-1.5 text-sm font-medium ${
            view === 'studio'
              ? 'bg-sky-600 text-white'
              : 'text-slate-300 hover:bg-slate-800'
          }`}
        >
          Estudio
        </button>
      </nav>

      <div className="flex min-w-0 flex-1 items-center gap-2 text-sm text-slate-300">
        {activeProject ? (
          <>
            <span className="truncate font-medium text-slate-100" title={activeProject.title}>
              {activeProject.title}
            </span>
            {projectMeta ? (
              <StatusBadge tone={projectMeta.tone}>{projectMeta.label}</StatusBadge>
            ) : null}
          </>
        ) : (
          <span className="text-slate-400">Sin proyecto activo</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge tone={restConnected ? 'success' : 'danger'}>
          {restConnected ? 'REST conectada' : 'REST desconectada'}
        </StatusBadge>
        <StatusBadge tone={ws.tone}>{ws.label}</StatusBadge>
        <StatusBadge tone={gpuTone} title={gpuTitle}>
          {gpuLabel}
        </StatusBadge>
        <button
          type="button"
          onClick={onOpenDiagnostics}
          className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800"
        >
          Diagnóstico
        </button>
        <button
          type="button"
          onClick={onOpenConfig}
          className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800"
        >
          Configuración
        </button>
      </div>
    </header>
  );
}
