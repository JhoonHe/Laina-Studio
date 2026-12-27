import { describe, expect, it } from 'vitest';
import type { Scene } from '../../types/storyboard.generated';
import {
  buildSceneFrameSpans,
  sceneDurationInFrames,
  sceneStartFrame,
  totalDurationInFrames,
} from './frameTimeline';

function scene(id: string, order: number, durationSec: number): Scene {
  return {
    id,
    order,
    narration: '',
    onScreenText: '',
    durationSec,
    actualDurationSec: null,
    composition: {
      stylePack: 'editorial',
      template: 'vertical-explainer',
      character: null,
      angle: null,
      expression: null,
      pose: null,
      characterVariant: null,
      characterColorToken: null,
      props: [],
      card: null,
    },
    audio: null,
    captions: [],
  };
}

describe('frameTimeline — sincronía exacta de fotogramas', () => {
  it('redondea cada escena con Math.max(1, Math.round(durationSec * fps))', () => {
    expect(sceneDurationInFrames(5, 30)).toBe(150);
    expect(sceneDurationInFrames(0.5, 30)).toBe(15);
    expect(sceneDurationInFrames(0.01, 30)).toBe(1); // Math.max(1, ...)
    expect(sceneDurationInFrames(5.5, 30)).toBe(165);
    expect(sceneDurationInFrames(2, 60)).toBe(120);
  });

  it('acumula los tramos en orden sin solaparse', () => {
    const scenes = [scene('a', 0, 2), scene('b', 1, 3), scene('c', 2, 1)];
    expect(buildSceneFrameSpans(scenes, 30)).toEqual([
      { sceneId: 'a', from: 0, durationInFrames: 60 },
      { sceneId: 'b', from: 60, durationInFrames: 90 },
      { sceneId: 'c', from: 150, durationInFrames: 30 },
    ]);
  });

  it('la duración total es la suma exacta de los fotogramas redondeados', () => {
    // 0.5s -> 15 frames; 0.5s -> 15 frames. Suma = 30 frames, NO round(1.0*30)=30 (coincide) pero
    // el caso clave es cuando el redondeo por escena difiere del redondeo de la suma.
    const scenes = [scene('a', 0, 0.4), scene('b', 1, 0.4)];
    // 0.4*30 = 12 -> round = 12 cada una => total 24. round(0.8*30)=round(24)=24 (coincide).
    expect(totalDurationInFrames(scenes, 30)).toBe(24);

    // Caso donde difiere: 0.6s (18) + 0.6s (18) = 36; round(1.2*30)=round(36)=36 (coincide).
    // Usamos 1.04s: round(31.2)=31 + 31 = 62; round(2.08*30)=round(62.4)=62 (coincide).
    const tricky = [scene('a', 0, 1.04), scene('b', 1, 1.04)];
    expect(totalDurationInFrames(tricky, 30)).toBe(
      sceneDurationInFrames(1.04, 30) + sceneDurationInFrames(1.04, 30),
    );
    expect(totalDurationInFrames(tricky, 30)).toBe(62);
  });

  it('calcula el fotograma inicial de una escena concreta', () => {
    const scenes = [scene('a', 0, 2), scene('b', 1, 3)];
    expect(sceneStartFrame(scenes, 'a', 30)).toBe(0);
    expect(sceneStartFrame(scenes, 'b', 30)).toBe(60);
    expect(sceneStartFrame(scenes, 'inexistente', 30)).toBe(0);
    expect(sceneStartFrame([], 'a', 30)).toBe(0);
  });
});
