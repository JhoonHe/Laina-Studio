import { useEffect, useState } from 'react';
import type {
  CatalogResponse,
  Project,
  RegenerateSceneRequest,
  UpdateSceneRequest,
} from '../../api/client';
import { ErrorBanner } from '../../components/ErrorBanner';
import { StatusBadge } from '../../components/StatusBadge';
import { useStudio } from '../../state/StudioContext';
import type { Scene } from '../../types/storyboard.generated';
import { CaptionsViewer } from './CaptionsViewer';
import { CompositionFields } from './CompositionFields';
import { isColorTokenName } from './catalog';
import { describeApiError, type EditorErrorInfo } from './errors';

export interface SceneEditorPanelProps {
  project: Project;
  scene: Scene;
  /** Borrador local de esta escena, o null si no tiene cambios sin guardar. */
  draft: Scene | null;
  catalog: CatalogResponse | null;
  /** True mientras exista un trabajo pendiente o en ejecución del proyecto. */
  activeJob: boolean;
  onDraftChange: (draft: Scene | null) => void;
  onSceneSaved: (scene: Scene) => void;
}

type RegenerateStep = RegenerateSceneRequest['steps'][number];

const REGENERATE_STEPS: Array<{ id: RegenerateStep; label: string }> = [
  { id: 'tts', label: 'tts (voz)' },
  { id: 'transcribe', label: 'transcribe (subtítulos)' },
  { id: 'render', label: 'render (video)' },
];

const INPUT_CLASS =
  'mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 disabled:opacity-60';
const LABEL_CLASS = 'block text-xs font-medium text-slate-300';

function validateSceneForSave(scene: Scene): string | null {
  const narration = scene.narration.trim();
  if (narration.length < 1 || narration.length > 1000) {
    return 'La narración debe tener entre 1 y 1000 caracteres.';
  }
  if (scene.onScreenText.length > 200) {
    return 'El texto en pantalla no puede superar 200 caracteres.';
  }
  if (
    !Number.isFinite(scene.durationSec) ||
    scene.durationSec < 1 ||
    scene.durationSec > 30
  ) {
    return 'La duración planificada debe estar entre 1.0 y 30.0 segundos.';
  }
  if (scene.composition.props.length > 8) {
    return 'La escena admite como máximo 8 props.';
  }
  const card = scene.composition.card;
  if (card) {
    const headline = card.headline.trim();
    if (headline.length < 1 || headline.length > 120) {
      return 'El titular de la tarjeta debe tener entre 1 y 120 caracteres.';
    }
    if ((card.body ?? '').length > 240) {
      return 'El texto de la tarjeta no puede superar 240 caracteres.';
    }
    if ((card.badge ?? '').length > 40) {
      return 'La etiqueta de la tarjeta no puede superar 40 caracteres.';
    }
  }
  const colors = [
    scene.composition.characterColorToken,
    ...scene.composition.props.map((placement) => placement.color),
    card?.color,
  ].filter((color): color is string => typeof color === 'string');
  if (colors.some((color) => !isColorTokenName(color))) {
    return 'Los colores deben ser nombres de token del Style Pack activo; no se admiten valores hexadecimales ni RGB.';
  }
  return null;
}

