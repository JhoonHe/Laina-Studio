import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { HealthResponse } from '../../api/client';
import { isTauri, type EngineConnection } from '../../api/bridge';
import { ErrorBanner } from '../../components/ErrorBanner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';
import { StylePackCatalogPanel } from './StylePackCatalogPanel';
import geminiPresets from '../../../../presets/gemini.json';

export type DiagnosticsTab = 'diagnostics' | 'config';

export interface DiagnosticsModalProps {
  open: boolean;
  onClose: () => void;
  initialTab?: DiagnosticsTab;
}

const DEPENDENCY_ENTRIES: Array<{ key: keyof HealthResponse['dependencies']; label: string }> = [
  { key: 'sqlite', label: 'SQLite' },
  { key: 'kokoro_model', label: 'Modelo Kokoro' },
  { key: 'whisper_model', label: 'Modelo Whisper' },
  { key: 'node', label: 'Node.js' },
  { key: 'remotion_browser', label: 'Navegador Remotion' },
  { key: 'ffmpeg', label: 'FFmpeg' },
];

interface DesktopSettings {
  LAINA_DATA_DIR?: string;
  LAINA_MODELS_DIR?: string;
  HF_HOME?: string;
  LAINA_GEMINI_MODEL?: string;
  LAINA_GEMINI_TIMEOUT_SEC?: string;
}

interface EffectiveDesktopConfig {
  laina_data_dir: string;
  laina_models_dir: string | null;
  hf_home: string | null;
  laina_gemini_model: string | null;
  laina_gemini_timeout_sec: string | null;
}

interface DesktopConfigView {
  overrides: DesktopSettings;
  effective: EffectiveDesktopConfig;
  sources: Record<string, string>;
  has_gemini_api_key: boolean;
}

interface DesktopConfigInput {
  laina_data_dir?: string;
  laina_models_dir?: string;
  hf_home?: string;
  laina_gemini_model?: string;
  laina_gemini_timeout_sec?: string;
  gemini_api_key?: string;
  clear_gemini_api_key?: boolean;
}

interface GeminiSuggestion {
  model: string;
  label: string;
  note?: string;
}

function formatMb(mb: number | null): string {
  if (mb === null) return '—';
  return `${(mb / 1024).toFixed(1)} GB`;
}

const GEMINI_MODEL_SUGGESTIONS: GeminiSuggestion[] = Array.isArray(geminiPresets.suggestions)
  ? (geminiPresets.suggestions as GeminiSuggestion[])
  : [];

// -- Panel de Diagnóstico ---------------------------------------------------

interface DiagnosticsPanelProps {
  onRestart: () => Promise<void>;
  restarting: boolean;
}

