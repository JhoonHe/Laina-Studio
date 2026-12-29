import { useEffect, useMemo, useState, type ReactNode } from 'react';
import type { GenerateScriptRequest, Project } from '../../api/client';
import { ErrorBanner } from '../../components/ErrorBanner';
import { useStudio } from '../../state/StudioContext';
import type { JobType } from '../../types/job.generated';
import type { Scene, Storyboard } from '../../types/storyboard.generated';
import { JobQueuePanel } from '../jobs/JobQueuePanel';
import { PreviewPanel } from '../preview/PreviewPanel';
import { isSceneDirty } from './catalog';
import { SceneEditorPanel } from './SceneEditorPanel';
import { SceneListPanel } from './SceneListPanel';

export interface ProjectStudioViewProps {
  /** Slot opcional para PreviewPanel (T-023). */
  preview?: ReactNode;
  /** Slot opcional para JobQueuePanel (T-023). */
  jobQueue?: ReactNode;
}

function sortScenes(scenes: Scene[]): Scene[] {
  return [...scenes].sort((a, b) => a.order - b.order);
}

export function ProjectStudioView({ preview, jobQueue }: ProjectStudioViewProps = {}) {
  const { state, dispatch, client, selectScene } = useStudio();
  const project = state.activeProject;

  const [scenes, setScenes] = useState<Scene[]>(() => {
    const storyboard = state.activeProject?.storyboard;
    return storyboard ? sortScenes(storyboard.scenes as unknown as Scene[]) : [];
  });
  const [draftScene, setDraftScene] = useState<Scene | null>(null);
  const [scenesError, setScenesError] = useState<string | null>(null);

  // Al cambiar de proyecto se descarta el borrador local y se parte de su storyboard.
  useEffect(() => {
    setDraftScene(null);
    const storyboard = project?.storyboard;
    setScenes(storyboard ? sortScenes(storyboard.scenes as unknown as Scene[]) : []);
  }, [project?.id]);

  // Sincroniza cambios refrescados por el contexto (eventos WS de trabajos).
  useEffect(() => {
    const storyboard = project?.storyboard;
    if (!storyboard) return;
    const ordered = sortScenes(storyboard.scenes as unknown as Scene[]);
    setScenes((previous) => {
      if (
        previous.length === ordered.length &&
        previous.every((scene, index) => scene === ordered[index])
      ) {
        return previous;
      }
      return ordered;
    });
  }, [project?.storyboard]);

  // Carga canónica de escenas ordenadas mediante GET /projects/{id}/scenes.
  useEffect(() => {
    const projectId = project?.id;
    if (!projectId || !client) return;
    let cancelled = false;
    client
      .listProjectScenes(projectId)
      .then((response) => {
        if (cancelled) return;
        setScenes(sortScenes(response.items));
        setScenesError(null);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setScenesError(error instanceof Error ? error.message : String(error));
      });
    return () => {
      cancelled = true;
    };
  }, [client, project?.id, project?.updated_at]);

  const selectedSceneId = state.selectedSceneId;
  const selectedScene = useMemo(
    () => scenes.find((scene) => scene.id === selectedSceneId) ?? null,
    [scenes, selectedSceneId],
  );

  useEffect(() => {
    if (scenes.length === 0) {
      if (selectedSceneId !== null) selectScene(null);
      return;
    }
    if (!selectedSceneId || !scenes.some((scene) => scene.id === selectedSceneId)) {
      selectScene(scenes[0].id);
    }
  }, [scenes, selectedSceneId, selectScene]);

  const activeJob = useMemo(() => {
    if (!project) return false;
    return state.jobs.some(
      (job) =>
        job.project_id === project.id &&
        (job.status === 'pending' || job.status === 'running'),
    );
  }, [project, state.jobs]);

  const selectedDraft =
    draftScene && selectedScene && draftScene.id === selectedScene.id ? draftScene : null;

  function handleSelectScene(sceneId: string) {
    if (sceneId !== selectedSceneId) {
      setDraftScene(null);
    }
    selectScene(sceneId);
  }

  function handleDraftChange(next: Scene | null) {
    if (!selectedScene || next === null) {
      setDraftScene(null);
      return;
    }
    setDraftScene(isSceneDirty(selectedScene, next) ? next : null);
  }

  function handleSceneSaved(updated: Scene) {
    const nextScenes = scenes.map((scene) => (scene.id === updated.id ? updated : scene));
    setScenes(nextScenes);
    setDraftScene(null);

    if (!project || !project.storyboard) return;
    const nextStoryboard = {
      ...project.storyboard,
      scenes: nextScenes,
    } as unknown as NonNullable<Project['storyboard']>;
    const nextProject: Project = { ...project, storyboard: nextStoryboard };
    dispatch({ type: 'ACTIVE_PROJECT_SET', project: nextProject });
    dispatch({
      type: 'PROJECTS_SET',
      projects: state.projects.map((item) =>
        item.id === project.id ? nextProject : item,
      ),
    });
  }

  async function handleGenerateScript(request: GenerateScriptRequest) {
    if (!client || !project) {
      throw new Error('El motor local aún no está disponible.');
    }
    const job = await client.generateProjectScript(project.id, request);
    dispatch({ type: 'JOB_UPSERT', job });
  }

  async function handleImportScript(storyboard: Storyboard) {
    if (!client || !project) {
      throw new Error('El motor local aún no está disponible.');
    }
    const imported = await client.importProjectScript(project.id, storyboard);
    dispatch({ type: 'ACTIVE_PROJECT_SET', project: imported });
    dispatch({
      type: 'PROJECTS_SET',
      projects: state.projects.some((item) => item.id === imported.id)
        ? state.projects.map((item) => (item.id === imported.id ? imported : item))
        : [...state.projects, imported],
    });
    setDraftScene(null);
    setScenesError(null);
    setScenes(
      imported.storyboard
        ? sortScenes(imported.storyboard.scenes as unknown as Scene[])
        : [],
    );
  }

  async function handleRunJob(type: JobType) {
    if (!client || !project) {
      throw new Error('El motor local aún no está disponible.');
    }
    const job = await client.createJob({
      project_id: project.id,
      type,
      scene_ids: null,
    });
    dispatch({ type: 'JOB_UPSERT', job });
  }

  if (!project) {
    return (
      <section className="mx-auto w-full max-w-3xl px-4 py-10 text-center text-slate-300">
        <h2 className="text-xl font-semibold text-white">Estudio</h2>
        <p className="mt-2 text-sm text-slate-400">
          No hay ningún proyecto activo. Abre un proyecto desde la pestaña Proyectos para trabajar
          en él.
        </p>
      </section>
    );
  }

  const draftSceneId = draftScene?.id ?? null;

  return (
    <section aria-label="Estudio del proyecto" className="w-full space-y-4 px-4 py-4">
      {scenesError ? (
        <ErrorBanner
          title="No se pudieron cargar las escenas"
          message={scenesError}
          onDismiss={() => setScenesError(null)}
        />
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(250px,310px)_minmax(0,1fr)_minmax(260px,340px)]">
        <aside aria-label="Panel de escenas">
          <SceneListPanel
            project={project}
            scenes={scenes}
            selectedSceneId={selectedSceneId}
            draftSceneId={draftSceneId}
            catalog={state.catalog}
            activeJob={activeJob}
            jobs={state.jobs}
            jobProgressById={state.jobProgressById}
            onSelectScene={handleSelectScene}
            onGenerateScript={handleGenerateScript}
            onImportScript={handleImportScript}
            onRunJob={handleRunJob}
          />
        </aside>

        <main aria-label="Editor de la escena seleccionada">
          {selectedScene ? (
            <SceneEditorPanel
              project={project}
              scene={selectedScene}
              draft={selectedDraft}
              catalog={state.catalog}
              activeJob={activeJob}
              onDraftChange={handleDraftChange}
              onSceneSaved={handleSceneSaved}
            />
          ) : (
            <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-6 text-sm text-slate-400">
              {project.storyboard
                ? 'Selecciona una escena de la lista para editarla.'
                : 'Genera un guion o ejecuta el flujo completo para crear las escenas del proyecto.'}
            </div>
          )}
        </main>

        <aside aria-label="Vista previa">
          {preview ?? (
            <PreviewPanel
              project={project}
              scenes={scenes}
              selectedSceneId={selectedSceneId}
              draftScene={selectedDraft}
            />
          )}
        </aside>
      </div>

      <section aria-label="Cola de trabajos">
        {jobQueue ?? <JobQueuePanel />}
      </section>
    </section>
  );
}
