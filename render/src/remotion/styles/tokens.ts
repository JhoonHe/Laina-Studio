import type {CSSProperties} from 'react';

/** Style Packs disponibles en el sistema visual. */
export const STYLE_PACK_IDS = ['editorial', 'neobrutalism'] as const;
export type StylePackId = (typeof STYLE_PACK_IDS)[number];

/** Nombres de token de color compartidos por todos los Style Packs. */
export const COLOR_TOKEN_NAMES = [
  'background',
  'surface',
  'ink',
  'primary',
  'accent',
  'highlight',
  'muted',
] as const;
export type ColorToken = (typeof COLOR_TOKEN_NAMES)[number];

export const ANGLE_NAMES = ['front', 'side', '3/4'] as const;
export type ViewAngle = (typeof ANGLE_NAMES)[number];

export const EXPRESSION_NAMES = ['neutral', 'happy', 'surprised', 'thinking'] as const;
export type CharacterExpression = (typeof EXPRESSION_NAMES)[number];

export const POSE_NAMES = ['standing', 'wave', 'point', 'think'] as const;
export type CharacterPose = (typeof POSE_NAMES)[number];

export const CHARACTER_VARIANT_NAMES = ['classic', 'hoodie'] as const;
export type CharacterVariant = (typeof CHARACTER_VARIANT_NAMES)[number];

export type ShadowToken = 'card' | 'raised' | 'small';

/**
 * Interfaz de tokens idéntica para todos los Style Packs:
 * paleta, bordes, sombras, tipografía y textura.
 */
export interface StylePackTokens {
  id: StylePackId;
  label: string;
  colors: Record<ColorToken, string>;
  borders: {
    color: ColorToken;
    thin: string;
    card: string;
    character: string;
    prop: string;
    detail: string;
    radius: {
      card: string;
      small: string;
      pill: string;
    };
  };
  shadows: Record<ShadowToken, string>;
  typography: {
    headingFamily: string;
    bodyFamily: string;
    captionFamily: string;
    headingWeight: number;
    bodyWeight: number;
    captionWeight: number;
    headingLetterSpacing: string;
    bodyLetterSpacing: string;
    captionLetterSpacing: string;
    headingLineHeight: number;
    captionLineHeight: number;
    sizes: {
      title: string;
      cardTitle: string;
      cardBody: string;
      caption: string;
      badge: string;
      small: string;
    };
  };
  texture: {
    kind: 'paper' | 'halftone';
    color: ColorToken;
    opacity: number;
    tile: number;
    dotRadius: number;
  };
}

export type TokenCssVariables = CSSProperties & Record<`--${string}`, string | number>;

/** Devuelve `var(--color-<token>)` validando que el nombre exista en la paleta. */
export const colorVar = (token: string | null | undefined, fallback: ColorToken = 'primary'): string => {
  const resolved = token && (COLOR_TOKEN_NAMES as readonly string[]).includes(token)
    ? token
    : fallback;
  return `var(--color-${resolved})`;
};

/** Convierte un Style Pack en variables CSS para que assets y plantillas nunca fijen colores. */
export const tokensToCssVariables = (tokens: StylePackTokens): TokenCssVariables => {
  const variables: Record<`--${string}`, string | number> = {};

  for (const name of COLOR_TOKEN_NAMES) {
    variables[`--color-${name}`] = tokens.colors[name];
  }

  variables['--border-color'] = `var(--color-${tokens.borders.color})`;
  variables['--border-thin'] = tokens.borders.thin;
  variables['--border-card-width'] = tokens.borders.card;
  variables['--border-character-width'] = tokens.borders.character;
  variables['--border-prop-width'] = tokens.borders.prop;
  variables['--border-detail-width'] = tokens.borders.detail;
  variables['--radius-card'] = tokens.borders.radius.card;
  variables['--radius-small'] = tokens.borders.radius.small;
  variables['--radius-pill'] = tokens.borders.radius.pill;

  variables['--shadow-card'] = tokens.shadows.card;
  variables['--shadow-raised'] = tokens.shadows.raised;
  variables['--shadow-small'] = tokens.shadows.small;

  variables['--font-heading'] = tokens.typography.headingFamily;
  variables['--font-body'] = tokens.typography.bodyFamily;
  variables['--font-caption'] = tokens.typography.captionFamily;
  variables['--weight-heading'] = tokens.typography.headingWeight;
  variables['--weight-body'] = tokens.typography.bodyWeight;
  variables['--weight-caption'] = tokens.typography.captionWeight;
  variables['--tracking-heading'] = tokens.typography.headingLetterSpacing;
  variables['--tracking-body'] = tokens.typography.bodyLetterSpacing;
  variables['--tracking-caption'] = tokens.typography.captionLetterSpacing;
  variables['--leading-heading'] = tokens.typography.headingLineHeight;
  variables['--leading-caption'] = tokens.typography.captionLineHeight;

  variables['--font-size-title'] = tokens.typography.sizes.title;
  variables['--font-size-card-title'] = tokens.typography.sizes.cardTitle;
  variables['--font-size-card-body'] = tokens.typography.sizes.cardBody;
  variables['--font-size-caption'] = tokens.typography.sizes.caption;
  variables['--font-size-badge'] = tokens.typography.sizes.badge;
  variables['--font-size-small'] = tokens.typography.sizes.small;

  return variables as TokenCssVariables;
};
