import { useState, type ChangeEvent, type FormEvent } from 'react';
import { ErrorBanner } from '../../components/ErrorBanner';
import type { Storyboard } from '../../types/storyboard.generated';
import { describeApiError, type EditorErrorInfo } from './errors';

export interface ManualScriptImportProps {
  disabled?: boolean;
  onImport: (storyboard: Storyboard) => Promise<void>;
}

const LABEL_CLASS = 'block text-xs font-medium text-slate-300';
const INPUT_CLASS =
  'mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 disabled:opacity-60';

function readFileText(file: File): Promise<string> {
  if (typeof file.text === 'function') {
    return file.text();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(reader.error ?? new Error('No se pudo leer el archivo.'));
    reader.readAsText(file);
  });
}

export function ManualScriptImport({ disabled = false, onImport }: ManualScriptImportProps) {
  const [jsonText, setJsonText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<EditorErrorInfo | null>(null);

  async function handleImport(event: FormEvent) {
    event.preventDefault();
    const trimmed = jsonText.trim();
    if (!trimmed) {
      setError({
        title: 'Guion vacío',
        message: 'Pega un guion en JSON o carga un archivo .json antes de importar.',
        details: null,
      });
      return;
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch (parseError) {
      setError({
        title: 'JSON inválido',
        message:
          'El texto no es un JSON válido. Revisa comillas, comas y llaves antes de importar.',
        details: parseError instanceof Error ? parseError.message : null,
      });
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await onImport(parsed as Storyboard);
    } catch (importError) {
      setError(describeApiError(importError, 'No se pudo importar el guion'));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const content = await readFileText(file);
      setJsonText(content);
      setError(null);
    } catch (readError) {
      setError({
        title: 'No se pudo leer el archivo',
        message: readError instanceof Error ? readError.message : String(readError),
        details: null,
      });
    }
  }

  return (
    <section
      aria-label="Importar guion manual"
      className="rounded-lg border border-slate-700 bg-slate-950/40 p-3"
    >
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
        Importar guion manual
      </h3>
      <p className="mt-1 text-xs text-slate-400">
        Pega un storyboard JSON válido o carga un archivo .json para crear las escenas sin llamar a
        Gemini.
      </p>

      {error ? (
        <div className="mt-3">
          <ErrorBanner
            title={error.title}
            message={error.message}
            details={error.details}
            onDismiss={() => setError(null)}
          />
        </div>
      ) : null}

      <form onSubmit={handleImport} className="mt-3 space-y-3">
        <div>
          <label htmlFor="manual-script-json" className={LABEL_CLASS}>
            Guion manual (JSON)
          </label>
          <textarea
            id="manual-script-json"
            value={jsonText}
            rows={6}
            disabled={disabled || submitting}
            placeholder='{"schema_version": "1.0.0", "id": "...", "scenes": [...]}'
            onChange={(event) => setJsonText(event.target.value)}
            className={`${INPUT_CLASS} font-mono text-xs`}
          />
        </div>

        <div>
          <label htmlFor="manual-script-file" className={LABEL_CLASS}>
            Cargar archivo .json
          </label>
          <input
            id="manual-script-file"
            type="file"
            accept=".json,application/json"
            disabled={disabled || submitting}
            onChange={(event) => void handleFileChange(event)}
            className="mt-1 block w-full text-xs text-slate-300 file:mr-2 file:rounded-md file:border-0 file:bg-slate-700 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-100 disabled:opacity-60"
          />
        </div>

        <button
          type="submit"
          disabled={disabled || submitting}
          className="w-full rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          {submitting ? 'Importando…' : 'Importar guion'}
        </button>
      </form>
    </section>
  );
}
