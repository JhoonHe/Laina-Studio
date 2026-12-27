import type { CaptionWord } from '../../types/storyboard.generated';

export interface CaptionsViewerProps {
  captions?: CaptionWord[] | null;
}

/** Visor de solo lectura de subtítulos alineados palabra por palabra. */
export function CaptionsViewer({ captions }: CaptionsViewerProps) {
  const words = captions ?? [];

  if (words.length === 0) {
    return (
      <p className="text-xs text-slate-400">
        Sin subtítulos disponibles para esta escena. Transcribe la voz para generarlos.
      </p>
    );
  }

  return (
    <ol
      aria-label="Subtítulos palabra por palabra"
      className="max-h-56 space-y-1 overflow-y-auto rounded-md border border-slate-800 bg-slate-950/50 p-2 text-xs"
    >
      {words.map((word, index) => (
        <li
          key={`${word.word}-${index}`}
          className="flex flex-wrap items-baseline justify-between gap-2 border-b border-slate-800/70 px-1 py-1 last:border-b-0"
        >
          <span className="font-medium text-slate-100">{word.word}</span>
          <span className="text-slate-400">
            {word.startSec.toFixed(2)} s – {word.endSec.toFixed(2)} s
          </span>
          {typeof word.confidence === 'number' ? (
            <span className="text-slate-500">confianza {word.confidence.toFixed(2)}</span>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
