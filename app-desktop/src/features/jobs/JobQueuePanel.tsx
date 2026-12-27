import { useMemo, useState } from 'react';
import type { Job } from '../../types/job.generated';
import { StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';
import { EventLogDrawer } from './EventLogDrawer';
import type { JobProgressInfo } from '../../state/studioReducer';

const ACTIVE_STATUSES = new Set(['pending', 'running']);

const JOB_STATUS_META: Record<
  Job['status'],
  { label: string; tone: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }
> = {
  pending: { label: 'Pendiente', tone: 'warning' },
  running: { label: 'En ejecución', tone: 'info' },
  done: { label: 'Completado', tone: 'success' },
  failed: { label: 'Fallido', tone: 'danger' },
  cancelled: { label: 'Cancelado', tone: 'neutral' },
};

function progressPercent(job: Job, info?: JobProgressInfo): number {
  const value = info?.progress ?? job.progress;
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  return Math.round(Math.min(1, Math.max(0, value)) * 100);
}

function sortByCreatedAtDesc(jobs: Job[]): Job[] {
  return [...jobs].sort((a, b) => b.created_at.localeCompare(a.created_at));
}

function describeFallbackProfile(job: Job): string {
  const profile = job.oom_fallback_profile;
  if (!profile) return 'Reintento con perfil más ligero tras un fallo de memoria.';
  const parts = [profile.reason];
  if (profile.whisper_model) parts.push(`modelo ${profile.whisper_model}`);
  if (profile.render_hardware_acceleration === 'disable') parts.push('render por software');
  if (profile.whisper_device === 'cpu') parts.push('transcripción en CPU');
  return parts.join(' · ');
}

export function JobQueuePanel() {
  const { state, client, dispatch } = useStudio();
  const [logOpen, setLogOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyJobId, setBusyJobId] = useState<string | null>(null);

  const projectId = state.activeProject?.id ?? null;

  const projectJobs = useMemo(
    () => state.jobs.filter((job) => job.project_id === projectId),
    [state.jobs, projectId],
  );
  const activeJobs = useMemo(
    () =>
      sortByCreatedAtDesc(projectJobs.filter((job) => ACTIVE_STATUSES.has(job.status))),
    [projectJobs],
  );
  const historyJobs = useMemo(
    () => sortByCreatedAtDesc(projectJobs.filter((job) => !ACTIVE_STATUSES.has(job.status))),
    [projectJobs],
  );

  async function handleAction(jobId: string, action: 'cancel' | 'retry') {
    if (!client) {
      setActionError('El motor local aún no está disponible.');
      return;
    }
    setActionError(null);
    setBusyJobId(jobId);
    try {
      const job = action === 'cancel' ? await client.cancelJob(jobId) : await client.retryJob(jobId);
      dispatch({ type: 'JOB_UPSERT', job });
    } catch (error) {
      setActionError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusyJobId(null);
    }
  }

  return (
    <section aria-label="Cola de trabajos" className="rounded-xl border border-slate-700 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-white">Cola de trabajos</h2>
        <div className="flex items-center gap-2">
          <span className="text-xs text-slate-400">{state.events.length} eventos</span>
          <button
            type="button"
            onClick={() => setLogOpen(true)}
            className="rounded-md border border-slate-600 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            Ver log de eventos
          </button>
        </div>
      </div>

      {actionError ? (
        <p role="alert" className="mt-3 rounded-md border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs text-rose-100">
          {actionError}
        </p>
      ) : null}

      {activeJobs.length === 0 ? (
        <p className="mt-3 text-sm text-slate-400">No hay trabajos activos en este proyecto.</p>
      ) : (
        <ul className="mt-3 space-y-3">
          {activeJobs.map((job) => {
            const info = state.jobProgressById[job.id];
            const percent = progressPercent(job, info);
            const phase = info?.phase ?? job.phase;
            const frame = info?.frame ?? null;
            const totalFrames = info?.totalFrames ?? null;
            const sceneId = info?.sceneId ?? null;
            return (
              <li key={job.id} className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge tone={JOB_STATUS_META[job.status].tone}>
                      {JOB_STATUS_META[job.status].label}
                    </StatusBadge>
                    <span className="text-xs text-slate-300">Fase: {phase}</span>
                    <code className="text-xs text-slate-500">{job.id}</code>
                  </div>
                  <span className="text-sm font-semibold text-slate-100">{percent}%</span>
                </div>

                <div
                  role="progressbar"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={percent}
                  aria-label={`Progreso del trabajo ${job.id}`}
                  className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800"
                >
                  <div
                    className="h-full rounded-full bg-sky-500"
                    style={{ width: `${percent}%` }}
                  />
                </div>

                <dl className="mt-2 grid gap-1 text-xs text-slate-400 sm:grid-cols-3">
                  <div>
                    <dt className="inline text-slate-500">Fotograma: </dt>
                    <dd className="inline">
                      {frame !== null && totalFrames !== null
                        ? `${frame} / ${totalFrames}`
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="inline text-slate-500">Escena: </dt>
                    <dd className="inline">{sceneId ?? '—'}</dd>
                  </div>
                  <div>
                    <dt className="inline text-slate-500">Intento: </dt>
                    <dd className="inline">
                      {job.attempt}/{job.max_oom_retries + 1}
                    </dd>
                  </div>
                </dl>

                {job.oom_retried ? (
                  <div
                    role="note"
                    className="mt-2 rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
                  >
                    <p className="font-semibold">Reintento por memoria (OOM)</p>
                    <p className="mt-0.5">{describeFallbackProfile(job)}</p>
                  </div>
                ) : null}

                {job.error ? (
                  <p role="note" className="mt-2 rounded-md border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
                    <span className="font-semibold">{job.error.code}: </span>
                    {job.error.message}
                  </p>
                ) : null}

                <div className="mt-2 flex flex-wrap gap-2">
                  {job.status === 'pending' || job.status === 'running' ? (
                    <button
                      type="button"
                      onClick={() => void handleAction(job.id, 'cancel')}
                      disabled={busyJobId === job.id}
                      className="rounded-md border border-rose-500/70 px-2.5 py-1 text-xs font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
                    >
                      Cancelar
                    </button>
                  ) : null}
                  {job.status === 'failed' || job.status === 'cancelled' ? (
                    <button
                      type="button"
                      onClick={() => void handleAction(job.id, 'retry')}
                      disabled={busyJobId === job.id}
                      className="rounded-md border border-slate-500 px-2.5 py-1 text-xs font-medium text-slate-100 hover:bg-slate-800 disabled:opacity-50"
                    >
                      Reintentar
                    </button>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {historyJobs.length > 0 ? (
        <div className="mt-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Historial de trabajos
          </h3>
          <ul className="mt-2 space-y-1">
            {historyJobs.map((job) => (
              <li
                key={job.id}
                className="rounded-md border border-slate-800 bg-slate-950/40 px-3 py-2 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2">
                    <StatusBadge tone={JOB_STATUS_META[job.status].tone}>
                      {JOB_STATUS_META[job.status].label}
                    </StatusBadge>
                    <code className="text-slate-500">{job.id}</code>
                    <span className="text-slate-400">{job.type}</span>
                  </span>
                  {job.status === 'failed' || job.status === 'cancelled' ? (
                    <button
                      type="button"
                      onClick={() => void handleAction(job.id, 'retry')}
                      disabled={busyJobId === job.id}
                      className="rounded-md border border-slate-500 px-2.5 py-1 text-xs font-medium text-slate-100 hover:bg-slate-800 disabled:opacity-50"
                    >
                      Reintentar
                    </button>
                  ) : null}
                </div>
                {job.error ? (
                  <p
                    role="note"
                    className="mt-1 text-slate-400"
                  >
                    <span className="font-semibold text-rose-300">{job.error.code}: </span>
                    {job.error.message}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <EventLogDrawer open={logOpen} onClose={() => setLogOpen(false)} />
    </section>
  );
}