export function SceneEditorPanel({
  project,
  scene,
  draft,
  catalog,
  activeJob,
  onDraftChange,
  onSceneSaved,
}: SceneEditorPanelProps) {
  const { client, dispatch } = useStudio();
  const current = draft && draft.id === scene.id ? draft : scene;

  const [durationText, setDurationText] = useState(() => String(scene.durationSec));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<EditorErrorInfo | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [regenerating, setRegenerating] = useState(false);
  const [regenerateError, setRegenerateError] = useState<EditorErrorInfo | null>(null);
  const [regenerateSuccess, setRegenerateSuccess] = useState<string | null>(null);
  const [regenerateSteps, setRegenerateSteps] = useState<Record<RegenerateStep, boolean>>({
    tts: true,
    transcribe: true,
    render: true,
  });

  useEffect(() => {
    setDurationText(String(scene.durationSec));
  }, [scene.id, scene.durationSec]);

  useEffect(() => {
    setSaveError(null);
    setSaveSuccess(null);
    setRegenerateError(null);
    setRegenerateSuccess(null);
    setRegenerateSteps({ tts: true, transcribe: true, render: true });
  }, [scene.id]);

  const selectedSteps = REGENERATE_STEPS.filter(
    (step) => regenerateSteps[step.id],
  ).map((step) => step.id);

  const plannedDuration =
    durationText.trim() !== '' && Number.isFinite(Number(durationText))
      ? Number(durationText)
      : current.durationSec;
  const actualDuration = current.actualDurationSec;
  const actualExceedsPlanned =
    typeof actualDuration === 'number' && actualDuration > plannedDuration;

  function updateDraft(next: Scene) {
    setSaveError(null);
    setSaveSuccess(null);
    onDraftChange(next);
  }

  function handleDurationChange(raw: string) {
    setDurationText(raw);
    if (raw.trim() === '') return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    updateDraft({ ...current, durationSec: parsed });
  }

  function handleAdjustDurationToAudio() {
    if (typeof actualDuration !== 'number') return;
    const adjusted = Math.min(30, Math.max(1, actualDuration));
    setDurationText(String(adjusted));
    updateDraft({ ...current, durationSec: adjusted });
  }

  async function handleSave() {
    if (!client) {
      setSaveError({
        title: 'Sin conexión con el motor local',
        message: 'El motor local aún no está disponible para guardar la escena.',
        details: null,
      });
      return;
    }
    const durationValue = durationText.trim() === '' ? Number.NaN : Number(durationText);
    const candidate: Scene = {
      ...current,
      narration: current.narration.trim(),
      durationSec: durationValue,
    };
    const validationMessage = validateSceneForSave(candidate);
    if (validationMessage) {
      setSaveSuccess(null);
      setSaveError({ title: 'Revisa la escena', message: validationMessage, details: null });
      return;
    }

    setSaving(true);
    setSaveError(null);
    setSaveSuccess(null);
    try {
      const updated = await client.updateScene(project.id, scene.id, {
        narration: candidate.narration,
        onScreenText: candidate.onScreenText,
        durationSec: candidate.durationSec,
        composition:
          candidate.composition as unknown as NonNullable<UpdateSceneRequest['composition']>,
      });
      onSceneSaved(updated);
      setSaveSuccess('Cambios guardados correctamente.');
    } catch (error) {
      setSaveError(describeApiError(error, 'No se pudo guardar la escena'));
    } finally {
      setSaving(false);
    }
  }

  async function handleRegenerate() {
    if (!client) {
      setRegenerateError({
        title: 'Sin conexión con el motor local',
        message: 'El motor local aún no está disponible para regenerar la escena.',
        details: null,
      });
      return;
    }
    if (selectedSteps.length === 0) {
      setRegenerateError({
        title: 'Selecciona al menos un paso',
        message: 'Elige tts, transcribe o render para regenerar la escena.',
        details: null,
      });
      return;
    }
    setRegenerating(true);
    setRegenerateError(null);
    setRegenerateSuccess(null);
    try {
      const job = await client.regenerateScene(project.id, scene.id, {
        steps: selectedSteps,
      });
      dispatch({ type: 'JOB_UPSERT', job });
      setRegenerateSuccess('Regeneración de escena encolada.');
    } catch (error) {
      setRegenerateError(describeApiError(error, 'No se pudo regenerar la escena'));
    } finally {
      setRegenerating(false);
    }
  }

  return (
    <section
      aria-label="Editor de escena"
      className="rounded-xl border border-slate-700 bg-slate-900 p-4"
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Escena {scene.order + 1}{' '}
            <span className="text-sm font-normal text-slate-400">({scene.id})</span>
          </h2>
          <p className="text-xs text-slate-400">
            Los cambios locales se reflejan en el borrador sin guardar hasta pulsar Guardar
            cambios.
          </p>
        </div>
        {draft ? <StatusBadge tone="warning">Borrador sin guardar</StatusBadge> : null}
      </header>

      <div className="mt-4 space-y-5">
        {saveError ? (
          <ErrorBanner
            title={saveError.title}
            message={saveError.message}
            details={saveError.details}
            onDismiss={() => setSaveError(null)}
          />
        ) : null}
        {saveSuccess ? (
          <p
            role="status"
            className="rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200"
          >
            {saveSuccess}
          </p>
        ) : null}

        <div>
          <label htmlFor="scene-narration" className={LABEL_CLASS}>
            Narración (narration)
          </label>
          <textarea
            id="scene-narration"
            value={current.narration}
            maxLength={1000}
            rows={4}
            disabled={saving}
            onChange={(event) => updateDraft({ ...current, narration: event.target.value })}
            className={INPUT_CLASS}
          />
          <p
            role="note"
            className={`mt-1 rounded-md border px-2 py-1 text-xs ${
              current.narration !== scene.narration
                ? 'border-amber-500/70 bg-amber-500/10 text-amber-200'
                : 'border-slate-700 bg-slate-950/50 text-slate-400'
            }`}
          >
            Cambiar la narración invalidará la voz y los subtítulos de esta escena; será necesario
            regenerarlos.
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="scene-on-screen-text" className={LABEL_CLASS}>
              Texto en pantalla (onScreenText)
            </label>
            <input
              id="scene-on-screen-text"
              type="text"
              value={current.onScreenText}
              maxLength={200}
              disabled={saving}
              onChange={(event) =>
                updateDraft({ ...current, onScreenText: event.target.value })
              }
              className={INPUT_CLASS}
            />
          </div>

          <div>
            <label htmlFor="scene-duration" className={LABEL_CLASS}>
              Duración planificada en segundos (durationSec)
            </label>
            <input
              id="scene-duration"
              type="number"
              min={1}
              max={30}
              step={0.1}
              value={durationText}
              disabled={saving}
              onChange={(event) => handleDurationChange(event.target.value)}
              className={INPUT_CLASS}
            />
            <p className="mt-1 text-xs text-slate-400">
              Rango permitido: 1.0 a 30.0 s.{' '}
              {typeof actualDuration === 'number'
                ? `Duración real del audio: ${actualDuration} s.`
                : 'Sin audio sintetizado todavía.'}
            </p>
          </div>
        </div>

        {actualExceedsPlanned ? (
          <div
            role="note"
            className="rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
          >
            <p>
              La duración real del audio ({actualDuration} s) supera la duración planificada (
              {plannedDuration} s).
            </p>
            <button
              type="button"
              onClick={handleAdjustDurationToAudio}
              disabled={saving}
              className="mt-2 rounded-md border border-amber-400/70 px-2.5 py-1 text-xs font-semibold text-amber-100 hover:bg-amber-500/20 disabled:opacity-50"
            >
              Ajustar duración al audio
            </button>
          </div>
        ) : null}

        <CompositionFields
          composition={current.composition}
          catalog={catalog}
          disabled={saving}
          onChange={(composition) => updateDraft({ ...current, composition })}
        />

        <div className="flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onClick={handleSave}
            disabled={saving || !client}
            className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {saving ? 'Guardando…' : 'Guardar cambios'}
          </button>
        </div>

        <fieldset className="rounded-lg border border-slate-700 p-3">
          <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-300">
            Regenerar escena
          </legend>
          {regenerateError ? (
            <div className="mb-2">
              <ErrorBanner
                title={regenerateError.title}
                message={regenerateError.message}
                details={regenerateError.details}
                onDismiss={() => setRegenerateError(null)}
              />
            </div>
          ) : null}
          {regenerateSuccess ? (
            <p
              role="status"
              className="mb-2 rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200"
            >
              {regenerateSuccess}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-4">
            {REGENERATE_STEPS.map((step) => (
              <label key={step.id} className="inline-flex items-center gap-1.5 text-xs text-slate-200">
                <input
                  type="checkbox"
                  checked={regenerateSteps[step.id]}
                  disabled={regenerating}
                  onChange={(event) =>
                    setRegenerateSteps((previous) => ({
                      ...previous,
                      [step.id]: event.target.checked,
                    }))
                  }
                />
                {step.label}
              </label>
            ))}
          </div>
          {selectedSteps.length === 0 ? (
            <p className="mt-2 text-xs text-amber-300">Selecciona al menos un paso.</p>
          ) : null}
          {current !== scene ? (
            <p className="mt-2 text-xs text-amber-300">
              Hay cambios sin guardar; guárdalos antes de regenerar si quieres incluirlos.
            </p>
          ) : null}
          <button
            type="button"
            onClick={handleRegenerate}
            disabled={activeJob || regenerating || !client || selectedSteps.length === 0}
            title={
              activeJob
                ? 'Hay un trabajo activo en la cola del proyecto; espera o cancélalo.'
                : undefined
            }
            className="mt-3 rounded-md border border-slate-500 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800 disabled:opacity-50"
          >
            {regenerating ? 'Encolando…' : 'Regenerar escena'}
          </button>
          {activeJob ? (
            <p className="mt-1 text-xs text-amber-300">
              Hay un trabajo activo; la regeneración estará disponible cuando termine.
            </p>
          ) : null}
        </fieldset>

        <section aria-label="Subtítulos de la escena">
          <h3 className="text-sm font-semibold text-slate-200">Subtítulos palabra por palabra</h3>
          <div className="mt-2">
            <CaptionsViewer captions={current.captions ?? []} />
          </div>
        </section>
      </div>
    </section>
  );
}
