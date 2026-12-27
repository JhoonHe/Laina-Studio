import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { invoke } from '@tauri-apps/api/core';
import type { HealthResponse } from '../../api/client';
import { isTauri, type EngineConnection } from '../../api/bridge';
import { ErrorBanner } from '../../components/ErrorBanner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';

export interface DiagnosticsModalProps {
  open: boolean;
  onClose: () => void;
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
}

interface EffectiveDesktopConfig {
  laina_data_dir: string;
  laina_models_dir: string | null;
  hf_home: string | null;
  laina_gemini_model: string | null;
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
  gemini_api_key?: string;
  clear_gemini_api_key?: boolean;
}

function formatMb(mb: number | null): string {
  if (mb === null) return '—';
  return `${(mb / 1024).toFixed(1)} GB`;
}

interface TauriConfigSectionProps {
  onEngineRestarted: (connection: EngineConnection) => void;
}

function TauriConfigSection({ onEngineRestarted }: TauriConfigSectionProps) {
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
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const input: DesktopConfigInput = {
        laina_data_dir: dataDir.trim(),
        laina_models_dir: modelsDir.trim(),
        hf_home: hfHome.trim(),
        laina_gemini_model: geminiModel.trim(),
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

  return (
    <section aria-label="Configuración local" className="mt-6 border-t border-slate-700 pt-4">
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
          <div>
            <label htmlFor="config-data-dir" className="block text-sm font-medium text-slate-200">
              LAINA_DATA_DIR
            </label>
            <input
              id="config-data-dir"
              type="text"
              value={dataDir}
              onChange={(event) => setDataDir(event.target.value)}
              placeholder={config?.effective.laina_data_dir ?? ''}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
            />
            <p className="mt-1 text-xs text-slate-500">
              Efectivo: {config?.effective.laina_data_dir ?? '—'}
              {config?.sources.laina_data_dir ? ` (${config.sources.laina_data_dir})` : ''}
            </p>
          </div>

          <div>
            <label htmlFor="config-models-dir" className="block text-sm font-medium text-slate-200">
              LAINA_MODELS_DIR
            </label>
            <input
              id="config-models-dir"
              type="text"
              value={modelsDir}
              onChange={(event) => setModelsDir(event.target.value)}
              placeholder={config?.effective.laina_models_dir ?? 'Sin configurar'}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
            />
            <p className="mt-1 text-xs text-slate-500">
              Efectivo: {config?.effective.laina_models_dir ?? '—'}
            </p>
          </div>

          <div>
            <label htmlFor="config-hf-home" className="block text-sm font-medium text-slate-200">
              HF_HOME
            </label>
            <input
              id="config-hf-home"
              type="text"
              value={hfHome}
              onChange={(event) => setHfHome(event.target.value)}
              placeholder={config?.effective.hf_home ?? 'Sin configurar'}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
            />
            <p className="mt-1 text-xs text-slate-500">
              Efectivo: {config?.effective.hf_home ?? '—'}
            </p>
          </div>

          <div>
            <label htmlFor="config-gemini-model" className="block text-sm font-medium text-slate-200">
              LAINA_GEMINI_MODEL
            </label>
            <input
              id="config-gemini-model"
              type="text"
              value={geminiModel}
              onChange={(event) => setGeminiModel(event.target.value)}
              placeholder={config?.effective.laina_gemini_model ?? 'Sin configurar'}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
            />
            <p className="mt-1 text-xs text-slate-500">
              Efectivo: {config?.effective.laina_gemini_model ?? '—'}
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

export function DiagnosticsModal({ open, onClose }: DiagnosticsModalProps) {
  const { state, dispatch, client } = useStudio();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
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
    if (!open) return;
    void fetchHealth();
    const timer = setInterval(() => {
      void fetchHealth();
    }, 4000);
    return () => clearInterval(timer);
  }, [open, fetchHealth]);

  if (!open) return null;

  const health = state.health;
  const connection = state.connection;
  const connectionStartupError =
    connection?.status === 'error'
      ? connection.last_error ?? 'El motor local no pudo iniciarse.'
      : null;

  return (
    <Modal title="Diagnóstico del motor" onClose={onClose} maxWidthClass="max-w-2xl">
      <div className="space-y-4">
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
          connectionStartupError ? (
            <ErrorBanner
              title="El motor local no pudo iniciarse"
              message={connectionStartupError}
            />
          ) : (
            <p className="text-sm text-slate-400">
              {client
                ? 'Consultando estado del motor…'
                : connection?.status === 'starting' || connection?.status === 'stopped'
                  ? 'Iniciando el motor local…'
                  : 'El motor local no está conectado.'}
            </p>
          )
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge tone={health.status === 'ok' ? 'success' : 'warning'}>
                Estado: {health.status}
              </StatusBadge>
              <StatusBadge tone="neutral">Versión: {health.engine_version}</StatusBadge>
              <StatusBadge tone={health.data_dir_ready ? 'success' : 'danger'}>
                Directorio de datos: {health.data_dir_ready ? 'listo' : 'no disponible'}
              </StatusBadge>
            </div>

            <section aria-label="Estado GPU" className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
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

            <section aria-label="Dependencias" className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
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

        {tauri ? (
          <TauriConfigSection
            onEngineRestarted={(connection) =>
              dispatch({ type: 'CONNECTION_SET', connection })
            }
          />
        ) : null}
      </div>
    </Modal>
  );
}
