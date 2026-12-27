/**
 * Error tipado producido por el cliente REST al recibir una respuesta no 2xx.
 * Traduce el esquema `ErrorResponse` de `contracts/openapi.yaml` a una clase
 * con `status`, `code`, `message` y `details`.
 */
export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: string | null;

  constructor(
    status: number,
    code: string,
    message: string,
    details: string | null = null,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.details = details;
    Object.setPrototypeOf(this, ApiClientError.prototype);
  }
}

export function isApiClientError(error: unknown): error is ApiClientError {
  return error instanceof ApiClientError;
}
