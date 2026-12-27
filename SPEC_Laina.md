# SPEC: Laina Studio — Estudio local de videos verticales

## 0. Instrucciones para agy (arquitecto)
- Tu rol: arquitectura, contratos y tareas en Markdown. La implementación la hace OpenCode Go.
- No escribas código de producto todavía.
- Antes de fijar versiones o nombres de API, verifícalos en la documentación oficial.
- Si algo de este documento no es viable, repórtalo con una alternativa concreta antes de cerrar.
- Primera entrega, en la carpeta raíz `laina-studio/`:
  - `AGENTS.md` (máx. 1 página).
  - `contracts/`: `storyboard.schema.json`, `job.schema.json`, `event.schema.json`, `openapi.yaml`.
  - `docs/architecture.md`.
  - `project.md` y `tasks/`, solo fases 0 y 1 (formato MarkBoard).

## 1. Producto
**Laina Studio** es una app de escritorio para Windows (`.exe`) que convierte un tema en un video 1080x1920 a 30 fps (60 opcional).
- Punto de partida: español, 30 a 60 s, un solo estilo visual.
- Flujo: tema → guion y escenas (editable) → voz → composición visual → subtítulos → vista previa → MP4.
- Fuera del MVP: publicación en TikTok, n8n, generación de imágenes o video con IA, varios usuarios.

## 2. Hardware
RTX 3060 Ti, 8 GB VRAM. Solo una tarea pesada de GPU a la vez.

## 3. Stack
| Capa | Tecnología |
|---|---|
| Escritorio | Tauri v2 (Rust) |
| Interfaz | React + TypeScript + Vite + Tailwind |
| Vista previa | Remotion Player |
| Backend | Python 3.11 + FastAPI + Pydantic v2, gestionado con uv |
| Datos | SQLite (WAL) + SQLAlchemy 2 + Alembic |
| Guion | Gemini Flash con salida estructurada |
| Visuales | HTML, CSS y SVG como componentes React en Remotion |
| Voz | Kokoro local; edge-tts como proveedor opcional en línea |
| Subtítulos | faster-whisper (CUDA) |
| Composición | Remotion (proceso Node) |
| Audio y codificación | FFmpeg (`h264_nvenc`) |

## 4. Estructura
```
laina-studio/
  project.md     ficha del proyecto para MarkBoard
  tasks/         tareas atómicas T-XXX-*.md para MarkBoard
  app-desktop/   Tauri + React
  engine/        api/  core/  providers/  workers/  db/
  render/        Node; src/remotion/ (ver sección 13)
  contracts/     JSON Schema y OpenAPI
  presets/       voces y ajustes
  docs/          arquitectura, decisiones
```

## 5. Rutas y secretos
- Datos del usuario (`workspace/`, SQLite, logs): `%LOCALAPPDATA%` o ruta elegida, nunca dentro de la instalación.
- Modelos de voz y transcripción y cachés de descarga (`HF_HOME`, etc.): configurables. En este equipo, en el disco `D:`.
- Ninguna ruta ni clave fija en el código. Claves en variables de entorno o en el almacén de credenciales de Windows.

## 6. Reglas de arquitectura
1. `core/` no importa proveedores concretos. Interfaces: `ScriptProvider`, `TTSProvider`, `Transcriber`, `Renderer`.
2. `contracts/` es la única fuente de verdad. Los tipos de TypeScript y Python se generan desde ahí. Todo esquema de datos lleva `schema_version`.
3. La cola vive en SQLite y sobrevive a un cierre de la app.
4. Cada paso es repetible y guarda su resultado. Regenerar una escena no rehace el video entero.
5. La interfaz solo habla con la API: REST para órdenes y WebSocket para progreso.
6. Sin cambios de arquitectura sin actualizar `docs/`.

## 7. Contratos
- `storyboard.schema.json`: tema, estilo y escenas (locución, texto en pantalla, duración y composición: `stylePack`, `template`, `character`, `expression`, `pose`, `props`, `card`).
- `job.schema.json`: estados `pending`, `running`, `done`, `failed`, `cancelled`; fase actual; reintento ante OOM.
- `event.schema.json`: progreso en tiempo real por WebSocket.
- `openapi.yaml`: `/health`, `/shutdown`, proyectos, escenas y cola de trabajos, incluida la autenticación por token.

