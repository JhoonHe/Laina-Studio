import type {StylePackId} from '../styles/tokens';
import type {CaptionWord, Scene, Storyboard} from './types';

export const DEMO_SCENE_DURATION_SEC = 6;

const DEMO_NARRATION =
  'La curiosidad es el motor de las ideas. Preguntar también abre puertas. Contar historias las ilumina.';

const DEMO_CAPTIONS: CaptionWord[] = [
  {word: 'La', startSec: 0.1, endSec: 0.38},
  {word: 'curiosidad', startSec: 0.38, endSec: 0.98},
  {word: 'es', startSec: 0.98, endSec: 1.2},
  {word: 'el', startSec: 1.2, endSec: 1.38},
  {word: 'motor', startSec: 1.38, endSec: 1.92},
  {word: 'de', startSec: 1.92, endSec: 2.08},
  {word: 'las', startSec: 2.08, endSec: 2.34},
  {word: 'ideas.', startSec: 2.34, endSec: 3.1},
  {word: 'Preguntar', startSec: 3.1, endSec: 3.62},
  {word: 'también', startSec: 3.62, endSec: 3.92},
  {word: 'abre', startSec: 3.92, endSec: 4.22},
  {word: 'puertas.', startSec: 4.22, endSec: 4.7},
  {word: 'Contar', startSec: 4.7, endSec: 5.02},
  {word: 'historias', startSec: 5.02, endSec: 5.44},
  {word: 'las', startSec: 5.44, endSec: 5.62},
  {word: 'ilumina.', startSec: 5.62, endSec: 5.95},
];

/** Escena demo conforme a contracts/storyboard.schema.json para cada Style Pack. */
export const createDemoStoryboard = (stylePack: StylePackId): Storyboard => {
  const isNeobrutalism = stylePack === 'neobrutalism';

  const scene: Scene = {
    id: 'escena-demo',
    order: 0,
    narration: DEMO_NARRATION,
    onScreenText: '¿Por qué brillan las ideas?',
    durationSec: DEMO_SCENE_DURATION_SEC,
    actualDurationSec: DEMO_SCENE_DURATION_SEC,
    composition: {
      stylePack,
      template: 'vertical-explainer',
      character: 'lumi',
      angle: isNeobrutalism ? 'front' : '3/4',
      expression: isNeobrutalism ? 'surprised' : 'happy',
      pose: isNeobrutalism ? 'point' : 'wave',
      characterVariant: isNeobrutalism ? 'classic' : 'hoodie',
      characterColorToken: 'primary',
      props: [
        {
          id: 'lightbulb',
          variant: isNeobrutalism ? 'classic' : 'spark',
          angle: isNeobrutalism ? '3/4' : 'front',
          color: 'highlight',
          slot: 'prop-left',
        },
        {
          id: 'megaphone',
          variant: isNeobrutalism ? 'wave' : 'bold',
          angle: 'side',
          color: 'accent',
          slot: 'prop-right',
        },
      ],
      card: {
        id: 'headline-card',
        variant: isNeobrutalism ? 'stat' : 'note',
        color: 'primary',
        headline: 'La curiosidad se entrena',
        body: 'Preguntar mejor también es crear.',
        badge: 'IDEA CLAVE',
      },
    },
    audio: null,
    captions: DEMO_CAPTIONS.map((caption) => ({...caption})),
  };

  return {
    schema_version: '1.0.0',
    id: `demo-${stylePack}`,
    topic: 'Por qué la curiosidad impulsa las ideas',
    title: '¿Por qué brillan las ideas?',
    language: 'es',
    fps: 30,
    resolution: {width: 1080, height: 1920},
    stylePack,
    voice: {
      provider: 'kokoro',
      voiceId: 'ef_dora',
      speed: 1,
    },
    targetDurationSec: 30,
    scenes: [scene],
  };
};

export const demoEditorialStoryboard = createDemoStoryboard('editorial');
export const demoNeobrutalismStoryboard = createDemoStoryboard('neobrutalism');
