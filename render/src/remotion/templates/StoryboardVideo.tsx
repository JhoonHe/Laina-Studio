import React from 'react';
import {Sequence, useVideoConfig} from 'remotion';
import {VerticalExplainerTemplate} from './VerticalExplainerTemplate';
import type {Storyboard} from './types';

/** Reproduce las escenas del storyboard en orden; cada una usa su plantilla y Style Pack. */
export const StoryboardVideo: React.FC<Storyboard> = (storyboard) => {
  const {fps} = useVideoConfig();
  let from = 0;

  return (
    <>
      {storyboard.scenes.map((scene) => {
        const sceneDuration = Math.max(1, Math.round(scene.durationSec * fps));
        const sceneFrom = from;
        from += sceneDuration;

        return (
          <Sequence
            key={scene.id}
            from={sceneFrom}
            durationInFrames={sceneDuration}
            name={`${scene.id} · ${scene.composition.template}`}
          >
            <VerticalExplainerTemplate scene={scene} />
          </Sequence>
        );
      })}
    </>
  );
};
