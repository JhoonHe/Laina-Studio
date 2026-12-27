import type { Scene } from '../../types/storyboard.generated';

/**
 * Cálculo de fotogramas compartido entre la vista previa (Remotion Player) y
 * el render headless. Mantiene la misma fórmula exacta que
 * `render/src/remotion/templates/StoryboardVideo.tsx` y
 * `render/src/cli/render-video.ts`:
 *
 *   sceneDurationInFrames = Math.max(1, Math.round(scene.durationSec * fps))
 *
 * La duración total de la composición es la suma exacta de esos fotogramas
 * redondeados por escena (nunca el redondeo de la suma de segundos), evitando
 * recortes o desalineaciones de 1 fotograma entre vista previa y render.
 */

/** FPS por defecto cuando el storyboard aún no lo define. */
export const FALLBACK_FPS = 30;

/** Duración en fotogramas de una escena, con el mismo redondeo que el render. */
export function sceneDurationInFrames(durationSec: number, fps: number): number {
  return Math.max(1, Math.round(durationSec * fps));
}

/** Tramo de fotogramas que ocupa una escena dentro de la línea de tiempo. */
export interface SceneFrameSpan {
  sceneId: string;
  from: number;
  durationInFrames: number;
}

/**
 * Calcula el instante inicial (`from`) y la duración en fotogramas de cada
 * escena, en orden, acumulando el cursor exactamente como `StoryboardVideo`.
 */
export function buildSceneFrameSpans(scenes: Scene[], fps: number): SceneFrameSpan[] {
  const spans: SceneFrameSpan[] = [];
  let from = 0;
  for (const scene of scenes) {
    const durationInFrames = sceneDurationInFrames(scene.durationSec, fps);
    spans.push({ sceneId: scene.id, from, durationInFrames });
    from += durationInFrames;
  }
  return spans;
}

/** Duración total de la composición en fotogramas (suma exacta por escena). */
export function totalDurationInFrames(scenes: Scene[], fps: number): number {
  return scenes.reduce(
    (total, scene) => total + sceneDurationInFrames(scene.durationSec, fps),
    0,
  );
}

/** Fotograma inicial de una escena concreta (0 si no existe o no se encuentra). */
export function sceneStartFrame(scenes: Scene[], sceneId: string, fps: number): number {
  const span = buildSceneFrameSpans(scenes, fps).find(
    (candidate) => candidate.sceneId === sceneId,
  );
  return span?.from ?? 0;
}
