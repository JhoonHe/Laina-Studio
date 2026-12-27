import { isApiClientError } from '../../api/errors';

export interface EditorErrorInfo {
  title: string;
  message: string;
  details: string | null;
}

/** Traduce errores REST a información legible para el editor. */
export function describeApiError(error: unknown, fallbackTitle: string): EditorErrorInfo {
  if (isApiClientError(error)) {
    if (error.status === 422 && error.code === 'CATALOG_VALIDATION_ERROR') {
      return {
        title: 'CATALOG_VALIDATION_ERROR',
        message: `HTTP 422 · ${
          error.message ||
          'La composición visual no es válida según el catálogo de assets activo.'
        }`,
        details: error.details,
      };
    }
    return {
      title: `${fallbackTitle} (${error.code})`,
      message: error.message,
      details: error.details,
    };
  }
  return {
    title: fallbackTitle,
    message: error instanceof Error ? error.message : String(error),
    details: null,
  };
}

export function isCatalogValidationError(error: unknown): boolean {
  return (
    isApiClientError(error) &&
    error.status === 422 &&
    error.code === 'CATALOG_VALIDATION_ERROR'
  );
}
