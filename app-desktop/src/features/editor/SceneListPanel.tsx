import { useEffect, useMemo, useState, type FormEvent } from 'react';
import type { CatalogResponse, GenerateScriptRequest, Project } from '../../api/client';
import { ErrorBanner } from '../../components/ErrorBanner';
import { StatusBadge } from '../../components/StatusBadge';
import type { JobProgressInfo } from '../../state/studioReducer';
import type { Job, JobType } from '../../types/job.generated';
import type { Scene, Storyboard, StylePackId } from '../../types/storyboard.generated';
import { parseCatalog } from './catalog';
import { describeApiError, type EditorErrorInfo } from './errors';
import { ManualScriptImport } from './ManualScriptImport';

export interface SceneListPanelProps {
  project: Project;
  scenes: Scene[];
  selectedSceneId: string | null;
  draftSceneId: string | null;
  catalog: CatalogResponse | null;
  activeJob: boolean;
  /** Trabajos del proyecto para reflejar progreso y estado en vivo en cada fase. */
  jobs?: Job[];
  jobProgressById?: Record<string, JobProgressInfo>;
  onSelectScene: (sceneId: string) => void;
  onGenerateScript: (request: GenerateScriptRequest) => Promise<void>;
  onImportScript: (storyboard: Storyboard) => Promise<void>;
  onRunJob: (type: JobType) => Promise<void>;
}

interface PhaseAction {
  type: JobType;
  label: string;
}

const PHASE_ACTIONS: PhaseAction[] = [
  { type: 'script', label: 'Guion (script)' },
  { type: 'tts', label: 'Voz (tts)' },
  { type: 'transcribe', label: 'Transcribir (transcribe)' },
  { type: 'render', label: 'Render (render)' },
  { type: 'full_pipeline', label: 'Flujo completo (full_pipeline)' },
];

const INPUT_CLASS =
  'mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 disabled:opacity-60';
const LABEL_CLASS = 'block text-xs font-medium text-slate-300';

type PhaseStatusState = 'idle' | 'running' | 'pending' | 'error';

interface PhaseStatus {
  state: PhaseStatusState;
  percent: number;
  title: string;
  detail: string | null;
}

function progressPercent(job: Job, info?: JobProgressInfo): number {
  const value = info?.progress ?? job.progress;
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return Math.round(Math.min(1, Math.max(0, value)) * 100);
}

