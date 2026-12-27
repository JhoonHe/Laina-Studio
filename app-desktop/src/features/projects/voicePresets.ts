import voicesData from '../../../../presets/voices.json';
import type { VoiceConfig } from '../../types/storyboard.generated';

export interface VoiceOption {
  provider: VoiceConfig['provider'];
  voiceId: string;
  label: string;
  description?: string;
}

export const DEFAULT_VOICE: VoiceConfig = {
  provider: voicesData.selected.provider === 'edge_tts' ? 'edge_tts' : 'kokoro',
  voiceId: voicesData.selected.voiceId,
  speed: voicesData.selected.speed,
};

export const KOKORO_VOICES: VoiceOption[] = Object.entries(voicesData.candidates).map(
  ([voiceId, candidate]) => ({
    provider: 'kokoro',
    voiceId,
    label: `${voiceId} · ${candidate.gender} (${candidate.language})`,
    description: candidate.selected ? 'Voz recomendada por defecto' : undefined,
  }),
);

export const EDGE_TTS_VOICES: VoiceOption[] = voicesData.alternatives.edge_tts.optional_voices.map(
  (voice) => ({
    provider: 'edge_tts',
    voiceId: voice.voiceId,
    label: `${voice.voiceId} · ${voice.country} (${voice.locale}, ${voice.gender})`,
    description: 'Voz en línea opcional',
  }),
);

export const EDGE_TTS_WARNING = `${voicesData.alternatives.edge_tts.allowed} (Edge TTS es un proveedor no oficial)`; // solo pruebas o uso personal
export const EDGE_TTS_ALLOWED_NOTE = voicesData.alternatives.edge_tts.allowed;

export const VOICE_PROVIDER_LABELS: Record<VoiceConfig['provider'], string> = {
  kokoro: 'Kokoro (local en CPU)',
  edge_tts: `Edge TTS (en línea) — ${voicesData.alternatives.edge_tts.allowed}`,
};

export function voicesForProvider(provider: VoiceConfig['provider']): VoiceOption[] {
  return provider === 'edge_tts' ? EDGE_TTS_VOICES : KOKORO_VOICES;
}

/** Voz por defecto del proyecto si aún no existe storyboard. */
export function defaultVoiceConfig(): VoiceConfig {
  return { ...DEFAULT_VOICE };
}
