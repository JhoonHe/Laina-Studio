import { useMemo, useState, type FormEvent } from 'react';
import { isApiClientError, type Project } from '../../api';
import type { UpdateProjectRequest } from '../../api/client';
import { ErrorBanner } from '../../components/ErrorBanner';
import { Modal } from '../../components/Modal';
import { useStudio } from '../../state/StudioContext';
import type { StylePackId, VoiceConfig } from '../../types/storyboard.generated';
import { extractStylePackOptions } from './CreateProjectModal';
import {
  DEFAULT_VOICE,
  EDGE_TTS_WARNING,
  VOICE_PROVIDER_LABELS,
  voicesForProvider,
} from './voicePresets';

export interface ProjectSettingsModalProps {
  project: Project;
  onClose: () => void;
  onSaved?: (project: Project) => void;
}

function sameVoice(a: VoiceConfig, b: VoiceConfig): boolean {
  return (
    a.provider === b.provider && a.voiceId === b.voiceId && a.speed === b.speed
  );
}

export function ProjectSettingsModal({
  project,
  onClose,
  onSaved,
}: ProjectSettingsModalProps) {
  const { state, dispatch, client } = useStudio();
  const storyboard = project.storyboard;
  const catalogStyleOptions = useMemo(
    () => extractStylePackOptions(state.catalog),
    [state.catalog],
  );

  const styleOptions = useMemo(() => {
    if (catalogStyleOptions.length > 0) return catalogStyleOptions;
    return [
      { id: 'editorial', label: 'Editorial' },
      { id: 'neobrutalism', label: 'Neobrutalism' },
    ];
  }, [catalogStyleOptions]);

  const initialVoice: VoiceConfig = storyboard?.voice
    ? { ...storyboard.voice }
    : DEFAULT_VOICE;
  const initialStylePack =
    storyboard?.stylePack ?? (styleOptions[0]?.id as StylePackId) ?? 'editorial';

  const [title, setTitle] = useState(project.title);
  const [topic, setTopic] = useState(project.topic);
  const [stylePack, setStylePack] = useState<string>(initialStylePack);
  const [targetDurationSec, setTargetDurationSec] = useState(
    storyboard?.targetDurationSec ?? 45,
  );
  const [fps, setFps] = useState<30 | 60>(storyboard?.fps ?? 30);
  const [provider, setProvider] = useState<VoiceConfig['provider']>(initialVoice.provider);
  const [voiceId, setVoiceId] = useState(initialVoice.voiceId);
  const [speed, setSpeed] = useState(initialVoice.speed);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const voiceOptions = voicesForProvider(provider);
  const voiceChanged = !sameVoice(
    { provider, voiceId, speed },
    initialVoice,
  );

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
      setError('El motor local aún no está disponible.');
      return;
    }
    const trimmedTitle = title.trim();
    const trimmedTopic = topic.trim();
    if (trimmedTitle.length < 1 || trimmedTitle.length > 140) {
      setError('El título debe tener entre 1 y 140 caracteres.');
      return;
    }
    if (trimmedTopic.length < 3 || trimmedTopic.length > 300) {
      setError('El tema debe tener entre 3 y 300 caracteres.');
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

    const payload: UpdateProjectRequest = {
      title: trimmedTitle,
      topic: trimmedTopic,
      stylePack: stylePack as StylePackId,
      targetDurationSec,
      fps,
      voice: { provider, voiceId, speed },
    };

    setSaving(true);
    setError(null);
    try {
      const updated = await client.updateProject(project.id, payload);
      dispatch({
        type: 'PROJECTS_SET',
        projects: state.projects.map((item) => (item.id === updated.id ? updated : item)),
      });
      if (state.activeProject?.id === updated.id) {
        dispatch({ type: 'ACTIVE_PROJECT_SET', project: updated });
      }
      onSaved?.(updated);
      onClose();
    } catch (err) {
      if (isApiClientError(err)) {
        setError(err.details ? `${err.message} (${err.details})` : err.message);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={`Ajustes del proyecto`} onClose={onClose} maxWidthClass="max-w-xl">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error ? <ErrorBanner title="No se pudo guardar el proyecto" message={error} /> : null}

        <div>
          <p className="text-xs text-slate-400">Proyecto: {project.id}</p>
        </div>

        <div>
          <label htmlFor="settings-title" className="block text-sm font-medium text-slate-200">
            Título
          </label>
          <input
            id="settings-title"
            type="text"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={140}
            required
            className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          />
        </div>

        <div>
          <label htmlFor="settings-topic" className="block text-sm font-medium text-slate-200">
            Tema
          </label>
          <textarea
            id="settings-topic"
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            rows={3}
            maxLength={300}
            required
            className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="settings-style-pack" className="block text-sm font-medium text-slate-200">
              Estilo visual
            </label>
            <select
              id="settings-style-pack"
              value={stylePack}
              onChange={(event) => setStylePack(event.target.value)}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {styleOptions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label} ({option.id})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="settings-duration" className="block text-sm font-medium text-slate-200">
              Duración objetivo (segundos)
            </label>
            <input
              id="settings-duration"
              type="number"
              min={30}
              max={60}
              step={1}
              value={targetDurationSec}
              onChange={(event) => setTargetDurationSec(Number(event.target.value))}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>

          <div>
            <label htmlFor="settings-fps" className="block text-sm font-medium text-slate-200">
              Cuadros por segundo
            </label>
            <select
              id="settings-fps"
              value={fps}
              onChange={(event) => setFps(Number(event.target.value) === 60 ? 60 : 30)}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value={30}>30 fps</option>
              <option value={60}>60 fps</option>
            </select>
          </div>

          <div>
            <label htmlFor="settings-voice-provider" className="block text-sm font-medium text-slate-200">
              Proveedor de voz
            </label>
            <select
              id="settings-voice-provider"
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
            <label htmlFor="settings-voice-id" className="block text-sm font-medium text-slate-200">
              Voz
            </label>
            <select
              id="settings-voice-id"
              value={voiceId}
              onChange={(event) => setVoiceId(event.target.value)}
              className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {/* Si la voz guardada no está en la lista actual, se conserva como opción. */}
              {!voiceOptions.some((option) => option.voiceId === voiceId) ? (
                <option value={voiceId}>{voiceId}</option>
              ) : null}
              {voiceOptions.map((option) => (
                <option key={`${option.provider}-${option.voiceId}`} value={option.voiceId}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="settings-voice-speed" className="block text-sm font-medium text-slate-200">
              Velocidad (×)
            </label>
            <input
              id="settings-voice-speed"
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

        <div
          role="note"
          className={`rounded-md border px-3 py-2 text-xs ${
            voiceChanged
              ? 'border-amber-500/70 bg-amber-500/10 text-amber-200'
              : 'border-slate-700 bg-slate-950/60 text-slate-300'
          }`}
        >
          Cambiar la voz invalidará el audio de las escenas afectadas; será necesario regenerar la
          voz y los subtítulos de esas escenas.
        </div>

        {provider === 'edge_tts' ? (
          <p
            role="note"
            className="rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
          >
            Aviso Edge TTS: <strong>{EDGE_TTS_WARNING}</strong>.
          </p>
        ) : null}

        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={saving || !client}
            className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {saving ? 'Guardando…' : 'Guardar cambios'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
