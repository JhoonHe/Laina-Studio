export interface ErrorBannerProps {
  message: string;
  details?: string | null;
  title?: string;
  onDismiss?: () => void;
}

export function ErrorBanner({
  message,
  details,
  title = 'Error',
  onDismiss,
}: ErrorBannerProps) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-lg border border-rose-500/50 bg-rose-950/60 px-4 py-3 text-sm text-rose-100"
    >
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5 break-words">{message}</p>
        {details ? (
          <p className="mt-1 break-words text-xs text-rose-200/80">{details}</p>
        ) : null}
      </div>
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded px-2 py-0.5 text-xs font-medium text-rose-100 hover:bg-rose-500/20"
          aria-label="Cerrar aviso de error"
        >
          Cerrar
        </button>
      ) : null}
    </div>
  );
}
