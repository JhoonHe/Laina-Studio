import { useState, type ChangeEvent } from 'react';
import { isApiClientError, type Project } from '../../api';
import { ConfirmDialog } from '../../components/ConfirmDialog';
import { ErrorBanner } from '../../components/ErrorBanner';
import { PROJECT_STATUS_META, StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';
import { CreateProjectModal } from './CreateProjectModal';
import { ProjectCover } from './ProjectCover';
import { ProjectSettingsModal } from './ProjectSettingsModal';

export interface ProjectsViewProps {
  onOpenStudio: (project: Project) => void;
}

export const ALLOWED_COVER_TYPES = ['image/png', 'image/jpeg', 'image/webp'] as const;
export const MAX_COVER_BYTES = 5 * 1024 * 1024;

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('es-ES', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function validateCoverFile(file: File): string | null {
  if (!ALLOWED_COVER_TYPES.includes(file.type as (typeof ALLOWED_COVER_TYPES)[number])) {
    return 'Formato no admitido. Usa una imagen PNG, JPEG o WebP.';
  }
  if (file.size === 0) {
    return 'La imagen de portada está vacía.';
  }
  if (file.size > MAX_COVER_BYTES) {
    return 'La portada no puede superar 5 MB.';
  }
  return null;
}

export function ProjectsView({ onOpenStudio }: ProjectsViewProps) {
  const { state, dispatch, client } = useStudio();
  const [createOpen, setCreateOpen] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [deletingProject, setDeletingProject] = useState<Project | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [coverBusyProjectId, setCoverBusyProjectId] = useState<string | null>(null);
  const [coverErrors, setCoverErrors] = useState<Record<string, string>>({});

  function setCoverError(projectId: string, message: string | null) {
    setCoverErrors((current) => {
      const next = { ...current };
      if (message === null) {
        delete next[projectId];
      } else {
        next[projectId] = message;
      }
      return next;
    });
  }

  function openDeleteDialog(project: Project) {
    setDeleteError(null);
    setDeletingProject(project);
  }

  async function confirmDelete() {
    if (!deletingProject || !client) return;
    setDeleteBusy(true);
    setDeleteError(null);
    setActionError(null);
    try {
      await client.deleteProject(deletingProject.id);
      dispatch({
        type: 'PROJECTS_SET',
        projects: state.projects.filter((project) => project.id !== deletingProject.id),
      });
      if (state.activeProject?.id === deletingProject.id) {
        dispatch({ type: 'ACTIVE_PROJECT_SET', project: null });
      }
      setDeletingProject(null);
    } catch (err) {
      if (isApiClientError(err) && err.status === 409) {
        setDeleteError(
          'No se puede eliminar el proyecto porque tiene un trabajo activo en la cola. Cancela o espera a que termine e inténtalo de nuevo.',
        );
      } else if (isApiClientError(err)) {
        setDeleteError(err.message);
      } else {
        setDeleteError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setDeleteBusy(false);
    }
  }

  function handleOpenStudio(project: Project) {
    setActionError(null);
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
    onOpenStudio(project);
  }

  function handleEdit(project: Project) {
    setActionError(null);
    setEditingProject(project);
  }

  async function handleCoverSelected(project: Project, event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0] ?? null;
    input.value = '';
    if (!file) return;
    if (!client) {
      setCoverError(project.id, 'El motor local aún no está disponible.');
      return;
    }
    const validationError = validateCoverFile(file);
    if (validationError) {
      setCoverError(project.id, validationError);
      return;
    }
    setCoverError(project.id, null);
    setCoverBusyProjectId(project.id);
    try {
      const updated = await client.uploadProjectCover(project.id, file);
      dispatch({ type: 'PROJECT_UPSERT', project: updated });
    } catch (err) {
      setCoverError(
        project.id,
        isApiClientError(err)
          ? err.details
            ? `${err.message} (${err.details})`
            : err.message
          : err instanceof Error
            ? err.message
            : String(err),
      );
    } finally {
      setCoverBusyProjectId(null);
    }
  }

  async function handleCoverDelete(project: Project) {
    if (!client) {
      setCoverError(project.id, 'El motor local aún no está disponible.');
      return;
    }
    setCoverError(project.id, null);
    setCoverBusyProjectId(project.id);
    try {
      const updated = await client.deleteProjectCover(project.id);
      dispatch({ type: 'PROJECT_UPSERT', project: updated });
    } catch (err) {
      setCoverError(
        project.id,
        isApiClientError(err)
          ? err.details
            ? `${err.message} (${err.details})`
            : err.message
          : err instanceof Error
            ? err.message
            : String(err),
      );
    } finally {
      setCoverBusyProjectId(null);
    }
  }

  return (
    <section aria-label="Proyectos" className="mx-auto w-full max-w-5xl px-4 py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold text-white">Proyectos</h2>
          <p className="text-sm text-slate-400">
            Crea, abre, configura o elimina tus proyectos de video vertical.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setActionError(null);
            setCreateOpen(true);
          }}
          className="rounded-md bg-sky-600 px-3 py-2 text-sm font-semibold text-white hover:bg-sky-500"
        >
          Nuevo proyecto
        </button>
      </div>

      {actionError ? (
        <div className="mt-4">
          <ErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
        </div>
      ) : null}

      {state.projects.length === 0 ? (
        <div className="mt-8 rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-8 text-center text-sm text-slate-400">
          Aún no hay proyectos. Usa <strong>Nuevo proyecto</strong> para crear el primero.
        </div>
      ) : (
        <ul className="mt-6 grid gap-4 sm:grid-cols-2">
          {state.projects.map((project) => {
            const meta = PROJECT_STATUS_META[project.status as keyof typeof PROJECT_STATUS_META];
            const isActive = state.activeProject?.id === project.id;
            const coverBusy = coverBusyProjectId === project.id;
            const coverError = coverErrors[project.id] ?? null;
            return (
              <li
                key={project.id}
                data-testid={`project-card-${project.id}`}
                className={`flex flex-col overflow-hidden rounded-xl border bg-slate-900 ${
                  isActive ? 'border-sky-500' : 'border-slate-700'
                }`}
              >
                <div className="relative h-40 border-b border-slate-800 bg-slate-950">
                  <ProjectCover project={project} client={client} />
                  {meta ? (
                    <div className="absolute right-2 top-2">
                      <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>
                    </div>
                  ) : null}
                </div>

                <div className="flex flex-1 flex-col p-4">
                  <div className="flex items-start justify-between gap-2">
                    <h3
                      className="min-w-0 flex-1 truncate text-base font-semibold text-white"
                      title={project.title}
                    >
                      {project.title}
                    </h3>
                  </div>
                  <p className="mt-1 line-clamp-2 text-sm text-slate-300">{project.topic}</p>
                  <p className="mt-2 text-xs text-slate-500">
                    Actualizado: {formatDate(project.updated_at)}
                  </p>
                  {isActive ? (
                    <p className="mt-1 text-xs font-medium text-sky-300">Proyecto activo</p>
                  ) : null}

                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <label
                      className={`cursor-pointer rounded-md border border-slate-600 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 ${
                        coverBusy ? 'pointer-events-none opacity-50' : ''
                      }`}
                    >
                      {coverBusy
                        ? 'Subiendo…'
                        : project.cover_image_path
                          ? 'Cambiar portada'
                          : 'Subir portada'}
                      <input
                        type="file"
                        accept={ALLOWED_COVER_TYPES.join(',')}
                        aria-label={`Seleccionar imagen de portada para ${project.title}`}
                        disabled={coverBusy}
                        onChange={(event) => {
                          void handleCoverSelected(project, event);
                        }}
                        className="sr-only"
                      />
                    </label>
                    {project.cover_image_path ? (
                      <button
                        type="button"
                        disabled={coverBusy}
                        onClick={() => {
                          void handleCoverDelete(project);
                        }}
                        className="rounded-md border border-rose-600/70 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-950/60 disabled:opacity-50"
                      >
                        Eliminar portada
                      </button>
                    ) : null}
                  </div>

                  {coverError ? (
                    <p role="alert" className="mt-2 text-xs text-rose-300">
                      {coverError}
                    </p>
                  ) : null}

                  <div className="mt-4 flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => handleOpenStudio(project)}
                      className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-500"
                    >
                      Abrir estudio
                    </button>
                    <button
                      type="button"
                      onClick={() => handleEdit(project)}
                      className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-800"
                    >
                      Ajustes
                    </button>
                    <button
                      type="button"
                      onClick={() => openDeleteDialog(project)}
                      className="rounded-md border border-rose-600/70 px-3 py-1.5 text-sm font-medium text-rose-200 hover:bg-rose-950/60"
                    >
                      Eliminar
                    </button>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {createOpen ? <CreateProjectModal onClose={() => setCreateOpen(false)} /> : null}

      {editingProject ? (
        <ProjectSettingsModal
          project={editingProject}
          onClose={() => setEditingProject(null)}
        />
      ) : null}

      <ConfirmDialog
        open={deletingProject !== null}
        title="Eliminar proyecto"
        message={
          deletingProject ? (
            <>
              ¿Seguro que quieres eliminar <strong>{deletingProject.title}</strong>? Se borrarán su
              guion y sus artefactos del workspace.
            </>
          ) : (
            ''
          )
        }
        confirmLabel="Eliminar"
        danger
        busy={deleteBusy}
        onCancel={() => {
          if (!deleteBusy) {
            setDeletingProject(null);
            setDeleteError(null);
          }
        }}
        onConfirm={confirmDelete}
      >
        {deleteError ? (
          <ErrorBanner
            title="No se pudo eliminar"
            message={deleteError}
            onDismiss={() => setDeleteError(null)}
          />
        ) : null}
      </ConfirmDialog>
    </section>
  );
}
