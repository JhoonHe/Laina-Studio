import { useState } from 'react';
import { useStudio } from '../../state/StudioContext';
import type { Event } from '../../types/event.generated';

export interface EventLogDrawerProps {
  open: boolean;
  onClose: () => void;
}

function formatTime(timestamp: string): string {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return timestamp;
  return date.toLocaleTimeString();
}

function payloadSummary(event: Event): string | null {
  if (!event.payload) return null;
  const parts: string[] = [];
  if (typeof event.payload.frame === 'number') parts.push(`frame=${event.payload.frame}`);
  if (typeof event.payload.total_frames === 'number')
    parts.push(`total=${event.payload.total_frames}`);
  if (event.payload.fallback_profile) parts.push(`fallback=${event.payload.fallback_profile}`);
  if (event.payload.error_code) parts.push(`error=${event.payload.error_code}`);
  if (event.payload.output_video_path) parts.push(`output=${event.payload.output_video_path}`);
  return parts.length > 0 ? parts.join(' · ') : null;
}

function EventRow({ event }: { event: Event }) {
  const [expanded, setExpanded] = useState(false);
  const summary = payloadSummary(event);

  return (
    <li className="rounded-md border border-slate-800 bg-slate-950/60">
      <button
        type="button"
        onClick={() => setExpanded((previous) => !previous)}
        aria-expanded={expanded}
        className="w-full px-3 py-2 text-left"
      >
        <span className="flex flex-wrap items-center gap-2">
          <code className="text-xs text-sky-300">{event.type}</code>
          <span className="text-xs text-slate-500">#{event.seq}</span>
          <span className="ml-auto text-xs text-slate-500">{formatTime(event.timestamp)}</span>
        </span>
        <span className="mt-1 block text-xs text-slate-300">{event.message}</span>
        {summary ? <span className="mt-1 block text-xs text-slate-500">{summary}</span> : null}
      </button>
      {expanded ? (
        <pre className="overflow-x-auto border-t border-slate-800 px-3 py-2 text-[10px] text-slate-400">
          {JSON.stringify(event, null, 2)}
        </pre>
      ) : null}
    </li>
  );
}

export function EventLogDrawer({ open, onClose }: EventLogDrawerProps) {
  const { state } = useStudio();
  const events = [...state.events].reverse();

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/60" role="presentation" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Log de eventos"
        onClick={(event) => event.stopPropagation()}
        className="flex h-full w-full max-w-md flex-col border-l border-slate-700 bg-slate-900 shadow-xl"
      >
        <header className="flex items-center justify-between border-b border-slate-700 px-4 py-3">
          <h2 className="text-base font-semibold text-white">Log de eventos</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded px-2 py-1 text-xs font-medium text-slate-300 hover:bg-slate-800"
          >
            Cerrar
          </button>
        </header>

        {events.length === 0 ? (
          <p className="px-4 py-6 text-sm text-slate-400">Aún no hay eventos del motor.</p>
        ) : (
          <ul className="flex-1 space-y-1.5 overflow-y-auto px-3 py-3" aria-label="Lista de eventos">
            {events.map((event) => (
              <EventRow key={event.event_id} event={event} />
            ))}
          </ul>
        )}
      </aside>
    </div>
  );
}
