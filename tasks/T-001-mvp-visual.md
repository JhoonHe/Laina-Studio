---
id: T-001
titulo: MVP visual en Remotion con dos Style Packs
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Crear el entorno `render/` (Node + Remotion v4) y construir una escena demo vertical `1080x1920` a `30 fps` reutilizable por vista previa y render final, con los dos Style Packs (`editorial` y `neobrutalism`) compartiendo exactamente los mismos nombres de token, un personaje SVG parametrizable (`angle`: `front` | `side` | `3/4`, `color` por token, `expression`, `pose`), al menos 2 props SVG, 1 tarjeta gráfica, 1 plantilla con subtítulos dinámicos palabra por palabra y `catalog.json`. Toda animación debe depender únicamente de `useCurrentFrame()`, sin animaciones ni transiciones CSS y usando solo fuentes/texturas locales.

## Archivos que puede tocar
- `render/package.json`
- `render/tsconfig.json`
- `render/remotion.config.ts`
- `render/src/remotion/styles/tokens.ts`
- `render/src/remotion/styles/editorial.ts`
- `render/src/remotion/styles/neobrutalism.ts`
- `render/src/remotion/assets/characters/**`
- `render/src/remotion/assets/props/**`
- `render/src/remotion/assets/cards/**`
- `render/src/remotion/templates/**`
- `render/src/remotion/catalog.json`
- `render/src/remotion/Root.tsx`
- `render/src/index.ts`
- `render/public/fonts/**`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`stylePack`, `template`, `character`, `angle`, `expression`, `pose`, `props`, `card`, `captions`, `resolution` 1080×1920, `fps` 30/60).
- Ningún color fijo (`#hex` o `rgb()`) dentro de assets o plantillas: únicamente tokens del Style Pack activo.
- Sin animaciones ni transiciones CSS (`transition`, `@keyframes`, `animation`); todo animado con `useCurrentFrame()`.
- Sin cargas de red al renderizar (fuentes y texturas locales).
- `catalog.json` registra todos los IDs de Style Packs, plantillas, personajes, ángulos, poses, expresiones, props y tarjetas existentes.

## Comando de verificación
```powershell
cd render
npm run typecheck
npx remotion browser ensure
npx remotion still src/index.ts DemoEditorial out/demo-editorial.png --frame=45
npx remotion still src/index.ts DemoNeobrutalism out/demo-neobrutalism.png --frame=45
```
Verificar visualmente que ambos PNG (`1080x1920`) muestran correctamente personaje, props, tarjeta, subtítulo activo y paleta correspondiente.