function DiagnosticsPanel({ onRestart, restarting }: DiagnosticsPanelProps) {
  const { state, dispatch, client } = useStudio();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const tauri = isTauri();

  const fetchHealth = useCallback(async () => {
    if (!client) return;
    setLoading(true);
    try {
      const health = await client.getHealth();
      dispatch({ type: 'HEALTH_SET', health });
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [client, dispatch]);

  useEffect(() => {
    void fetchHealth();
    const timer = setInterval(() => {
      void fetchHealth();
    }, 4000);
    return () => clearInterval(timer);
  }, [fetchHealth]);

  const health = state.health;
  const connection = state.connection;
  const startupError =
    connection?.status === 'error'
      ? connection.last_error ?? 'El motor local no pudo iniciarse.'
      : null;

  async function copyStartupError() {
    if (!startupError) return;
    try {
      await navigator.clipboard.writeText(startupError);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // El portapapeles puede no estar disponible en algunos contextos.
    }
  }

  return (
    <section role="tabpanel" id="panel-diagnostics" aria-labelledby="tab-diagnostics">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-white">Estado de /health</h3>
        <button
          type="button"
          onClick={() => void fetchHealth()}
          disabled={loading || !client}
          className="rounded-md border border-slate-600 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
        >
          {loading ? 'Actualizando…' : 'Actualizar'}
        </button>
      </div>

      {error ? (
        <ErrorBanner
          title="No se pudo consultar /health"
          message={error}
          onDismiss={() => setError(null)}
        />
      ) : null}

      {!health ? (
        startupError ? (
          <div className="mt-3 space-y-3">
            <ErrorBanner title="El motor local no pudo iniciarse" message={startupError} />
            {tauri ? (
              <button
                type="button"
                onClick={() => void onRestart()}
                disabled={restarting}
                className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                {restarting ? 'Reintentando…' : 'Reintentar arranque del motor'}
              </button>
            ) : null}
          </div>
        ) : (
          <p className="mt-3 text-sm text-slate-400">
            {client
              ? 'Consultando estado del motor…'
              : connection?.status === 'starting' || connection?.status === 'stopped'
                ? 'Iniciando el motor local…'
                : 'El motor local no está conectado.'}
          </p>
        )
      ) : (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <StatusBadge tone={health.status === 'ok' ? 'success' : 'warning'}>
              Estado: {health.status}
            </StatusBadge>
            <StatusBadge tone="neutral">Versión: {health.engine_version}</StatusBadge>
            <StatusBadge tone={health.data_dir_ready ? 'success' : 'danger'}>
              Directorio de datos: {health.data_dir_ready ? 'listo' : 'no disponible'}
            </StatusBadge>
          </div>

          <section aria-label="Estado GPU" className="mt-3 rounded-lg border border-slate-700 bg-slate-950/60 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-semibold text-slate-100">GPU</h4>
              <StatusBadge tone={health.gpu.busy ? 'warning' : 'success'}>
                {health.gpu.busy ? 'busy (ocupada)' : 'libre'}
              </StatusBadge>
              <StatusBadge tone={health.gpu.cuda_available ? 'success' : 'neutral'}>
                {health.gpu.cuda_available ? 'CUDA disponible' : 'CUDA no disponible'}
              </StatusBadge>
            </div>
            <dl className="mt-2 grid gap-1 text-sm text-slate-300 sm:grid-cols-2">
              <div>
                <dt className="inline text-slate-500">Nombre: </dt>
                <dd className="inline">{health.gpu.name ?? '—'}</dd>
              </div>
              <div>
                <dt className="inline text-slate-500">VRAM: </dt>
                <dd className="inline">
                  {formatMb(health.gpu.vram_free_mb)} libres de {formatMb(health.gpu.vram_total_mb)}
                </dd>
              </div>
            </dl>
          </section>

          <section aria-label="Dependencias" className="mt-3 rounded-lg border border-slate-700 bg-slate-950/60 p-3">
            <h4 className="text-sm font-semibold text-slate-100">Dependencias (6)</h4>
            <ul className="mt-2 space-y-2">
              {DEPENDENCY_ENTRIES.map(({ key, label }) => {
                const dependency = health.dependencies[key];
                return (
                  <li
                    key={key}
                    className="flex flex-col gap-1 rounded-md border border-slate-800 bg-slate-900/70 p-2 text-sm"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-slate-100">{label}</span>
                      <code className="text-xs text-slate-400">{key}</code>
                      <StatusBadge tone={dependency.available ? 'success' : 'danger'}>
                        {dependency.available ? 'Disponible' : 'No disponible'}
                      </StatusBadge>
                    </div>
                    <p className="text-xs text-slate-300">{dependency.detail}</p>
                    <p className="break-all text-xs text-slate-500">
                      Ruta: {dependency.path ?? '—'}
                    </p>
                  </li>
                );
              })}
            </ul>
          </section>
        </>
      )}

      {startupError ? (
        <section aria-label="Salida de error del motor" className="mt-3 rounded-lg border border-rose-500/40 bg-slate-950/60 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-rose-200">stderr del motor (redactado)</h4>
            <button
              type="button"
              onClick={() => void copyStartupError()}
              className="rounded-md border border-slate-600 px-2 py-0.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              {copied ? 'Copiado' : 'Copiar'}
            </button>
          </div>
          <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md bg-slate-950 p-3 text-xs leading-relaxed text-slate-300">
            {startupError}
          </pre>
        </section>
      ) : null}
    </section>
  );
}

// -- Panel de Configuración --------------------------------------------------

interface ConfigPanelProps {
  onEngineRestarted: (connection: EngineConnection) => void;
}

function ConfigPanel({ onEngineRestarted }: ConfigPanelProps) {
  const { dispatch } = useStudio();
  const [config, setConfig] = useState<DesktopConfigView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [dataDir, setDataDir] = useState('');
  const [modelsDir, setModelsDir] = useState('');
  const [hfHome, setHfHome] = useState('');
  const [geminiModel, setGeminiModel] = useState('');
  const [geminiTimeout, setGeminiTimeout] = useState('');
  const [geminiKey, setGeminiKey] = useState('');
  const [clearGeminiKey, setClearGeminiKey] = useState(false);

  const loadConfig = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const view = await invoke<DesktopConfigView>('get_desktop_config');
      setConfig(view);
      setDataDir(view.overrides.LAINA_DATA_DIR ?? '');
      setModelsDir(view.overrides.LAINA_MODELS_DIR ?? '');
      setHfHome(view.overrides.HF_HOME ?? '');
      setGeminiModel(view.overrides.LAINA_GEMINI_MODEL ?? '');
      setGeminiTimeout(view.overrides.LAINA_GEMINI_TIMEOUT_SEC ?? '');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  async function pickDirectory(
    setter: (value: string) => void,
    field: string,
  ): Promise<void> {
    setError(null);
    try {
      const selected = await invoke<string | null>('select_directory');
      if (selected) setter(selected);
    } catch (err) {
      setError(
        err instanceof Error
          ? `No se pudo seleccionar la carpeta de ${field}: ${err.message}`
          : String(err),
      );
    }
  }

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSuccess(null);

    const trimmedTimeout = geminiTimeout.trim();
    if (trimmedTimeout !== '') {
      const parsed = Number(trimmedTimeout);
      if (!Number.isFinite(parsed) || parsed <= 0) {
        setError('LAINA_GEMINI_TIMEOUT_SEC debe ser un número mayor que 0.');
        return;
      }
    }

    setSaving(true);
    try {
      const input: DesktopConfigInput = {
        laina_data_dir: dataDir.trim(),
        laina_models_dir: modelsDir.trim(),
        hf_home: hfHome.trim(),
        laina_gemini_model: geminiModel.trim(),
        laina_gemini_timeout_sec: trimmedTimeout,
      };
      if (clearGeminiKey) {
        input.clear_gemini_api_key = true;
      } else if (geminiKey.trim()) {
        input.gemini_api_key = geminiKey.trim();
      }

      await invoke<void>('save_desktop_config', { input });
      const connection = await invoke<EngineConnection>('restart_engine');
      onEngineRestarted(connection);
      dispatch({ type: 'REFRESH_REQUEST' });

      // La clave nunca se conserva en el estado del frontend tras guardarla.
      setGeminiKey('');
      setClearGeminiKey(false);
      await loadConfig();
      setSuccess('Configuración guardada y motor reiniciado correctamente.');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  const FIELD_CLASS =
    'mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500';

  return (
    <section role="tabpanel" id="panel-config" aria-labelledby="tab-config">
      <h3 className="text-base font-semibold text-white">Configuración local (Windows)</h3>
      <p className="mt-1 text-xs text-slate-400">
        Los cambios de rutas se guardan en la configuración de escritorio y se aplican al reiniciar
        el motor. La clave de Gemini se guarda en Windows Credential Manager y nunca se muestra.
      </p>

      {error ? (
        <div className="mt-3">
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
        </div>
      ) : null}
      {success ? (
        <p
          role="status"
          className="mt-3 rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200"
        >
          {success}
        </p>
      ) : null}

      {loading && !config ? (
        <p className="mt-3 text-sm text-slate-400">Cargando configuración local…</p>
      ) : (
        <form onSubmit={handleSave} className="mt-3 space-y-3">
          {[
            {
              id: 'config-data-dir',
              label: 'LAINA_DATA_DIR',
              value: dataDir,
              setter: setDataDir,
              placeholder: config?.effective.laina_data_dir ?? '',
              effective: config?.effective.laina_data_dir ?? '—',
              source: config?.sources.laina_data_dir,
            },
            {
              id: 'config-models-dir',
              label: 'LAINA_MODELS_DIR',
              value: modelsDir,
              setter: setModelsDir,
              placeholder: config?.effective.laina_models_dir ?? 'Sin configurar',
              effective: config?.effective.laina_models_dir ?? '—',
              source: config?.sources.laina_models_dir,
            },
            {
              id: 'config-hf-home',
              label: 'HF_HOME',
              value: hfHome,
              setter: setHfHome,
              placeholder: config?.effective.hf_home ?? 'Sin configurar',
              effective: config?.effective.hf_home ?? '—',
              source: config?.sources.hf_home,
            },
          ].map((field) => (
            <div key={field.id}>
              <label htmlFor={field.id} className="block text-sm font-medium text-slate-200">
                {field.label}
              </label>
              <div className="mt-1 flex gap-2">
                <input
                  id={field.id}
                  type="text"
                  value={field.value}
                  onChange={(event) => field.setter(event.target.value)}
                  placeholder={field.placeholder}
                  className={FIELD_CLASS}
                />
                <button
                  type="button"
                  onClick={() => void pickDirectory(field.setter, field.label)}
                  className="mt-1 shrink-0 self-start rounded-md border border-slate-600 px-3 py-2 text-sm font-medium text-slate-100 hover:bg-slate-800"
                >
                  Examinar
                </button>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                Efectivo: {field.effective}
                {field.source ? ` (${field.source})` : ''}
              </p>
            </div>
          ))}

          <div>
            <label htmlFor="config-gemini-model" className="block text-sm font-medium text-slate-200">
              LAINA_GEMINI_MODEL
            </label>
            <input
              id="config-gemini-model"
              type="text"
              list="gemini-model-suggestions"
              value={geminiModel}
              onChange={(event) => setGeminiModel(event.target.value)}
              placeholder={config?.effective.laina_gemini_model ?? 'Sin configurar'}
              className={FIELD_CLASS}
            />
            <datalist id="gemini-model-suggestions">
              {GEMINI_MODEL_SUGGESTIONS.map((suggestion) => (
                <option key={suggestion.model} value={suggestion.model}>
                  {suggestion.label}
                </option>
              ))}
            </datalist>
            {GEMINI_MODEL_SUGGESTIONS.length > 0 ? (
              <p className="mt-1 text-xs text-slate-500">
                Sugerencias: {GEMINI_MODEL_SUGGESTIONS.map((s) => s.label).join(' · ')}. También
                puedes escribir cualquier modelo manualmente.
              </p>
            ) : null}
            <p className="mt-1 text-xs text-slate-500">
              Efectivo: {config?.effective.laina_gemini_model ?? '—'}
            </p>
          </div>

          <div>
            <label htmlFor="config-gemini-timeout" className="block text-sm font-medium text-slate-200">
              LAINA_GEMINI_TIMEOUT_SEC
            </label>
            <input
              id="config-gemini-timeout"
              type="number"
              min={0.01}
              step="any"
              value={geminiTimeout}
              onChange={(event) => setGeminiTimeout(event.target.value)}
              placeholder={config?.effective.laina_gemini_timeout_sec ?? '90'}
              className={FIELD_CLASS}
            />
            <p className="mt-1 text-xs text-slate-500">
              Timeout por petición a Gemini en segundos (mayor que 0). Efectivo:{' '}
              {config?.effective.laina_gemini_timeout_sec ?? '—'}
            </p>
          </div>

          <div className="rounded-md border border-slate-700 bg-slate-950/60 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="config-gemini-key" className="text-sm font-medium text-slate-200">
                GEMINI_API_KEY
              </label>
              <StatusBadge tone={config?.has_gemini_api_key ? 'success' : 'neutral'}>
                {config?.has_gemini_api_key
                  ? 'Clave guardada en Credential Manager'
                  : 'Sin clave guardada'}
              </StatusBadge>
            </div>
            <input
              id="config-gemini-key"
              type="password"
              value={geminiKey}
              onChange={(event) => setGeminiKey(event.target.value)}
              disabled={clearGeminiKey}
              autoComplete="new-password"
              placeholder={
                config?.has_gemini_api_key
                  ? 'Escribe una nueva clave para reemplazarla (opcional)'
                  : 'Escribe la clave para guardarla (opcional)'
              }
              className="mt-2 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 disabled:opacity-50"
            />
            <label className="mt-2 flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={clearGeminiKey}
                onChange={(event) => {
                  setClearGeminiKey(event.target.checked);
                  if (event.target.checked) setGeminiKey('');
                }}
              />
              Borrar la clave guardada de Windows Credential Manager
            </label>
            <p className="mt-1 text-xs text-slate-500">
              El valor actual nunca se muestra ni se persiste en el frontend.
            </p>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={saving || loading}
              className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {saving ? 'Guardando y reiniciando…' : 'Guardar y reiniciar motor'}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

// -- Modal con pestañas ------------------------------------------------------

export function DiagnosticsModal({ open, onClose, initialTab = 'diagnostics' }: DiagnosticsModalProps) {
  const { dispatch } = useStudio();
  const [tab, setTab] = useState<DiagnosticsTab>(initialTab);
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setRestartError(null);
    }
  }, [open, initialTab]);

  async function handleRestart() {
    setRestarting(true);
    setRestartError(null);
    try {
      const connection = await invoke<EngineConnection>('restart_engine');
      dispatch({ type: 'CONNECTION_SET', connection });
    } catch (err) {
      setRestartError(err instanceof Error ? err.message : String(err));
    } finally {
      setRestarting(false);
    }
  }

  if (!open) return null;

  return (
    <Modal title="Diagnóstico del motor" onClose={onClose} maxWidthClass="max-w-2xl">
      <div role="tablist" aria-label="Diagnóstico y configuración" className="flex gap-1 border-b border-slate-700 pb-2">
        <button
          type="button"
          role="tab"
          id="tab-diagnostics"
          aria-selected={tab === 'diagnostics'}
          aria-controls="panel-diagnostics"
          onClick={() => setTab('diagnostics')}
          className={`rounded-md px-3 py-1.5 text-sm font-medium ${
            tab === 'diagnostics'
              ? 'bg-sky-600 text-white'
              : 'text-slate-300 hover:bg-slate-800'
          }`}
        >
          Diagnóstico
        </button>
        <button
          type="button"
          role="tab"
          id="tab-config"
          aria-selected={tab === 'config'}
          aria-controls="panel-config"
          onClick={() => setTab('config')}
          className={`rounded-md px-3 py-1.5 text-sm font-medium ${
            tab === 'config'
              ? 'bg-sky-600 text-white'
              : 'text-slate-300 hover:bg-slate-800'
          }`}
        >
          Configuración
        </button>
      </div>

      {restartError ? (
        <div className="mt-3">
          <ErrorBanner
            title="No se pudo reiniciar el motor"
            message={restartError}
            onDismiss={() => setRestartError(null)}
          />
        </div>
      ) : null}

      <div className="mt-4 space-y-4">
        {tab === 'diagnostics' ? (
          <DiagnosticsPanel onRestart={handleRestart} restarting={restarting} />
        ) : (
          <ConfigPanel
            onEngineRestarted={(connection) =>
              dispatch({ type: 'CONNECTION_SET', connection })
            }
          />
        )}
        <StylePackCatalogPanel />
      </div>
    </Modal>
  );
}
