import { useState } from 'react';
import type { Project } from './api/client';
import { ErrorBanner } from './components/ErrorBanner';
import { TopBar, type MainView } from './components/TopBar';
import { StatusBadge, PROJECT_STATUS_META } from './components/StatusBadge';
import { DiagnosticsModal } from './features/diagnostics/DiagnosticsModal';
import { ProjectsView } from './features/projects/ProjectsView';
import { StudioProvider, useStudio } from './state/StudioContext';

function StudioPlaceholder({ project, onBack }: { project: Project | null; onBack: () => void }) {
  if (!project) {
    return (
      <section className="mx-auto w-full max-w-3xl px-4 py-10 text-center text-slate-300">
        <h2 className="text-xl font-semibold text-white">Estudio</h2>
        <p className="mt-2 text-sm text-slate-400">
          No hay ningún proyecto activo. Abre un proyecto desde la pestaña Proyectos para trabajar
          en él.
        </p>
        <button
          type="button"
          onClick={onBack}
          className="mt-4 rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500"
        >
          Ir a Proyectos
        </button>
      </section>
    );
  }

  const meta = PROJECT_STATUS_META[project.status as keyof typeof PROJECT_STATUS_META];

  return (
    <section className="mx-auto w-full max-w-3xl px-4 py-10">
      <div className="rounded-xl border border-slate-700 bg-slate-900 p-6">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-xl font-semibold text-white">{project.title}</h2>
          {meta ? <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge> : null}
        </div>
        <p className="mt-2 text-sm text-slate-300">{project.topic}</p>
        <p className="mt-4 text-xs text-slate-400">
          Proyecto activo en el estudio. El editor de guion y escenas se incorpora en la siguiente
          tarea.
        </p>
      </div>
    </section>
  );
}

function AppShell() {
  const { state, dispatch } = useStudio();
  const [view, setView] = useState<MainView>('projects');
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);

  const restConnected =
    Boolean(state.connection) &&
    state.connection?.status === 'ready' &&
    Boolean(state.connection?.base_url && state.connection?.token) &&
    state.health !== null;

  const connectionError =
    state.connection?.status === 'error'
      ? state.connection.last_error ?? 'No se pudo conectar con el motor local.'
      : null;

  function handleOpenStudio(project: Project) {
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
    setView('studio');
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100">
      <TopBar
        view={view}
        onNavigate={setView}
        activeProject={state.activeProject}
        restConnected={restConnected}
        wsStatus={state.wsStatus}
        health={state.health}
        onOpenDiagnostics={() => setDiagnosticsOpen(true)}
      />

      {connectionError ? (
        <div className="mx-auto w-full max-w-5xl px-4 pt-4">
          <ErrorBanner title="Sin conexión con el motor local" message={connectionError} />
        </div>
      ) : null}

      <main className="flex-1">
        {view === 'projects' ? (
          <ProjectsView onOpenStudio={handleOpenStudio} />
        ) : (
          <StudioPlaceholder project={state.activeProject} onBack={() => setView('projects')} />
        )}
      </main>

      <DiagnosticsModal
        open={diagnosticsOpen}
        onClose={() => setDiagnosticsOpen(false)}
      />
    </div>
  );
}

export default function App() {
  return (
    <StudioProvider>
      <AppShell />
    </StudioProvider>
  );
}
