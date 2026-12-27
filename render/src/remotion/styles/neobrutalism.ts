import type {StylePackTokens} from './tokens';

/** Style Pack 04: neobrutalism. Amarillo y azul eléctrico, bordes negros de 4px, sombras duras de 6px. */
export const neobrutalism: StylePackTokens = {
  id: 'neobrutalism',
  label: 'Neobrutalism',
  colors: {
    background: '#FFD93D',
    surface: '#FFFDF5',
    ink: '#101010',
    primary: '#2D5BFF',
    accent: '#FF5A36',
    highlight: '#5CF2C2',
    muted: '#7A7263',
  },
  borders: {
    color: 'ink',
    thin: '3px',
    card: '4px',
    character: '8px',
    prop: '6px',
    detail: '4px',
    radius: {
      card: '8px',
      small: '6px',
      pill: '999px',
    },
  },
  shadows: {
    card: '6px 6px 0 #101010',
    raised: '6px 6px 0 #101010',
    small: '3px 3px 0 #101010',
  },
  typography: {
    headingFamily: '"Archivo Black", "Arial Black", sans-serif',
    bodyFamily: '"DM Sans", "Segoe UI", sans-serif',
    captionFamily: '"DM Sans", "Segoe UI", sans-serif',
    headingWeight: 400,
    bodyWeight: 700,
    captionWeight: 800,
    headingLetterSpacing: '-0.01em',
    bodyLetterSpacing: '0em',
    captionLetterSpacing: '-0.005em',
    headingLineHeight: 1.06,
    captionLineHeight: 1.15,
    sizes: {
      title: '76px',
      cardTitle: '40px',
      cardBody: '26px',
      caption: '46px',
      badge: '20px',
      small: '22px',
    },
  },
  texture: {
    kind: 'halftone',
    color: 'primary',
    opacity: 0.16,
    tile: 28,
    dotRadius: 4.5,
  },
};
