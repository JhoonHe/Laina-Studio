import { useMemo, useState, type FormEvent } from 'react';
import { ApiClientError, isApiClientError, type Project } from '../../api';
import type { CatalogResponse, CreateProjectRequest } from '../../api/client';
import { ErrorBanner } from '../../components/ErrorBanner';
import { Modal } from '../../components/Modal';
import { useStudio } from '../../state/StudioContext';
import type { StylePackId, VoiceConfig } from '../../types/storyboard.generated';
import {
  DEFAULT_VOICE,
  EDGE_TTS_WARNING,
  VOICE_PROVIDER_LABELS,
  voicesForProvider,
} from './voicePresets';

export interface CreateProjectModalProps {
  onClose: () => void;
  onCreated?: (project: Project) => void;
}

interface StylePackOption {
  id: string;
  label: string;
}

export function extractStylePackOptions(catalog: CatalogResponse | null): StylePackOption[] {
  if (!catalog) return [];
  const options: StylePackOption[] = [];
  for (const entry of catalog.stylePacks) {
    const record = entry as Record<string, unknown>;
    const id = typeof record.id === 'string' ? record.id : '';
    if (!id) continue;
    const label = typeof record.label === 'string' && record.label ? record.label : id;
    options.push({ id, label });
  }
  return options;
}