## 8. Procesos
- Rust lanza el motor dentro de un Job Object con `KILL_ON_JOB_CLOSE`.
- Puerto dinámico en `127.0.0.1` y token por sesión.
- `/health` al arrancar; `/shutdown` y luego cierre forzado al salir.
- PyInstaller en modo `onedir`. Node y el navegador sin ventana de Remotion se distribuyen junto a la app.
- Los modelos de voz y transcripción se descargan aparte: la app comprueba su ruta y que carguen.

## 9. VRAM
- Por fases: voz → transcripción → render.
- Kokoro en CPU al principio.
- Whisper en un subproceso que termina al acabar. Inicio: `large-v3-turbo`, `int8_float16`.
- Ante OOM: liberar, reintentar una vez con un perfil más ligero y, si falla, marcar `failed` con un mensaje claro.

## 10. Fases y criterios de aceptación
| Fase | Entrega | Se aprueba cuando |
|---|---|---|
| 0. Pruebas | MVP visual (T-001) y voz en español de Kokoro | La escena demo se ve bien en los 2 estilos y hay voz elegida |
| 1. Motor sin interfaz | Un comando genera un MP4 | 30 s de video completo, sin OOM, 3 veces seguidas |
| 2. API y cola | FastAPI, SQLite, progreso | Un trabajo se retoma tras reiniciar |
| 3. Interfaz | Editor de guion y escenas, vista previa, render | El flujo completo funciona desde la app |
| 4. Empaquetado | Instalador `.exe` | Funciona en un Windows limpio con sus dependencias, sin procesos huérfanos; tamaño medido |
| 5. Extensiones | n8n, publicación, más proveedores | Se define aparte |

## 11. Tareas
- Una tarea atómica por archivo, corta, con: **Objetivo**, **Archivos que puede tocar**, **Contrato que debe respetar** y **Comando de verificación**.
- Formato MarkBoard: `project.md` en la raíz del proyecto y tareas en `tasks/T-XXX-*.md`, con este frontmatter YAML:
```yaml
---
id: T-001
title: Título corto
status: pendiente      # pendiente | en_curso | en_revision | hecha
priority: media        # baja | media | alta
created: 2026-12-26
---
```

## 12. Por verificar antes de cerrar
- Licencia de cada modelo, voz y librería (Remotion es gratis hasta 3 personas).
- Calidad del español de Kokoro.
- Requisitos de la API de publicación de TikTok (fase 5).

## 13. Sistema visual
Todo lo visual (1080x1920) es HTML, CSS y SVG reutilizable, organizado como prefabs de videojuego. Vive en `render/src/remotion/` y lo importan tanto el render como la vista previa.
```
render/src/remotion/
  styles/       editorial.ts, neobrutalism.ts
  assets/       characters/  props/  cards/
  templates/    escenas que ensamblan personaje, props, tarjetas y subtítulos
  catalog.json
```
- **Style Packs:** mismos nombres de token en todos (paleta, bordes, sombras, tipografía, textura).
  - `editorial` (02): crema y coral, sombras suaves, divulgación moderna.
  - `neobrutalism` (04): amarillo y azul eléctrico, bordes negros de 4px, sombras duras de 6px.
- **Assets:** variantes por `props` (`angle`: `front` | `side` | `3/4`, `color`, `variant`, `expression`). `color` es el nombre de un token del Style Pack activo, nunca un valor fijo.
- **Catálogo:** registra assets, plantillas, ángulos, poses, expresiones y variantes existentes. Gemini solo elige de ahí; el motor valida el guion contra el catálogo y rechaza lo que no exista.
- **Subtítulos:** dinámicos, palabra por palabra.
- **Animación:** solo en función del fotograma (`useCurrentFrame`). Sin animaciones ni transiciones CSS, porque el render puede parpadear o no coincidir con la vista previa.
- **Fuentes y texturas:** archivos locales, sin cargas de internet al renderizar.
