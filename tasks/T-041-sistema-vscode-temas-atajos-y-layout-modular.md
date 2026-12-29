---
id: T-041
titulo: "Sistema VS Code: temas por tokens CSS (data-theme), atajos de teclado y layout modular"
estado: pendiente
prioridad: baja
creada: 2026-12-28
---

## Objetivo
Adoptar una arquitectura visual y de navegación estilo VS Code para el shell de escritorio sin comprometer el aislamiento de Remotion (#20 y #21 del backlog post-Fase 4):

1. **Temas por tokens CSS (`data-theme`) y atajos de teclado (#20):**
   - Definir variables CSS semánticas en `app-desktop/src/index.css` controladas por `data-theme` (`dark`, `light`, `high-contrast`), con preferencia persistida localmente en `app-desktop/src/state/theme.ts`.
   - Garantizar que las variables, temas y transiciones de la UI **nunca** se filtren ni hereden hacia el contenedor aislado de `StoryboardVideo` / Remotion (`AGENTS.md` regla 4).
   - Implementar un gestor de atajos globales en `app-desktop/src/state/keybindings.ts` (`Ctrl+S` guardar escena, `Space` reproducir/pausar fuera de campos editables, `Ctrl+Shift+P` / `Ctrl+K` paleta de comandos, `Escape` cerrar modales/paleta, cambio rápido entre vistas) con referencia visible de atajos.

2. **Layout modular con Activity Bar, barra de estado y paleta de comandos (#21):**
   - Reorganizar el shell de `App.tsx` en un workbench modular:
     - `ActivityBar.tsx`: barra lateral izquierda para alternar entre Proyectos, Estudio, Diagnóstico y Configuración.
     - `StatusBar.tsx`: barra inferior compacta con estado REST/WS, GPU/VRAM, resumen de la cola de trabajos, selector rápido de tema y acceso directo a logs/diagnóstico.
     - `CommandPalette.tsx`: paleta modal con búsqueda difusa para ejecutar acciones del estudio y cambiar de proyecto, vista o tema mediante teclado.
   - Mantener compatibilidad con los flujos y accesibilidad existentes (`TopBar.tsx` simplificada según convenga).
   - Documentar el sistema de temas y el layout modular en `docs/architecture.md`.

## Dependencias
- `T-033` (modales y cola compacta en el estudio).
- `T-034` (fuente única de estado en proyectos y barra superior).
- `T-035` (pestañas Diagnóstico y Configuración separadas).

## Archivos que puede tocar
- `app-desktop/src/index.css`
- `app-desktop/src/App.tsx`
- `app-desktop/src/App.test.tsx`
- `app-desktop/src/components/TopBar.tsx`
- `app-desktop/src/components/ActivityBar.tsx`
- `app-desktop/src/components/StatusBar.tsx`
- `app-desktop/src/components/CommandPalette.tsx`
- `app-desktop/src/state/theme.ts`
- `app-desktop/src/state/keybindings.ts`
- `app-desktop/src/state/keybindings.test.ts`
- `docs/architecture.md`

## Contrato que debe respetar
- `AGENTS.md`: regla 4 (aislamiento visual estricto de Remotion; sin transiciones/animaciones CSS heredables sobre `StoryboardVideo`) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- El shell soporta `data-theme` (`dark`, `light`, `high-contrast`) mediante tokens CSS semánticos persistidos localmente, sin alterar los colores ni animaciones dentro del Remotion Player.
- Los atajos de teclado definidos funcionan globalmente, respetan campos editables (`input`/`textarea`/`select`) y cuentan con pruebas unitarias en `keybindings.test.ts`.
- `ActivityBar`, `StatusBar` y `CommandPalette` se integran limpiamente en `App.tsx`, permitiendo navegar y ejecutar acciones desde teclado y ratón.
- `npm run typecheck`, `npm test -- --run` y `npm run build` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run
npm run build
```
