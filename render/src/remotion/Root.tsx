import React from 'react';
import {Composition} from 'remotion';
import {StoryboardVideo} from './templates/StoryboardVideo';
import {
  demoEditorialStoryboard,
  demoNeobrutalismStoryboard,
} from './templates/demo-storyboard';
import type {Storyboard} from './templates/types';

const CANVAS_WIDTH = 1080;
const CANVAS_HEIGHT = 1920;
const CANVAS_FPS = 30;
const FALLBACK_DURATION_IN_FRAMES = 6 * CANVAS_FPS;

const calculateStoryboardMetadata = ({
  props,
}: {
  props: Storyboard;
}): {fps: number; durationInFrames: number} => {
  const fps = props.fps;
  const totalSeconds = props.scenes.reduce(
    (total, scene) => total + scene.durationSec,
    0,
  );
  return {
    fps,
    durationInFrames: Math.max(1, Math.round(totalSeconds * fps)),
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="DemoEditorial"
        component={StoryboardVideo}
        width={CANVAS_WIDTH}
        height={CANVAS_HEIGHT}
        fps={CANVAS_FPS}
        durationInFrames={FALLBACK_DURATION_IN_FRAMES}
        defaultProps={demoEditorialStoryboard}
        calculateMetadata={calculateStoryboardMetadata}
      />
      <Composition
        id="DemoNeobrutalism"
        component={StoryboardVideo}
        width={CANVAS_WIDTH}
        height={CANVAS_HEIGHT}
        fps={CANVAS_FPS}
        durationInFrames={FALLBACK_DURATION_IN_FRAMES}
        defaultProps={demoNeobrutalismStoryboard}
        calculateMetadata={calculateStoryboardMetadata}
      />
    </>
  );
};