export function CreateProjectModal({ onClose, onCreated }: CreateProjectModalProps) {
  const { state, dispatch, client } = useStudio();
  const styleOptions = useMemo(() => extractStylePackOptions(state.catalog), [state.catalog]);
  const initialStylePack = styleOptions[0]?.id ?? 'editorial';

  const [topic, setTopic] = useState('');
  const [title, setTitle] = useState('');
  const [stylePack, setStylePack] = useState<string>(initialStylePack);
  const [targetDurationSec, setTargetDurationSec] = useState(45);
  const [fps, setFps] = useState<30 | 60>(30);
  const [provider, setProvider] = useState<VoiceConfig['provider']>(DEFAULT_VOICE.provider);
  const [voiceId, setVoiceId] = useState(DEFAULT_VOICE.voiceId);
  const [speed, setSpeed] = useState(DEFAULT_VOICE.speed);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const voiceOptions = voicesForProvider(provider);

  function handleProviderChange(nextProvider: VoiceConfig['provider']) {
    setProvider(nextProvider);
    const options = voicesForProvider(nextProvider);
    if (nextProvider === 'kokoro' && options.some((o) => o.voiceId === DEFAULT_VOICE.voiceId)) {
      setVoiceId(DEFAULT_VOICE.voiceId);
    } else if (options.length > 0) {
      setVoiceId(options[0].voiceId);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!client) {
      setError('El motor local aún no está disponible. Reintenta cuando la conexión esté lista.');
      return;
    }
    const trimmedTopic = topic.trim();
    if (trimmedTopic.length < 3) {
      setError('El tema debe tener al menos 3 caracteres.');
      return;
    }
    if (trimmedTopic.length > 300) {
      setError('El tema no puede superar 300 caracteres.');
      return;
    }
    if (title.trim().length > 140) {
      setError('El título no puede superar 140 caracteres.');
      return;
    }
    if (!Number.isFinite(targetDurationSec) || targetDurationSec < 30 || targetDurationSec > 60) {
      setError('La duración objetivo debe estar entre 30 y 60 segundos.');
      return;
    }
    if (!voiceId) {
      setError('Selecciona una voz.');
      return;
    }

    const payload: CreateProjectRequest = {
      topic: trimmedTopic,
      title: title.trim() ? title.trim() : null,
      stylePack: stylePack as StylePackId,
      targetDurationSec,
      fps,
      voice: { provider, voiceId, speed },
    };

    setSubmitting(true);
    setError(null);
    try {
      const created = await client.createProject(payload);
      dispatch({ type: 'PROJECTS_SET', projects: [...state.projects, created] });
      onCreated?.(created);
      onClose();
    } catch (err) {
      if (isApiClientError(err)) {
        setError(err.details ? `${err.message} (${err.details})` : err.message);
      } else if (err instanceof ApiClientError) {
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal title="Nuevo proyecto" onClose={onClose} maxWidthClass="max-w-xl">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error ? <ErrorBanner title="No se pudo crear el proyecto" message={error} /> : null}

        <div>
          <label htmlFor="create-topic" className="block text-sm font-medium text-slate-200">
            Tema
          </label>
          <textarea
            id="create-topic"
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            rows={3}
            maxLength={300}
            required
            placeholder="¿De qué trata el video? (3 a 300 caracteres)"
            className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
          />
        </div>

        <div>
          <label htmlFor="create-title" className="block text-sm font-medium text-slate-200">
            Título (opcional)
          </label>
          <input
            id="create-title"
            type="text"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={140}
            placeholder="Si lo dejas vacío se usará el tema"
            className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="create-style-pack" className="block text-sm font-medium text-slate-200">
              Estilo visual
            </label>
            <select
              id="create-style-pack"
              value={stylePack}
              onChange={(event) => setStylePack(event.target.value)}
              disabled={styleOptions.length === 0}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {styleOptions.length === 0 ? (
                <option value="editorial">
                {state.connection?.status === 'error'
                  ? 'Catálogo no disponible'
                  : 'Cargando catálogo…'}
              </option>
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
            <label htmlFor="create-duration" className="block text-sm font-medium text-slate-200">
              Duración objetivo (segundos)
            </label>
            <input
              id="create-duration"
              type="number"
              min={30}
              max={60}
              step={1}
              value={targetDurationSec}
              onChange={(event) => setTargetDurationSec(Number(event.target.value))}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
            <p className="mt-1 text-xs text-slate-400">Entre 30 y 60 segundos.</p>
          </div>

          <div>
            <label htmlFor="create-fps" className="block text-sm font-medium text-slate-200">
              Cuadros por segundo
            </label>
            <select
              id="create-fps"
              value={fps}
              onChange={(event) => setFps(Number(event.target.value) === 60 ? 60 : 30)}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value={30}>30 fps</option>
              <option value={60}>60 fps</option>
            </select>
          </div>

          <div>
            <label htmlFor="create-voice-provider" className="block text-sm font-medium text-slate-200">
              Proveedor de voz
            </label>
            <select
              id="create-voice-provider"
              value={provider}
              onChange={(event) =>
                handleProviderChange(event.target.value === 'edge_tts' ? 'edge_tts' : 'kokoro')
              }
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="kokoro">{VOICE_PROVIDER_LABELS.kokoro}</option>
              <option value="edge_tts">{VOICE_PROVIDER_LABELS.edge_tts}</option>
            </select>
          </div>

          <div>
            <label htmlFor="create-voice-id" className="block text-sm font-medium text-slate-200">
              Voz
            </label>
            <select
              id="create-voice-id"
              value={voiceId}
              onChange={(event) => setVoiceId(event.target.value)}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {voiceOptions.map((option) => (
                <option key={`${option.provider}-${option.voiceId}`} value={option.voiceId}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="create-voice-speed" className="block text-sm font-medium text-slate-200">
              Velocidad (×)
            </label>
            <input
              id="create-voice-speed"
              type="number"
              min={0.5}
              max={2}
              step={0.05}
              value={speed}
              onChange={(event) => setSpeed(Number(event.target.value))}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
        </div>

        {provider === 'edge_tts' ? (
          <p
            role="note"
            className="rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
          >
            Aviso Edge TTS: <strong>{EDGE_TTS_WARNING}</strong>. Usa Kokoro por defecto para producción
            local.
          </p>
        ) : null}

        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={submitting || !client || styleOptions.length === 0}
            className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {submitting ? 'Creando…' : 'Crear proyecto'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
