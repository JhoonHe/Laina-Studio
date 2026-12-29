import { useRef, useState, type ChangeEvent } from 'react';
import { ApiClientError } from '../../api/errors';
import { ErrorBanner } from '../../components/ErrorBanner';
import { useStudio } from '../../state/StudioContext';

interface CatalogReportView {
  loaded: string[];
  warnings: string[];
  errors: string[];
}

function describeCatalogError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return err.details ? `${err.message} Detalles: ${err.details}` : err.message;
  }
  return err instanceof Error ? err.message : String(err);
}

function formatIssue(issue: { path: string; message: string }): string {
  return issue.path ? `${issue.path}: ${issue.message}` : issue.message;
}

/**
 * Herramientas del catálogo visual: validar/recargar en caliente e importar
 * Style Packs locales (`style.json` o `.zip`) sin reiniciar el motor.
 */
export function StylePackCatalogPanel() {
  const { dispatch, client } = useStudio();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [reloading, setReloading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [report, setReport] = useState<CatalogReportView | null>(null);

  async function handleReloadCatalog(): Promise<void> {
    if (!client) return;
    setReloading(true);
    setError(null);
    setSuccess(null);
    setReport(null);
    try {
      const result = await client.reloadCatalog();
      dispatch({ type: 'CATALOG_SET', catalog: result.catalog });
      const parsed: CatalogReportView = {
        loaded: result.loadedStylePacks,
        warnings: result.warnings.map(formatIssue),
        errors: result.errors.map(formatIssue),
      };
      setReport(parsed);
      setSuccess(
        result.ok
          ? `Catálogo validado y recargado (${result.catalog.stylePacks.length} Style Packs).`
          : `Catálogo recargado con ${parsed.errors.length} error(es) de validación.`,
      );
    } catch (err) {
      setError(describeCatalogError(err));
    } finally {
      setReloading(false);
    }
  }

  async function handleImportFile(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || !client) return;

    const lowerName = file.name.toLowerCase();
    if (!lowerName.endsWith('.json') && !lowerName.endsWith('.zip')) {
      setError('Formato no admitido. Usa un archivo style.json o un paquete .zip.');
      return;
    }

    setImporting(true);
    setError(null);
    setSuccess(null);
    setReport(null);
    try {
      const result = await client.importStylePack(file);
      dispatch({ type: 'CATALOG_SET', catalog: result.catalog });
      setReport({
        loaded: [result.stylePack.id],
        warnings: (result.warnings ?? []).map(formatIssue),
        errors: [],
      });
      setSuccess(
        `Style Pack '${result.stylePack.label}' (${result.stylePack.id}) importado y catálogo actualizado.`,
      );
    } catch (err) {
      setError(describeCatalogError(err));
    } finally {
      setImporting(false);
    }
  }

  const busy = reloading || importing;

  return (
    <section
      aria-label="Catálogo visual y Style Packs"
      className="mt-4 rounded-lg border border-slate-700 bg-slate-950/60 p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">Catálogo visual (Style Packs)</h3>
          <p className="mt-1 text-xs text-slate-400">
            Relee y valida el catálogo en caliente o importa un Style Pack local
            (<code>style.json</code> o <code>.zip</code>) sin reiniciar el motor.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void handleReloadCatalog()}
          disabled={busy || !client}
          className="rounded-md border border-slate-600 px-3 py-1.5 text-sm font-medium text-slate-100 hover:bg-slate-800 disabled:opacity-50"
        >
          {reloading ? 'Validando…' : 'Validar / Recargar catálogo'}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label
          htmlFor="style-pack-import-input"
          className="text-xs font-medium text-slate-300"
        >
          Importar Style Pack (style.json o .zip)
        </label>
        <input
          ref={fileInputRef}
          id="style-pack-import-input"
          type="file"
          accept=".json,.zip,application/json,application/zip,application/x-zip-compressed"
          onChange={(event) => void handleImportFile(event)}
          disabled={busy || !client}
          className="block w-full max-w-sm text-xs text-slate-300 file:mr-2 file:rounded-md file:border file:border-slate-600 file:bg-slate-900 file:px-2 file:py-1 file:text-xs file:font-medium file:text-slate-100 hover:file:bg-slate-800 disabled:opacity-50"
        />
        {importing ? <span className="text-xs text-slate-400">Importando…</span> : null}
      </div>

      {error ? (
        <div className="mt-3">
          <ErrorBanner
            title="No se pudo validar o importar el Style Pack"
            message={error}
            onDismiss={() => setError(null)}
          />
        </div>
      ) : null}

      {success ? (
        <p
          role="status"
          className="mt-3 rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200"
        >
          {success}
        </p>
      ) : null}

      {report ? (
        <div className="mt-3 space-y-2 text-xs">
          {report.loaded.length > 0 ? (
            <p className="text-slate-300">
              Style Packs locales cargados:{' '}
              <span className="font-medium text-slate-100">{report.loaded.join(', ')}</span>
            </p>
          ) : null}
          {report.errors.length > 0 ? (
            <div role="alert">
              <p className="font-semibold text-rose-200">Errores de validación</p>
              <ul aria-label="Errores de validación" className="mt-1 list-disc space-y-1 pl-5 text-rose-200">
                {report.errors.map((issue, index) => (
                  <li key={`${index}-${issue}`}>{issue}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {report.warnings.length > 0 ? (
            <div>
              <p className="font-semibold text-amber-200">Advertencias</p>
              <ul aria-label="Advertencias de validación" className="mt-1 list-disc space-y-1 pl-5 text-amber-200">
                {report.warnings.map((issue, index) => (
                  <li key={`${index}-${issue}`}>{issue}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
