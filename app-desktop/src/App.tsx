import { useState } from 'react';
import type { Project } from './api/client';
import { ErrorBanner } from './components/ErrorBanner';
import { TopBar, type MainView } from './components/TopBar';
import { DiagnosticsModal, type DiagnosticsTab } from './features/diagnostics/DiagnosticsModal';
import { ProjectStudioView } from './features/editor/ProjectStudioView';
import { ProjectsView } from './features/projects/ProjectsView';
import { StudioProvider, useStudio } from './state/StudioContext';

function StudioWorkspace({ project, onBack }: { project: Project | null; onBack: () => void }) {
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

  return <ProjectStudioView />;
}

function AppShell() {
  const { state, dispatch } = useStudio();
  const [view, setView] = useState<MainView>('projects');
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [diagnosticsTab, setDiagnosticsTab] = useState<DiagnosticsTab>('diagnostics');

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

  function openDiagnostics(tab: DiagnosticsTab) {
    setDiagnosticsTab(tab);
    setDiagnosticsOpen(true);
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
        onOpenDiagnostics={() => openDiagnostics('diagnostics')}
        onOpenConfig={() => openDiagnostics('config')}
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
          <StudioWorkspace project={state.activeProject} onBack={() => setView('projects')} />
        )}
      </main>

      <DiagnosticsModal
        open={diagnosticsOpen}
        onClose={() => setDiagnosticsOpen(false)}
        initialTab={diagnosticsTab}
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
