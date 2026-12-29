import {editorial} from '../styles/editorial';
import {neobrutalism} from '../styles/neobrutalism';
import {
  COLOR_TOKEN_NAMES,
  type ColorToken,
  type StylePackId,
  type StylePackTokens,
} from '../styles/tokens';

export const STYLE_PACKS: Record<string, StylePackTokens> = {
  editorial,
  neobrutalism,
};

const SAFE_STYLE_PACK_ID = /^[a-z][a-z0-9_-]{0,63}$/;
const SAFE_COLOR_VALUE =
  /^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}|(?:rgb|rgba|hsl|hsla)\([0-9.,%/\s-]+\)|[a-zA-Z]{3,24})$/;
const EXTERNAL_REFERENCE = /(?:url\s*\(|https?:|@import|data:|javascript:|file:)/i;
const UNSAFE_FONT = /[;{}<>]|\.\.|[\\/]/;

type RawRecord = Record<string, unknown>;

const importedStylePacks = new Map<string, StylePackTokens>();

const asRecord = (value: unknown): RawRecord =>
  typeof value === 'object' && value !== null ? (value as RawRecord) : {};

const isSafeStylePackId = (value: unknown): value is string =>
  typeof value === 'string' && SAFE_STYLE_PACK_ID.test(value);

const isSafeColorValue = (value: unknown): value is string =>
  typeof value === 'string' &&
  SAFE_COLOR_VALUE.test(value.trim()) &&
  !EXTERNAL_REFERENCE.test(value);

const isSafeFontFamily = (value: unknown): value is string =>
  typeof value === 'string' &&
  value.trim().length > 0 &&
  value.trim().length <= 120 &&
  !EXTERNAL_REFERENCE.test(value) &&
  !UNSAFE_FONT.test(value);

const cloneStylePack = (base: StylePackTokens): StylePackTokens => ({
  ...base,
  colors: {...base.colors},
  borders: {...base.borders, radius: {...base.borders.radius}},
  shadows: {...base.shadows},
  typography: {...base.typography, sizes: {...base.typography.sizes}},
  texture: {...base.texture},
});

const readColorMap = (record: RawRecord): RawRecord => {
  const direct = asRecord(record.colors);
  if (Object.keys(direct).length > 0) return direct;
  const tokens = asRecord(record.tokens);
  const nested = asRecord(tokens.colors);
  if (Object.keys(nested).length > 0) return nested;
  return tokens;
};

/**
 * Convierte un `style.json` o la entrada de `GET /catalog` en tokens completos.
 * Los valores ausentes o no seguros caen al Style Pack base (fallback seguro);
 * los componentes siguen usando exclusivamente `var(--color-<token>)`.
 */
export const createStylePackTokens = (
  input: unknown,
): StylePackTokens | null => {
  const record = asRecord(input);
  if (!isSafeStylePackId(record.id)) return null;

  const base = cloneStylePack(editorial);
  const colorMap = readColorMap(record);
  for (const token of COLOR_TOKEN_NAMES) {
    const candidate = colorMap[token];
    if (isSafeColorValue(candidate)) {
      base.colors[token as ColorToken] = candidate.trim();
    }
  }

  const label =
    typeof record.label === 'string' && record.label.trim().length > 0
      ? record.label.trim().slice(0, 100)
      : record.id;
  const typography = asRecord(record.typography);
  const headingFamily = isSafeFontFamily(typography.headingFamily)
    ? typography.headingFamily.trim()
    : base.typography.headingFamily;
  const bodyFamily = isSafeFontFamily(typography.bodyFamily)
    ? typography.bodyFamily.trim()
    : base.typography.bodyFamily;
  const captionFamily = isSafeFontFamily(typography.captionFamily)
    ? typography.captionFamily.trim()
    : base.typography.captionFamily;

  return {
    ...base,
    id: record.id as unknown as StylePackId,
    label,
    typography: {
      ...base.typography,
      headingFamily,
      bodyFamily,
      captionFamily,
    },
  };
};

/** Registra (o reemplaza) un Style Pack importado en memoria. */
export const registerStylePack = (input: unknown): StylePackTokens | null => {
  const tokens = createStylePackTokens(input);
  if (!tokens) return null;
  const id = String(tokens.id);
  if (Object.prototype.hasOwnProperty.call(STYLE_PACKS, id)) {
    return STYLE_PACKS[id];
  }
  importedStylePacks.set(id, tokens);
  return tokens;
};

/** Registra una lista de documentos `style.json` importados. */
export const registerImportedStylePacks = (
  documents: readonly unknown[],
): StylePackTokens[] => {
  const registered: StylePackTokens[] = [];
  for (const document of documents) {
    const tokens = registerStylePack(document);
    if (tokens) registered.push(tokens);
  }
  return registered;
};

/**
 * Registra dinámicamente los Style Packs incluidos en la respuesta de
 * `GET /catalog` o `POST /catalog/reload` (entradas con `colors`).
 */
export const registerStylePacksFromCatalog = (catalog: unknown): StylePackTokens[] => {
  const record = asRecord(catalog);
  const stylePacks = record.stylePacks;
  if (Array.isArray(stylePacks)) {
    return registerImportedStylePacks(stylePacks);
  }
  if (typeof stylePacks === 'object' && stylePacks !== null) {
    const documents: unknown[] = [];
    for (const [id, entry] of Object.entries(stylePacks as RawRecord)) {
      documents.push({id, ...asRecord(entry)});
    }
    return registerImportedStylePacks(documents);
  }
  return [];
};

export const registerImportedStylePack = registerStylePack;

export const clearImportedStylePacks = (): void => {
  importedStylePacks.clear();
};

export const resetImportedStylePacks = clearImportedStylePacks;

export const listImportedStylePackIds = (): string[] =>
  Array.from(importedStylePacks.keys());

/**
 * Resuelve un Style Pack por id: integrado, importado o fallback al base.
 * Nunca lanza por un id desconocido o inválido.
 */
export const getStylePack = (
  stylePackId: string | null | undefined,
  fallbackId: StylePackId = 'editorial',
): StylePackTokens => {
  const fallback = STYLE_PACKS[fallbackId] ?? editorial;
  if (!isSafeStylePackId(stylePackId)) {
    return fallback;
  }
  if (Object.prototype.hasOwnProperty.call(STYLE_PACKS, stylePackId)) {
    return STYLE_PACKS[stylePackId];
  }
  return importedStylePacks.get(stylePackId) ?? fallback;
};
