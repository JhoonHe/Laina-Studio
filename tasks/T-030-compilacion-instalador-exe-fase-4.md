---
id: T-030
titulo: Compilación de prueba del instalador Windows .exe (NSIS)
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Ejecutar la compilación completa de producción de Laina Studio para Windows y validar que el instalador `.exe` (NSIS) se genera correctamente con todos los recursos empaquetados:

1. Ejecutar `scripts/stage-bundle-resources.ps1` para generar el staging limpio en `app-desktop/src-tauri/resources/`.
2. Compilar el instalador desde `app-desktop/` con:
   `npm run tauri build -- --config src-tauri/tauri.bundle.conf.json`
3. Verificar la generación del artefacto `app-desktop\src-tauri\target\release\bundle\nsis\Laina Studio_0.1.0_x64-setup.exe`.
4. Medir y registrar (para el informe de `T-031`):
   - Tamaño del instalador `.exe` (MB).
   - Desglose de tamaño por carpeta en `app-desktop/src-tauri/resources/` (`engine/`, `render/`, `node/`, `presets/`).
5. Corregir cualquier error de compilación de frontend (`vite build`), Rust (`cargo build --release`) o bundler NSIS que aparezca durante el build, sin tocar diseño de UI.

## Dependencias
- `T-028`, `T-029`.

## Archivos que puede tocar
- `scripts/stage-bundle-resources.ps1` (solo si el build detecta ajustes necesarios)
- `engine/laina-engine.spec` (solo si faltan datos/hidden-imports en el build)
- `app-desktop/src-tauri/tauri.conf.json`
- `app-desktop/src-tauri/tauri.bundle.conf.json`

## Contrato que debe respetar
- `AGENTS.md` (sin rutas absolutas fijas, sin cambios de UI ni alcance de Fase 5).

## Criterios de aceptación
- `npm run tauri build -- --config src-tauri/tauri.bundle.conf.json` finaliza con código `0`.
- Existe `app-desktop\src-tauri\target\release\bundle\nsis\Laina Studio_0.1.0_x64-setup.exe` con tamaño medido.
- `npm run typecheck`, `npm test -- --run` y `cargo test` siguen pasando en verde.

## Comando de verificación
```powershell
pwsh -ExecutionPolicy Bypass -File .\scripts\stage-bundle-resources.ps1
cd app-desktop
npm run tauri build -- --config src-tauri/tauri.bundle.conf.json
Get-Item ".\src-tauri\target\release\bundle\nsis\*setup.exe" | Select-Object Name, Length
```
