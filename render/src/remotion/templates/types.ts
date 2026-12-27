import type {
  CharacterExpression,
  CharacterPose,
  CharacterVariant,
  ColorToken,
  StylePackId,
  ViewAngle,
} from '../styles/tokens';

export interface CaptionWord {
  word: string;
  startSec: number;
  endSec: number;
  confidence?: number | null;
}

export interface PropPlacement {
  id: string;
  variant: string;
  angle: ViewAngle;
  color: ColorToken;
  slot: string;
}

export interface CardSpec {
  id: string;
  variant: string;
  color: ColorToken;
  headline: string;
  body?: string | null;
  badge?: string | null;
}

export interface SceneComposition {
  stylePack: StylePackId;
  template: string;
  character: string | null;
  angle?: ViewAngle | null;
  expression: CharacterExpression | string | null;
  pose: CharacterPose | string | null;
  characterVariant?: CharacterVariant | string | null;
  characterColorToken?: ColorToken | null;
  props: PropPlacement[];
  card: CardSpec | null;
}

export interface SceneAudio {
  path: string;
  sampleRate: number;
  durationSec: number;
  contentHash: string;
}

export interface Scene {
  id: string;
  order: number;
  narration: string;
  onScreenText: string;
  durationSec: number;
  actualDurationSec?: number | null;
  composition: SceneComposition;
  audio?: SceneAudio | null;
  captions?: CaptionWord[];
}

export interface VoiceConfig {
  provider: 'kokoro' | 'edge_tts';
  voiceId: string;
  speed: number;
}

/** Props de composición compatibles con contracts/storyboard.schema.json. */
export type Storyboard = {
  schema_version: '1.0.0';
  id: string;
  topic: string;
  title: string;
  language: 'es';
  fps: 30 | 60;
  resolution: {
    width: 1080;
    height: 1920;
  };
  stylePack: StylePackId;
  voice: VoiceConfig;
  targetDurationSec: number;
  scenes: Scene[];
};
