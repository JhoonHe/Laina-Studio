import {editorial} from '../styles/editorial';
import {neobrutalism} from '../styles/neobrutalism';
import type {StylePackId, StylePackTokens} from '../styles/tokens';

export const STYLE_PACKS: Record<StylePackId, StylePackTokens> = {
  editorial,
  neobrutalism,
};

export const getStylePack = (stylePackId: string | null | undefined): StylePackTokens => {
  if (stylePackId === 'neobrutalism') {
    return STYLE_PACKS.neobrutalism;
  }
  return STYLE_PACKS.editorial;
};