export function SceneListPanel({
  project,
  scenes,
  selectedSceneId,
  draftSceneId,
  catalog,
  activeJob,
  jobs = [],
  jobProgressById = {},
  onSelectScene,
  onGenerateScript,
  onImportScript,
  onRunJob,
}: SceneListPanelProps) {
  const visualCatalog = useMemo(() => parseCatalog(catalog), [catalog]);
  const styleOptions = visualCatalog.stylePacks;
  const orderedScenes = useMemo(
    () => [...scenes].sort((a, b) => a.order - b.order),
    [scenes],
  );
  const hasStoryboard = project.storyboard !== null || orderedScenes.length > 0;

  const [instructions, setInstructions] = useState('');
  const [stylePack, setStylePack] = useState('');
  const [targetDurationSec, setTargetDurationSec] = useState(45);
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState<EditorErrorInfo | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (styleOptions.length === 0) return;
    if (!stylePack || !styleOptions.some((option) => option.id === stylePack)) {
      setStylePack(styleOptions[0].id);
    }
  }, [styleOptions, stylePack]);

  async function handleGenerateScript(event: FormEvent) {
    event.preventDefault();
    if (!Number.isFinite(targetDurationSec) || targetDurationSec < 30 || targetDurationSec > 60) {
      setActionError({
        title: 'Revisa la duración objetivo',
        message: 'La duración objetivo debe estar entre 30 y 60 segundos.',
        details: null,
      });
      return;
    }
    const resolvedStylePack = stylePack || styleOptions[0]?.id;
    if (!resolvedStylePack) {
      setActionError({
        title: 'Catálogo visual no disponible',
        message: 'No hay Style Packs en GET /catalog para generar el guion.',
        details: null,
      });
      return;
    }
    const trimmedInstructions = instructions.trim();
    if (trimmedInstructions.length > 500) {
      setActionError({
        title: 'Instrucciones demasiado largas',
        message: 'Las instrucciones opcionales no pueden superar 500 caracteres.',
        details: null,
      });
      return;
    }

    setSubmitting(true);
    setActionError(null);
    setNotice(null);
    try {
      const request: GenerateScriptRequest = {
        instructions: trimmedInstructions === '' ? null : trimmedInstructions,
        stylePack: resolvedStylePack as StylePackId,
        targetDurationSec,
      };
      await onGenerateScript(request);
      setNotice('Generación de guion encolada.');
    } catch (error) {
      setActionError(describeApiError(error, 'No se pudo generar el guion'));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRunPhase(type: JobType, label: string) {
    if (activeJob) return;
    setSubmitting(true);
    setActionError(null);
    setNotice(null);
    try {
      await onRunJob(type);
      setNotice(`${label}: trabajo encolado.`);
    } catch (error) {
      setActionError(describeApiError(error, `No se pudo encolar ${label}`));
    } finally {
      setSubmitting(false);
    }
  }

  const projectJobs = useMemo(
    () =>
      jobs
        .filter((job) => job.project_id === project.id)
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [jobs, project.id],
  );

  // La transcripción ya se ejecutó (y terminó) para este proyecto cuando hay un
  // trabajo `transcribe`/`full_pipeline`/`scene_regenerate` completado.
  const transcribeCompleted = useMemo(
    () =>
      projectJobs.some(
        (job) =>
          job.status === 'done' &&
          (job.type === 'transcribe' ||
            job.type === 'full_pipeline' ||
            job.type === 'scene_regenerate'),
      ),
    [projectJobs],
  );

  function resolvePhaseStatus(action: PhaseAction): PhaseStatus {
    const matchesActivePhase = (job: Job): boolean => {
      if (job.type === action.type) return true;
      if (job.type === 'full_pipeline' && action.type !== 'full_pipeline') {
        const phase = jobProgressById[job.id]?.phase ?? job.phase;
        return phase === action.type;
      }
      return false;
    };

    const active = projectJobs.find(
      (job) =>
        (job.status === 'pending' || job.status === 'running') && matchesActivePhase(job),
    );
    if (active) {
      const info = jobProgressById[active.id];
      const percent = progressPercent(active, info);
      if (active.status === 'pending') {
        return {
          state: 'pending',
          percent,
          title: `${action.label}: en cola (${percent}%)`,
          detail: `${percent}% · En cola`,
        };
      }
      const phase = info?.phase ?? active.phase;
      return {
        state: 'running',
        percent,
        title: `${action.label}: ${phase} (${percent}%)`,
        detail: `${percent}%`,
      };
    }

    const failed = projectJobs.find((job) => {
      if (job.status !== 'failed') return false;
      if (job.type === action.type) return true;
      return (
        job.type === 'full_pipeline' &&
        action.type !== 'full_pipeline' &&
        (job.error?.phase === action.type || job.phase === action.type)
      );
    });
    if (failed) {
      const error = failed.error;
      return {
        state: 'error',
        percent: progressPercent(failed, jobProgressById[failed.id]),
        title: error
          ? `${action.label}: ${error.code} · ${error.message}`
          : `${action.label}: error reciente`,
        detail: 'Error',
      };
    }

    return { state: 'idle', percent: 0, title: action.label, detail: null };
  }

  return (
    <section
      aria-label="Escenas del proyecto"
      className="rounded-xl border border-slate-700 bg-slate-900 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-white">Escenas</h2>
        {activeJob ? (
          <StatusBadge tone="warning" title="Hay un trabajo pendiente o en ejecución">
            Trabajo activo
          </StatusBadge>
        ) : null}
      </div>

      {actionError ? (
        <div className="mt-3">
          <ErrorBanner
            title={actionError.title}
            message={actionError.message}
            details={actionError.details}
            onDismiss={() => setActionError(null)}
          />
        </div>
      ) : null}
      {notice ? (
        <p
          role="status"
          className="mt-3 rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200"
        >
          {notice}
        </p>
      ) : null}

      {!hasStoryboard ? (
        <div className="mt-4 space-y-4">
          <p className="text-xs text-slate-400">
            Este proyecto aún no tiene storyboard. Genera el guion o ejecuta el flujo completo.
          </p>
          <form onSubmit={handleGenerateScript} className="space-y-3">
            <div>
              <label htmlFor="script-instructions" className={LABEL_CLASS}>
                Instrucciones opcionales
              </label>
              <textarea
                id="script-instructions"
                value={instructions}
                maxLength={500}
                rows={3}
                disabled={submitting || activeJob}
                placeholder="Tono, enfoque o detalles que deba incluir el guion (máx. 500 caracteres)"
                onChange={(event) => setInstructions(event.target.value)}
                className={INPUT_CLASS}
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="script-style-pack" className={LABEL_CLASS}>
                  Estilo visual
                </label>
                <select
                  id="script-style-pack"
                  value={stylePack}
                  disabled={submitting || activeJob || styleOptions.length === 0}
                  onChange={(event) => setStylePack(event.target.value)}
                  className={INPUT_CLASS}
                >
                  {styleOptions.length === 0 ? (
                    <option value="">Cargando catálogo…</option>
                  ) : (
                    styleOptions.map((option) => (
                      <option key={option.id} value={option.id}>
                        {option.label} ({option.id})
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div>
                <label htmlFor="script-target-duration" className={LABEL_CLASS}>
                  Duración objetivo (segundos)
                </label>
                <input
                  id="script-target-duration"
                  type="number"
                  min={30}
                  max={60}
                  step={1}
                  value={targetDurationSec}
                  disabled={submitting || activeJob}
                  onChange={(event) => setTargetDurationSec(Number(event.target.value))}
                  className={INPUT_CLASS}
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting || activeJob || styleOptions.length === 0}
              className="w-full rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {submitting ? 'Encolando…' : 'Generar guion'}
            </button>
          </form>

          <button
            type="button"
            onClick={() => void handleRunPhase('full_pipeline', 'Flujo completo')}
            disabled={submitting || activeJob}
            className="w-full rounded-md border border-slate-500 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800 disabled:opacity-50"
          >
            Ejecutar flujo completo
          </button>

          <ManualScriptImport
            disabled={submitting || activeJob}
            onImport={onImportScript}
          />
        </div>
      ) : (
        <div className="mt-4 space-y-4">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
              Acciones por fase
            </h3>
            <div className="mt-2 flex flex-wrap gap-2">
              {PHASE_ACTIONS.map((action) => {
                const status = resolvePhaseStatus(action);
                const active = status.state === 'running' || status.state === 'pending';
                return (
                  <button
                    key={action.type}
                    type="button"
                    data-phase={action.type}
                    data-state={status.state}
                    data-progress={status.percent}
                    aria-label={action.label}
                    aria-busy={status.state === 'running' ? true : undefined}
                    title={status.title}
                    disabled={submitting || activeJob}
                    onClick={() => void handleRunPhase(action.type, action.label)}
                    className={`relative overflow-hidden rounded-md border px-2.5 py-1 text-xs font-medium disabled:opacity-50 ${
                      status.state === 'running'
                        ? 'border-sky-400 bg-sky-950/60 text-sky-100'
                        : status.state === 'pending'
                          ? 'border-amber-400 bg-amber-950/40 text-amber-100'
                          : status.state === 'error'
                            ? 'border-rose-500 bg-rose-950/40 text-rose-100'
                            : 'border-slate-600 text-slate-200 hover:bg-slate-800'
                    }`}
                  >
                    {active ? (
                      <span
                        aria-hidden="true"
                        className={`pointer-events-none absolute inset-y-0 left-0 ${
                          status.state === 'running' ? 'bg-sky-500/30' : 'bg-amber-500/20'
                        }`}
                        style={{ width: `${status.percent}%` }}
                      />
                    ) : null}
                    <span className="relative z-10 flex items-center gap-1.5">
                      <span>{action.label}</span>
                      {status.detail ? (
                        <span className="rounded bg-slate-950/70 px-1 py-0.5 text-[10px] font-semibold">
                          {status.detail}
                        </span>
                      ) : null}
                    </span>
                  </button>
                );
              })}
            </div>
            {activeJob ? (
              <p className="mt-2 text-xs text-amber-300">
                Las acciones están bloqueadas mientras exista un trabajo pendiente o en ejecución.
              </p>
            ) : null}
          </div>

          <ul aria-label="Lista de escenas" className="space-y-2">
            {orderedScenes.map((scene) => {
              const selected = scene.id === selectedSceneId;
              const unsaved = scene.id === draftSceneId;
              const hasAudio = scene.audio !== null && scene.audio !== undefined;
              const hasCaptions = (scene.captions?.length ?? 0) > 0;
              const captionsEmptyAfterTranscribe =
                hasAudio && !hasCaptions && transcribeCompleted;
              return (
                <li
                  key={scene.id}
                  className={`rounded-lg border p-3 ${
                    selected
                      ? 'border-sky-500 bg-sky-950/40'
                      : 'border-slate-700 bg-slate-950/40'
                  }`}
                >
                  <button
                    type="button"
                    aria-pressed={selected}
                    onClick={() => onSelectScene(scene.id)}
                    className="w-full text-left"
                  >
                    <span className="block text-sm font-semibold text-slate-100">
                      Escena {scene.order + 1}
                    </span>
                    <span className="block truncate text-xs text-slate-400">
                      {scene.onScreenText || scene.narration}
                    </span>
                  </button>

                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <StatusBadge
                      tone={hasAudio ? 'success' : 'neutral'}
                      title={hasAudio ? 'Audio de voz generado' : 'Sin audio de voz'}
                    >
                      {hasAudio ? 'Voz lista' : 'Voz pendiente'}
                    </StatusBadge>
                    <StatusBadge
                      tone={hasCaptions ? 'success' : captionsEmptyAfterTranscribe ? 'danger' : hasAudio ? 'warning' : 'neutral'}
                      title={
                        hasCaptions
                          ? 'Subtítulos generados'
                          : captionsEmptyAfterTranscribe
                            ? 'La transcripción no produjo subtítulos para esta escena'
                            : hasAudio
                              ? 'Audio listo; ejecuta la fase de transcripción'
                              : 'Genera la voz antes de transcribir'
                      }
                    >
                      {hasCaptions
                        ? 'Subtítulos listos'
                        : captionsEmptyAfterTranscribe
                          ? 'Sin texto transcrito'
                          : 'Subtítulos pendientes'}
                    </StatusBadge>
                    {unsaved ? <StatusBadge tone="warning">Cambios sin guardar</StatusBadge> : null}
                  </div>

                  <p className="mt-2 text-xs text-slate-400">
                    Duración planificada: {scene.durationSec} s · Duración real:{' '}
                    {typeof scene.actualDurationSec === 'number'
                      ? `${scene.actualDurationSec} s`
                      : '—'}
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
