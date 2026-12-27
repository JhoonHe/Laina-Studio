---
id: T-018
titulo: Scaffold de app-desktop con Tauri v2, React 19, Vite y Tailwind
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Crear la estructura base de la aplicación de escritorio en `app-desktop/` combinando **Tauri v2 (Rust)**, **React 19.3.1**, **TypeScript 5.9.3**, **Vite**, **Tailwind CSS v4** (`@tailwindcss/vite`), **`remotion` 4.0.551** y **`@remotion/player` 4.0.551** (versiones exactas sin `^`, alineadas con `render/package.json`), más entorno de pruebas con **Vitest**, **Testing Library** y **jsdom**.

Configurar `app-desktop/vite.config.ts` para:
- Puerto `1420` con `strictPort: true` (alineado con `tauri.conf.json` `build.devUrl: "http://localhost:1420"`).
- `publicDir: path.resolve(__dirname, '../render/public')` para servir `/fonts/*.woff2` localmente en desarrollo y copiarlas a `dist/fonts/` en build sin duplicar archivos binarios.
- `server.fs.allow: [path.resolve(__dirname, '..')]` para importar `../render/src/remotion/` y `../presets/voices.json`.
- `resolve.dedupe: ['react', 'react-dom', 'remotion']` para evitar múltiples instancias de React/Remotion.

Ejecutar `.\scripts\codegen.ps1` para generar `app-desktop/src/types/*.generated.ts`, crear una prueba smoke en `app-desktop/src/App.test.tsx` y confirmar compilación base del crate Rust en `app-desktop/src-tauri/` (`cargo check`).

## Dependencias
- `T-017`.

## Archivos que puede tocar
- `app-desktop/package.json`
- `app-desktop/package-lock.json`
- `app-desktop/tsconfig.json`
- `app-desktop/vite.config.ts`
- `app-desktop/vitest.config.ts`
- `app-desktop/index.html`
- `app-desktop/src/main.tsx`
- `app-desktop/src/App.tsx`
- `app-desktop/src/index.css`
- `app-desktop/src/test/setup.ts`
- `app-desktop/src/App.test.tsx`
- `app-desktop/src/types/**` (generados vía `scripts/codegen.ps1`)
- `app-desktop/src-tauri/Cargo.toml`
- `app-desktop/src-tauri/Cargo.lock`
- `app-desktop/src-tauri/build.rs`
- `app-desktop/src-tauri/tauri.conf.json`
- `app-desktop/src-tauri/capabilities/default.json`
- `app-desktop/src-tauri/src/lib.rs`
- `app-desktop/src-tauri/src/main.rs`
- `app-desktop/src-tauri/icons/**`

## Contrato que debe respetar
- `contracts/` y `scripts/codegen.ps1` (prohibido editar tipos `.generated.ts` a mano).
- Versiones exactas de `react`, `react-dom`, `remotion` y `@remotion/player` iguales a `render/package.json` (`19.3.1` y `4.0.551`).
- `AGENTS.md` (cero rutas fijas, fuentes locales sin descargas externas).
- `docs/phase-3-architecture.md` §4 y §5.1–§5.2.

## Criterios de aceptación
- `app-desktop/src/types/` contiene los 4 archivos `.generated.ts` recién generados por `scripts/codegen.ps1`.
- `npm run typecheck`, `npm test -- --run` (prueba smoke `App.test.tsx`) y `npm run build` terminan sin errores.
- `dist/fonts/` incluye las fuentes locales copiadas desde `render/public/fonts/`.
- `cargo check` en `app-desktop/src-tauri/` compila sin errores.

## Comando de verificación
```powershell
.\scripts\codegen.ps1
cd app-desktop
npm run typecheck
npm test -- --run
npm run build
cd src-tauri
cargo check
```
