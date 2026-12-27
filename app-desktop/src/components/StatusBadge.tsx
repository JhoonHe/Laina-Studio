import type { ReactNode } from 'react';

export type StatusTone = 'neutral' | 'success' | 'warning' | 'danger' | 'info';

const TONE_CLASSES: Record<StatusTone, string> = {
  neutral: 'border-slate-600 bg-slate-800 text-slate-200',
  success: 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200',
  warning: 'border-amber-500/60 bg-amber-500/15 text-amber-200',
  danger: 'border-rose-500/60 bg-rose-500/15 text-rose-200',
  info: 'border-sky-500/60 bg-sky-500/15 text-sky-200',
};

export interface StatusBadgeProps {
  children: ReactNode;
  tone?: StatusTone;
  title?: string;
}

export function StatusBadge({ children, tone = 'neutral', title }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${TONE_CLASSES[tone]}`}
      title={title}
    >
      {children}
    </span>
  );
}

export type ProjectStatus = 'draft' | 'ready' | 'rendering' | 'done' | 'failed';

export const PROJECT_STATUS_META: Record<ProjectStatus, { label: string; tone: StatusTone }> = {
  draft: { label: 'Borrador', tone: 'neutral' },
  ready: { label: 'Listo', tone: 'info' },
  rendering: { label: 'Renderizando', tone: 'warning' },
  done: { label: 'Completado', tone: 'success' },
  failed: { label: 'Fallido', tone: 'danger' },
};
