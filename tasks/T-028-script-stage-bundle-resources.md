---
id: T-028
titulo: Script scripts/stage-bundle-resources.ps1 para recursos del bundle
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Crear el script reproducible e idempotente `scripts/stage-bundle-resources.ps1` que ensambla en `app-desktop/src-tauri/resources/` todas las dependencias de runtime necesarias para el instalador Windows `.exe`:

1. **Limpieza y creación de staging:** recrear limpiamente `app-desktop/src-tauri/resources/` (sin tocar el código fuente del repo).
2. **`resources/engine/`:** ejecutar `uv run pyinstaller --noconfirm --clean laina-engine.spec` en `engine/` y copiar la salida `onedir` (`laina-engine.exe` + `_internal/`) a `resources/engine/`.
3. **`resources/presets/`:** copiar `presets/` (`voices.json` y ajustes por defecto).
4. **`resources/node/`:** localizar `node.exe` (v24 x64 o parámetro opcional `-NodeExe`) y copiarlo a `resources/node/node.exe`.
5. **`resources/render/`:**
   - Copiar `render/package.json`, `render/package-lock.json` (si existe), `render/src/` y `render/public/` (fuentes locales).
   - Instalar dependencias de producción (`npm ci --omit=dev` o `npm install --omit=dev`) dentro de `resources/render/` para incluir `@remotion/compositor-win32-x64-msvc/ffmpeg.exe`.
   - Ejecutar `npx remotion browser ensure` dentro de `resources/render/` para predescargar `chrome-headless-shell` en `resources/render/node_modules/.remotion/chrome-headless-shell/`.
6. **Validación al final del script:** verificar explícitamente que existan `laina-engine.exe`, `presets/voices.json`, `node/node.exe`, `render/src/remotion/catalog.json`, `render/node_modules/@remotion/compositor-*/ffmpeg.exe` y `render/node_modules/.remotion/chrome-headless-shell/**/chrome-headless-shell.exe` (fallar con código != 0 si falta cualquiera).
7. **`.gitignore`:** añadir `app-desktop/src-tauri/resources/`, `engine/build/` y `engine/dist/` para nunca versionar artefactos de staging ni PyInstaller.

## Dependencias
- `T-026`.

## Archivos que puede tocar
- `scripts/stage-bundle-resources.ps1`
- `.gitignore`

## Contrato que debe respetar
- `AGENTS.md` (Regla 2: cero rutas absolutas fijas; Regla 4: fuentes y texturas locales sin red).
- Los modelos pesados (`D:\LainaModels`) **no** se copian al bundle.

## Criterios de aceptación
- `pwsh -ExecutionPolicy Bypass -File .\scripts\stage-bundle-resources.ps1` termina con código `0` y es idempotente al re-ejecutarse.
- El árbol `app-desktop/src-tauri/resources/` contiene exactamente `engine/`, `render/`, `presets/` y `node/` con todos los binarios verificados.
- `git status` no muestra archivos untracked del staging ni de PyInstaller gracias a `.gitignore`.

## Comando de verificación
```powershell
pwsh -ExecutionPolicy Bypass -File .\scripts\stage-bundle-resources.ps1
git status --short
```
