import { useState } from 'react';
import { Modal } from '../../components/Modal';
import { useStudio } from '../../state/StudioContext';
import type { Event } from '../../types/event.generated';

export interface EventLogDrawerProps {
  open: boolean;
  onClose: () => void;
}

type EventFilter = 'all' | 'jobs' | 'errors' | 'heartbeat';

const FILTER_OPTIONS: Array<{ value: EventFilter; label: string }> = [
  { value: 'all', label: 'Todos' },
  { value: 'jobs', label: 'Trabajos' },
  { value: 'errors', label: 'Errores' },
  { value: 'heartbeat', label: 'Heartbeat' },
];

function matchesFilter(event: Event, filter: EventFilter): boolean {
  switch (filter) {
    case 'jobs':
      return event.type.startsWith('job.');
    case 'errors':
      return event.type === 'job.failed' || Boolean(event.payload?.error_code);
    case 'heartbeat':
      return event.type === 'engine.heartbeat';
    case 'all':
    default:
      return true;
  }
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
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'error'>('idle');
  const summary = payloadSummary(event);
  const fullJson = JSON.stringify(event, null, 2);

  async function handleCopy() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(fullJson);
        setCopyState('copied');
      } else {
        setCopyState('error');
      }
    } catch {
      setCopyState('error');
    }
  }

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
        <div className="border-t border-slate-800 px-3 py-2">
          <div className="mb-2 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => void handleCopy()}
              aria-label="Copiar JSON"
              className="rounded-md border border-slate-600 px-2 py-0.5 text-[11px] font-medium text-slate-200 hover:bg-slate-800"
            >
              {copyState === 'copied'
                ? 'Copiado'
                : copyState === 'error'
                  ? 'No se pudo copiar'
                  : 'Copiar JSON'}
            </button>
          </div>
          <pre className="overflow-x-auto text-[10px] text-slate-400">{fullJson}</pre>
        </div>
      ) : null}
    </li>
  );
}

export function EventLogDrawer({ open, onClose }: EventLogDrawerProps) {
  const { state } = useStudio();
  const [filter, setFilter] = useState<EventFilter>('all');

  if (!open) return null;

  const events = [...state.events].reverse();
  const filteredEvents = events.filter((event) => matchesFilter(event, filter));

  return (
    <Modal title="Log de eventos" onClose={onClose} maxWidthClass="max-w-3xl">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label
            htmlFor="event-log-filter"
            className="flex items-center gap-2 text-xs text-slate-300"
          >
            Filtrar por tipo de evento
            <select
              id="event-log-filter"
              value={filter}
              onChange={(event) => setFilter(event.target.value as EventFilter)}
              className="rounded-md border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            >
              {FILTER_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <span className="text-xs text-slate-400">
            {filteredEvents.length} de {events.length} eventos
          </span>
        </div>

        {events.length === 0 ? (
          <p className="py-4 text-sm text-slate-400">Aún no hay eventos del motor.</p>
        ) : filteredEvents.length === 0 ? (
          <p className="py-4 text-sm text-slate-400">No hay eventos para este filtro.</p>
        ) : (
          <ul
            className="max-h-[60vh] space-y-1.5 overflow-y-auto"
            aria-label="Lista de eventos"
          >
            {filteredEvents.map((event) => (
              <EventRow key={event.event_id} event={event} />
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}
