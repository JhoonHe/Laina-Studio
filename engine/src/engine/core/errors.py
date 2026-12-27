"""Excepciones de dominio del motor.

Viven en ``engine/core/`` y no dependen de ningún proveedor concreto. Los
proveedores y la capa ``api/`` las capturan para traducirlas a códigos de error
legibles por máquina (ver ``contracts/job.schema.json``, ``JobError``).
"""

from __future__ import annotations

from collections.abc import Iterable


class LainaError(Exception):
    """Excepción base de dominio con un código de error legible por máquina."""

    code: str = "ENGINE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code if code is not None else self.code
        self.details = details

    def __str__(self) -> str:
        return self.message


class CatalogValidationError(LainaError):
    """El storyboard (o una escena) referencia assets o tokens ajenos al catálogo.

    ``issues`` recopila todos los problemas encontrados para poder mostrarlos de
    una sola vez en lugar de fallar con el primero.
    """

    code = "CATALOG_VALIDATION_ERROR"

    def __init__(self, issues: Iterable[str]) -> None:
        self.issues = list(issues)
        message = "Storyboard inválido contra el catálogo: " + "; ".join(self.issues)
        super().__init__(message)


__all__ = ["CatalogValidationError", "LainaError"]
