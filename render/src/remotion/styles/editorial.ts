import type {StylePackTokens} from './tokens';

/** Style Pack 02: editorial. Crema y coral, sombras suaves, divulgación moderna. */
export const editorial: StylePackTokens = {
  id: 'editorial',
  label: 'Editorial',
  colors: {
    background: '#F3EBDD',
    surface: '#FFFBF4',
    ink: '#2B2420',
    primary: '#E85D4A',
    accent: '#1E6E6A',
    highlight: '#F2B84B',
    muted: '#8E7F72',
  },
  borders: {
    color: 'ink',
    thin: '2px',
    card: '3px',
    character: '6px',
    prop: '5px',
    detail: '3px',
    radius: {
      card: '34px',
      small: '18px',
      pill: '999px',
    },
  },
  shadows: {
    card: '0 24px 60px rgba(43, 36, 32, 0.16)',
    raised: '0 12px 28px rgba(43, 36, 32, 0.14)',
    small: '0 4px 12px rgba(43, 36, 32, 0.12)',
  },
  typography: {
    headingFamily: '"Fraunces", Georgia, serif',
    bodyFamily: '"DM Sans", "Segoe UI", sans-serif',
    captionFamily: '"DM Sans", "Segoe UI", sans-serif',
    headingWeight: 700,
    bodyWeight: 600,
    captionWeight: 700,
    headingLetterSpacing: '-0.02em',
    bodyLetterSpacing: '0em',
    captionLetterSpacing: '-0.01em',
    headingLineHeight: 1.02,
    captionLineHeight: 1.15,
    sizes: {
      title: '92px',
      cardTitle: '44px',
      cardBody: '28px',
      caption: '56px',
      badge: '22px',
      small: '22px',
    },
  },
  texture: {
    kind: 'paper',
    color: 'ink',
    opacity: 0.1,
    tile: 32,
    dotRadius: 1.4,
  },
};
