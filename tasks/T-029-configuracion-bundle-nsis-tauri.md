---
id: T-029
titulo: Configuración de bundle NSIS y tauri.bundle.conf.json
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Configurar el empaquetado de distribución Windows NSIS (`.exe`) de Tauri v2 de forma minimalista sin romper `npm run tauri dev` ni `cargo test`, y reflejar el diseño de Fase 4 en `docs/architecture.md`:

1. **Actualizar `app-desktop/src-tauri/tauri.conf.json`:**
   - Cambiar `bundle.targets` a `["nsis"]` (instalador `.exe` nativo de Windows; evita los límites de WiX/MSI con miles de archivos de `node_modules`).
   - Añadir `bundle.windows.nsis` con `"installMode": "currentUser"` (instala en `%LOCALAPPDATA%\Laina Studio` sin UAC y mantiene consistencia con `%LOCALAPPDATA%\LainaStudio\desktop-settings.json`) y `"languages": ["Spanish", "English"]`.
   - No exigir `resources/` en `tauri.conf.json` base para que `tauri dev` y `cargo test` sigan pasando sin ejecutar antes PyInstaller.
2. **Crear `app-desktop/src-tauri/tauri.bundle.conf.json`:**
   - Declarar únicamente el overlay de producción:
     ```json
     {
       "bundle": {
         "resources": {
           "resources/engine": "engine",
           "resources/render": "render",
           "resources/presets": "presets",
           "resources/node": "node"
         }
       }
     }
     ```
3. **Actualizar `docs/architecture.md` (Regla 7 de `AGENTS.md`):**
   - Documentar en §7 y §8 las variables `LAINA_RESOURCES_DIR`, `LAINA_NODE_BIN`, `LAINA_REMOTION_BROWSER_BIN`, el flag `--whisper-worker` en modo frozen y la estrategia de empaquetado NSIS (`currentUser`) con `tauri.bundle.conf.json`.

## Dependencias
- `T-027`, `T-028`.

## Archivos que puede tocar
- `app-desktop/src-tauri/tauri.conf.json`
- `app-desktop/src-tauri/tauri.bundle.conf.json`
- `docs/architecture.md`

## Contrato que debe respetar
- Esquema oficial de Tauri v2 (`app-desktop/node_modules/@tauri-apps/cli/config.schema.json`).
- `AGENTS.md` (Regla 7: todo ajuste de diseño queda reflejado en `docs/architecture.md`).
- Sin cambios de UI ni nuevas funciones.

## Criterios de aceptación
- `tauri.conf.json` y `tauri.bundle.conf.json` son JSON válidos y conformes al esquema Tauri v2.
- `cargo check` y `cargo test` en `app-desktop/src-tauri` pasan incluso sin `app-desktop/src-tauri/resources/` poblado.
- `docs/architecture.md` documenta las nuevas variables y el empaquetado NSIS de Fase 4.

## Comando de verificación
```powershell
cd app-desktop\src-tauri
cargo test -- --nocapture
```
