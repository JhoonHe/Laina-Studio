---
titulo: Laina Studio
descripcion: Estudio local de videos verticales (1080x1920) para Windows con visuales HTML/CSS/SVG en Remotion.
estado: activo
creada: 2026-12-26
---

# Laina Studio

Aplicación de escritorio para **Windows (`.exe`)** que convierte un tema en un video vertical **1080×1920 a 30 fps** (60 fps opcional), en español y de 30 a 60 segundos.

- **Flujo MVP:** tema → guion y escenas (editable) → voz → composición visual → subtítulos → vista previa → MP4.
- **Apartado visual:** todo el contenido visual es **HTML, CSS y SVG reutilizable** en Remotion (`render/src/remotion/`), sin ComfyUI ni generación de imágenes/video con IA.
- **Hardware de referencia:** RTX 3060 Ti (8 GB VRAM). Una sola tarea pesada de GPU a la vez.
- **Fuera del MVP:** publicación en TikTok, n8n, generación de imágenes o video con IA, varios usuarios.

## Documentación y artefactos clave

- Guía operativa para agentes: [`AGENTS.md`](./AGENTS.md)
- Arquitectura y auditoría técnica: [`docs/architecture.md`](./docs/architecture.md)
- Informe de cierre de Fase 3: [`docs/phase-3-report.md`](./docs/phase-3-report.md)
- Informe de Fase 4 (en revisión): [`docs/phase-4-report.md`](./docs/phase-4-report.md)
- Contratos (única fuente de verdad): [`contracts/`](./contracts/)
  - `storyboard.schema.json`
  - `job.schema.json`
  - `event.schema.json`
  - `openapi.yaml`
- Tareas atómicas (MarkBoard): [`tasks/`](./tasks/)

## Fases y criterios de aceptación

| Fase | Entrega | Criterio de aprobación | Tareas en `tasks/` |
| --- | --- | --- | --- |
| 0. Pruebas | MVP visual (`T-001`) y voz en español de Kokoro (`T-002`) | La escena demo se ve bien en los 2 estilos (`editorial` y `neobrutalism`) y hay voz elegida | `T-001` – `T-002` |
| 1. Motor sin interfaz | Un comando genera un MP4 | 30 s de video completo, sin OOM, 3 veces seguidas | `T-003` – `T-009` |
| 2. API y cola | FastAPI, SQLite (WAL), progreso WebSocket | Un trabajo se retoma tras reiniciar | `T-010` – `T-016` |
| 3. Interfaz | Editor de guion y escenas, vista previa, render | El flujo completo funciona desde la app | `T-017` – `T-024` (cerrada; ver [`docs/phase-3-report.md`](./docs/phase-3-report.md)) |
| 4. Empaquetado | Instalador `.exe` | Funciona en un Windows limpio con sus dependencias, sin procesos huérfanos; tamaño medido | `T-025` – `T-031` (en revisión; E2E bloqueado por latencia de Gemini; ver [`docs/phase-4-report.md`](./docs/phase-4-report.md)) |
| 5. Extensiones | n8n, publicación, más proveedores | Se define aparte | Fuera del alcance inicial |

> **Nota:** `tasks/` contiene las tareas atómicas de las **Fases 0–4** (`T-001` a `T-031`). Las tareas de la Fase 5 se definirán al iniciar esa fase.
