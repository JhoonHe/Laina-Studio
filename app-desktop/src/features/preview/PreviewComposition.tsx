import React from 'react';
import { Audio, Sequence, useVideoConfig } from 'remotion';
import { StoryboardVideo } from '../../../../render/src/remotion/templates/StoryboardVideo';
import type { Storyboard } from '../../../../render/src/remotion/templates/types';
import { sceneDurationInFrames } from './frameTimeline';

export interface PreviewCompositionProps {
  /** Storyboard completo compatible con `render/src/remotion/templates/types`. */
  storyboard: Storyboard;
  /** Cuando es true, monta la pista de audio de cada escena con audio persistido. */
  enableAudio?: boolean;
  /** Resuelve la URL de streaming de un WAV/MP4 relativo al workspace. */
  buildAudioUrl?: (relativePath: string) => string;
}

/**
 * Composición de vista previa que reutiliza el código visual real de
 * `render/src/remotion/` (cero duplicación). Envuelve `StoryboardVideo` y, si
 * `enableAudio` está activo, monta un `<Sequence>` con `<Audio>` por cada
 * escena con `scene.audio`, usando exactamente los mismos `from`/duración que
 * `StoryboardVideo` para mantener la sincronía de frames y audio.
 */
export const PreviewComposition: React.FC<PreviewCompositionProps> = ({
  storyboard,
  enableAudio = false,
  buildAudioUrl,
}) => {
  const { fps } = useVideoConfig();
  const scenes = storyboard.scenes ?? [];

  const audioSequences: React.ReactElement[] = [];
  let from = 0;
  for (const scene of scenes) {
    const sceneDuration = sceneDurationInFrames(scene.durationSec, fps);
    const sceneFrom = from;
    from += sceneDuration;

    if (enableAudio && scene.audio?.path && buildAudioUrl) {
      audioSequences.push(
        <Sequence
          key={`audio-${scene.id}`}
          from={sceneFrom}
          durationInFrames={sceneDuration}
          name={`audio · ${scene.id}`}
        >
          <Audio src={buildAudioUrl(scene.audio.path)} />
        </Sequence>,
      );
    }
  }

  return (
    <>
      <StoryboardVideo {...storyboard} />
      {audioSequences}
    </>
  );
};
