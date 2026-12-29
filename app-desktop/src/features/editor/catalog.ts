import { editorial } from '../../../../render/src/remotion/styles/editorial';
import { neobrutalism } from '../../../../render/src/remotion/styles/neobrutalism';
import type { StylePackTokens } from '../../../../render/src/remotion/styles/tokens';
import type { CatalogResponse } from '../../api/client';
import type {
  Angle,
  CardSpec,
  PropPlacement,
  Scene,
  SceneComposition,
  StylePackId,
} from '../../types/storyboard.generated';

type RawRecord = Record<string, unknown>;

export interface CatalogStylePack {
  id: string;
  label: string;
  description: string;
  colorTokens: string[];
  angles: string[];
  colors?: Record<string, string>;
}

export interface CatalogSlot {
  name: string;
  required: boolean;
  accepts: string[] | null;
  mode: string | null;
}

export interface CatalogTemplate {
  id: string;
  description: string;
  slots: CatalogSlot[];
}

export interface CatalogCharacter {
  id: string;
  description: string;
  angles: string[];
  expressions: string[];
  poses: string[];
  variants: string[];
  colorTokens: string[];
}

export interface CatalogProp {
  id: string;
  description: string;
  angles: string[];
  variants: string[];
  colorTokens: string[];
}

export interface CatalogCard {
  id: string;
  description: string;
  variants: string[];
  colorTokens: string[];
}

export interface VisualCatalog {
  stylePacks: CatalogStylePack[];
  templates: CatalogTemplate[];
  characters: CatalogCharacter[];
  props: CatalogProp[];
  cards: CatalogCard[];
  colorTokens: string[];
  angles: string[];
  expressions: string[];
  poses: string[];
}

export interface CatalogPropSlot {
  name: string;
  required: boolean;
  accepts: string[];
}

export const EMPTY_VISUAL_CATALOG: VisualCatalog = {
  stylePacks: [],
  templates: [],
  characters: [],
  props: [],
  cards: [],
  colorTokens: [],
  angles: [],
  expressions: [],
  poses: [],
};

const COLOR_TOKEN_PATTERN = /^[a-z][a-zA-Z0-9._-]*$/;
const SAFE_COLOR_VALUE_PATTERN =
  /^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}|(?:rgb|rgba|hsl|hsla)\([0-9.,%/\s-]+\)|[a-zA-Z]{3,24})$/;
const EXTERNAL_REFERENCE_PATTERN = /(?:url\s*\(|https?:|@import|data:|javascript:|file:)/i;

const IMPORTED_STYLE_PACK_COLORS = new Map<string, Record<string, string>>();

function isSafeCssColor(value: unknown): value is string {
  return (
    typeof value === 'string' &&
    SAFE_COLOR_VALUE_PATTERN.test(value.trim()) &&
    !EXTERNAL_REFERENCE_PATTERN.test(value)
  );
}

function parseColorMap(raw: unknown): Record<string, string> {
  const record = asRecord(raw);
  const colors: Record<string, string> = {};
  for (const [token, value] of Object.entries(record)) {
    if (!isColorTokenName(token) || !isSafeCssColor(value)) continue;
    colors[token] = value.trim();
  }
  return colors;
}

/**
 * El tipo generado del contrato representa `props` como tupla de 0 a 8 elementos;
 * en edición construimos el array equivalente y lo ajustamos a ese tipo.
 */
export function toCompositionProps(
  placements: PropPlacement[],
): SceneComposition['props'] {
  return placements as unknown as SceneComposition['props'];
}

/** Los tokens válidos son nombres semánticos; nunca literales hexadecimales. */
export function isColorTokenName(value: string): boolean {
  return COLOR_TOKEN_PATTERN.test(value) && !value.startsWith('#');
}

function asRecord(value: unknown): RawRecord {
  return typeof value === 'object' && value !== null ? (value as RawRecord) : {};
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === 'string');
}

function uniq(values: string[]): string[] {
  return Array.from(new Set(values));
}

function parseSlots(raw: unknown): CatalogSlot[] {
  const record = asRecord(raw);
  return Object.entries(record).map(([name, definition]) => {
    const slot = asRecord(definition);
    return {
      name,
      required: slot.required === true,
      accepts: Array.isArray(slot.accepts) ? asStringArray(slot.accepts) : null,
      mode: typeof slot.mode === 'string' ? slot.mode : null,
    };
  });
}

function parseStylePacks(entries: unknown): CatalogStylePack[] {
  if (!Array.isArray(entries)) return [];
  const parsed: CatalogStylePack[] = [];
  for (const entry of entries) {
    const record = asRecord(entry);
    const id = asString(record.id);
    if (!id) continue;
    const directColors = parseColorMap(record.colors);
    const nestedTokens = asRecord(record.tokens);
    const colors =
      Object.keys(directColors).length > 0
        ? directColors
        : Object.keys(parseColorMap(nestedTokens.colors)).length > 0
          ? parseColorMap(nestedTokens.colors)
          : parseColorMap(nestedTokens);
    if (Object.keys(colors).length > 0) {
      IMPORTED_STYLE_PACK_COLORS.set(id, colors);
    }
    parsed.push({
      id,
      label: asString(record.label) || id,
      description: asString(record.description),
      colorTokens: asStringArray(record.colorTokens).filter(isColorTokenName),
      angles: asStringArray(record.angles),
      colors,
    });
  }
  return parsed;
}

function parseTemplates(entries: unknown): CatalogTemplate[] {
  if (!Array.isArray(entries)) return [];
  const parsed: CatalogTemplate[] = [];
  for (const entry of entries) {
    const record = asRecord(entry);
    const id = asString(record.id);
    if (!id) continue;
    parsed.push({
      id,
      description: asString(record.description),
      slots: parseSlots(record.slots),
    });
  }
  return parsed;
}

function parseCharacters(entries: unknown): CatalogCharacter[] {
  if (!Array.isArray(entries)) return [];
  const parsed: CatalogCharacter[] = [];
  for (const entry of entries) {
    const record = asRecord(entry);
    const id = asString(record.id);
    if (!id) continue;
    parsed.push({
      id,
      description: asString(record.description),
      angles: asStringArray(record.angles),
      expressions: asStringArray(record.expressions),
      poses: asStringArray(record.poses),
      variants: asStringArray(record.variants),
      colorTokens: asStringArray(record.colorTokens).filter(isColorTokenName),
    });
  }
  return parsed;
}

function parseProps(entries: unknown): CatalogProp[] {
  if (!Array.isArray(entries)) return [];
  const parsed: CatalogProp[] = [];
  for (const entry of entries) {
    const record = asRecord(entry);
    const id = asString(record.id);
    if (!id) continue;
    parsed.push({
      id,
      description: asString(record.description),
      angles: asStringArray(record.angles),
      variants: asStringArray(record.variants),
      colorTokens: asStringArray(record.colorTokens).filter(isColorTokenName),
    });
  }
  return parsed;
}

function parseCards(entries: unknown): CatalogCard[] {
  if (!Array.isArray(entries)) return [];
  const parsed: CatalogCard[] = [];
  for (const entry of entries) {
    const record = asRecord(entry);
    const id = asString(record.id);
    if (!id) continue;
    parsed.push({
      id,
      description: asString(record.description),
      variants: asStringArray(record.variants),
      colorTokens: asStringArray(record.colorTokens).filter(isColorTokenName),
    });
  }
  return parsed;
}

/** Adapta la respuesta de `GET /catalog` a una estructura tipada de solo lectura. */
export function parseCatalog(response: CatalogResponse | null | undefined): VisualCatalog {
  if (!response) return EMPTY_VISUAL_CATALOG;
  const raw = asRecord(response);
  const stylePacks = parseStylePacks(raw.stylePacks);
  const templates = parseTemplates(raw.templates);
  const characters = parseCharacters(raw.characters);
  const props = parseProps(raw.props);
  const cards = parseCards(raw.cards);

  const topColorTokens = asStringArray(raw.colorTokens).filter(isColorTokenName);
  const colorTokens =
    topColorTokens.length > 0
      ? topColorTokens
      : uniq([
          ...stylePacks.flatMap((stylePack) => stylePack.colorTokens),
          ...characters.flatMap((character) => character.colorTokens),
          ...props.flatMap((prop) => prop.colorTokens),
          ...cards.flatMap((card) => card.colorTokens),
        ]);

  const topAngles = asStringArray(raw.angles);
  const angles =
    topAngles.length > 0
      ? topAngles
      : uniq([
          ...characters.flatMap((character) => character.angles),
          ...props.flatMap((prop) => prop.angles),
        ]);

  const topExpressions = asStringArray(raw.expressions);
  const expressions =
    topExpressions.length > 0
      ? topExpressions
      : uniq(characters.flatMap((character) => character.expressions));

  const topPoses = asStringArray(raw.poses);
  const poses =
    topPoses.length > 0 ? topPoses : uniq(characters.flatMap((character) => character.poses));

  return {
    stylePacks,
    templates,
    characters,
    props,
    cards,
    colorTokens,
    angles,
    expressions,
    poses,
  };
}

export function getStyleColorTokens(stylePackId: string, catalog: VisualCatalog): string[] {
  const pack = catalog.stylePacks.find((candidate) => candidate.id === stylePackId);
  if (pack && pack.colorTokens.length > 0) return pack.colorTokens;
  return catalog.colorTokens;
}

export function getTemplateById(
  catalog: VisualCatalog,
  templateId: string,
): CatalogTemplate | undefined {
  return catalog.templates.find((template) => template.id === templateId);
}

export function getTemplateCharacterSlot(template: CatalogTemplate | undefined): CatalogSlot | null {
  return template?.slots.find((slot) => slot.name === 'character') ?? null;
}

export function templateAllowsNullCharacter(template: CatalogTemplate | undefined): boolean {
  const slot = getTemplateCharacterSlot(template);
  return !slot || slot.required !== true;
}

export function getCharacterOptions(
  template: CatalogTemplate | undefined,
  catalog: VisualCatalog,
): string[] {
  const ids = catalog.characters.map((character) => character.id);
  const slot = getTemplateCharacterSlot(template);
  if (slot && slot.accepts && slot.accepts.length > 0) {
    const accepted = new Set(slot.accepts);
    return ids.filter((id) => accepted.has(id));
  }
  return ids;
}

export function getPropSlots(
  template: CatalogTemplate | undefined,
  catalog: VisualCatalog,
): CatalogPropSlot[] {
  if (!template) return [];
  const propIds = new Set(catalog.props.map((prop) => prop.id));
  const result: CatalogPropSlot[] = [];
  for (const slot of template.slots) {
    if (slot.name === 'character' || slot.name === 'card' || slot.name === 'captions') continue;
    if (slot.accepts && slot.accepts.length > 0) {
      const accepts = slot.accepts.filter((id) => propIds.has(id));
      if (accepts.length === 0) continue;
      result.push({ name: slot.name, required: slot.required, accepts });
    } else {
      result.push({
        name: slot.name,
        required: slot.required,
        accepts: catalog.props.map((prop) => prop.id),
      });
    }
  }
  return result;
}

export function getCardOptions(
  template: CatalogTemplate | undefined,
  catalog: VisualCatalog,
): string[] {
  if (!template) return [];
  const slot = template.slots.find((candidate) => candidate.name === 'card');
  if (!slot) return [];
  const ids = catalog.cards.map((card) => card.id);
  if (slot.accepts && slot.accepts.length > 0) {
    const accepted = new Set(slot.accepts);
    return ids.filter((id) => accepted.has(id));
  }
  return ids;
}

function resolveOptions(primary: string[], global: string[]): string[] {
  if (global.length === 0) return primary;
  if (primary.length === 0) return global;
  const allowed = new Set(global);
  return primary.filter((value) => allowed.has(value));
}

export interface CharacterFieldOptions {
  angles: string[];
  expressions: string[];
  poses: string[];
  variants: string[];
}

export function getCharacterFieldOptions(
  catalog: VisualCatalog,
  characterId: string | null,
): CharacterFieldOptions {
  if (!characterId) {
    return { angles: [], expressions: [], poses: [], variants: [] };
  }
  const character = catalog.characters.find((candidate) => candidate.id === characterId);
  if (!character) {
    return { angles: [], expressions: [], poses: [], variants: [] };
  }
  return {
    angles: resolveOptions(character.angles, catalog.angles),
    expressions: resolveOptions(character.expressions, catalog.expressions),
    poses: resolveOptions(character.poses, catalog.poses),
    variants: character.variants,
  };
}

export function getCharacterColorTokens(
  catalog: VisualCatalog,
  characterId: string | null,
  stylePackId: string,
): string[] {
  const styleTokens = getStyleColorTokens(stylePackId, catalog);
  const character = characterId
    ? catalog.characters.find((candidate) => candidate.id === characterId)
    : undefined;
  if (character && character.colorTokens.length > 0) {
    const filtered = styleTokens.filter((token) => character.colorTokens.includes(token));
    if (filtered.length > 0) return filtered;
  }
  return styleTokens;
}

export interface PropOptionLists {
  angles: string[];
  variants: string[];
  colorTokens: string[];
}

export function getPropOptionLists(
  catalog: VisualCatalog,
  propId: string,
  stylePackId: string,
): PropOptionLists {
  const prop = catalog.props.find((candidate) => candidate.id === propId);
  const styleTokens = getStyleColorTokens(stylePackId, catalog);
  if (!prop) return { angles: [], variants: [], colorTokens: styleTokens };
  let colorTokens = styleTokens;
  if (prop.colorTokens.length > 0) {
    const filtered = styleTokens.filter((token) => prop.colorTokens.includes(token));
    if (filtered.length > 0) colorTokens = filtered;
  }
  return {
    angles: resolveOptions(prop.angles, catalog.angles),
    variants: prop.variants,
    colorTokens,
  };
}

export interface CardOptionLists {
  variants: string[];
  colorTokens: string[];
}

export function getCardOptionLists(
  catalog: VisualCatalog,
  cardId: string,
  stylePackId: string,
): CardOptionLists {
  const card = catalog.cards.find((candidate) => candidate.id === cardId);
  const styleTokens = getStyleColorTokens(stylePackId, catalog);
  if (!card) return { variants: [], colorTokens: styleTokens };
  let colorTokens = styleTokens;
  if (card.colorTokens.length > 0) {
    const filtered = styleTokens.filter((token) => card.colorTokens.includes(token));
    if (filtered.length > 0) colorTokens = filtered;
  }
  return { variants: card.variants, colorTokens };
}

export function createDefaultPropPlacement(
  slot: string,
  propId: string,
  stylePackId: string,
  catalog: VisualCatalog,
): PropPlacement | null {
  const lists = getPropOptionLists(catalog, propId, stylePackId);
  const variant = lists.variants[0];
  const angle = lists.angles[0];
  const color = lists.colorTokens[0];
  if (!variant || !angle || !color) return null;
  return { id: propId, variant, angle: angle as Angle, color, slot };
}

export function createDefaultCard(
  cardId: string,
  stylePackId: string,
  catalog: VisualCatalog,
): CardSpec | null {
  const lists = getCardOptionLists(catalog, cardId, stylePackId);
  const variant = lists.variants[0];
  const color = lists.colorTokens[0];
  if (!variant || !color) return null;
  return { id: cardId, variant, color, headline: '', body: null, badge: null };
}

/** Cambia el Style Pack y reasigna solo tokens de color válidos del pack activo. */
export function changeCompositionStylePack(
  composition: SceneComposition,
  stylePackId: string,
  catalog: VisualCatalog,
): SceneComposition {
  const tokens = getStyleColorTokens(stylePackId, catalog);
  const pick = (token: string | null | undefined): string | null => {
    if (token === null || token === undefined) return null;
    if (tokens.includes(token)) return token;
    return tokens[0] ?? null;
  };
  return {
    ...composition,
    stylePack: stylePackId as StylePackId,
    characterColorToken: pick(composition.characterColorToken),
    props: toCompositionProps(
      composition.props.map((placement) => ({
        ...placement,
        color: pick(placement.color) ?? placement.color,
      })),
    ),
    card: composition.card
      ? { ...composition.card, color: pick(composition.card.color) ?? composition.card.color }
      : null,
  };
}

export function selectCompositionCharacter(
  composition: SceneComposition,
  characterId: string | null,
  catalog: VisualCatalog,
): SceneComposition {
  if (characterId === null) {
    return {
      ...composition,
      character: null,
      angle: null,
      expression: null,
      pose: null,
      characterVariant: null,
      characterColorToken: null,
    };
  }
  const fields = getCharacterFieldOptions(catalog, characterId);
  const colorTokens = getCharacterColorTokens(catalog, characterId, composition.stylePack);
  const angle =
    composition.angle && fields.angles.includes(composition.angle)
      ? composition.angle
      : ((fields.angles[0] as Angle | undefined) ?? null);
  const expression =
    composition.expression && fields.expressions.includes(composition.expression)
      ? composition.expression
      : (fields.expressions[0] ?? null);
  const pose =
    composition.pose && fields.poses.includes(composition.pose)
      ? composition.pose
      : (fields.poses[0] ?? null);
  const characterVariant =
    composition.characterVariant && fields.variants.includes(composition.characterVariant)
      ? composition.characterVariant
      : (fields.variants[0] ?? null);
  const characterColorToken =
    composition.characterColorToken && colorTokens.includes(composition.characterColorToken)
      ? composition.characterColorToken
      : (colorTokens[0] ?? null);
  return {
    ...composition,
    character: characterId,
    angle,
    expression,
    pose,
    characterVariant,
    characterColorToken,
  };
}

/** Cambia la plantilla y elimina o normaliza lo que ya no admite su catálogo. */
export function changeCompositionTemplate(
  composition: SceneComposition,
  templateId: string,
  catalog: VisualCatalog,
): SceneComposition {
  const template = getTemplateById(catalog, templateId);
  const allowsNull = templateAllowsNullCharacter(template);
  const characterOptions = getCharacterOptions(template, catalog);

  let character = composition.character;
  if (character !== null && !characterOptions.includes(character)) {
    character = allowsNull ? null : (characterOptions[0] ?? null);
  } else if (character === null && !allowsNull) {
    character = characterOptions[0] ?? null;
  }

  let next: SceneComposition = { ...composition, template: templateId, character };
  if (character !== composition.character || (character === null && composition.character === null)) {
    next = selectCompositionCharacter(next, character, catalog);
  }

  const propSlots = getPropSlots(template, catalog);
  const seenSlots = new Set<string>();
  const validProps: PropPlacement[] = [];
  for (const placement of next.props) {
    const slot = propSlots.find((candidate) => candidate.name === placement.slot);
    if (!slot || !slot.accepts.includes(placement.id)) continue;
    if (seenSlots.has(slot.name)) continue;
    const lists = getPropOptionLists(catalog, placement.id, next.stylePack);
    const variant = lists.variants.includes(placement.variant)
      ? placement.variant
      : lists.variants[0];
    const angle = lists.angles.includes(placement.angle) ? placement.angle : lists.angles[0];
    const color = lists.colorTokens.includes(placement.color)
      ? placement.color
      : lists.colorTokens[0];
    if (!variant || !angle || !color) continue;
    seenSlots.add(slot.name);
    validProps.push({
      ...placement,
      variant,
      angle: angle as Angle,
      color,
    });
  }
  next = { ...next, props: toCompositionProps(validProps) };

  const cardOptions = getCardOptions(template, catalog);
  if (next.card) {
    if (!cardOptions.includes(next.card.id)) {
      const fallbackId = cardOptions[0];
      const fallback = fallbackId ? createDefaultCard(fallbackId, next.stylePack, catalog) : null;
      next = {
        ...next,
        card: fallback
          ? {
              ...fallback,
              headline: next.card.headline,
              body: next.card.body,
              badge: next.card.badge,
            }
          : null,
      };
    } else {
      const lists = getCardOptionLists(catalog, next.card.id, next.stylePack);
      const variant = lists.variants.includes(next.card.variant)
        ? next.card.variant
        : lists.variants[0];
      const color = lists.colorTokens.includes(next.card.color)
        ? next.card.color
        : lists.colorTokens[0];
      if (!variant || !color) {
        next = { ...next, card: null };
      } else {
        next = { ...next, card: { ...next.card, variant, color } };
      }
    }
  }

  return next;
}

const STYLE_PACK_TOKENS: Record<string, StylePackTokens> = {
  editorial,
  neobrutalism,
};

/** Mapa de colores de un Style Pack (integrado o importado en el catálogo). */
export function getStylePackColorMap(
  stylePackId: string,
  catalog?: VisualCatalog | null,
): Record<string, string> | null {
  const fromCatalog = catalog?.stylePacks.find((pack) => pack.id === stylePackId)?.colors;
  if (fromCatalog && Object.keys(fromCatalog).length > 0) return fromCatalog;
  const imported = IMPORTED_STYLE_PACK_COLORS.get(stylePackId);
  if (imported && Object.keys(imported).length > 0) return imported;
  const pack = STYLE_PACK_TOKENS[stylePackId];
  if (!pack) return null;
  return pack.colors as Record<string, string>;
}

/** Color real del token en el Style Pack activo, solo para la muestra visual. */
export function getTokenSwatchColor(
  stylePackId: string,
  token: string | null | undefined,
  catalog?: VisualCatalog | null,
): string | null {
  if (!token) return null;
  const colors = getStylePackColorMap(stylePackId, catalog);
  return colors?.[token] ?? null;
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((value, index) => deepEqual(value, b[index]));
  }
  if (typeof a === 'object' && a !== null && typeof b === 'object' && b !== null) {
    const aRecord = a as Record<string, unknown>;
    const bRecord = b as Record<string, unknown>;
    const aKeys = Object.keys(aRecord);
    const bKeys = Object.keys(bRecord);
    if (aKeys.length !== bKeys.length) return false;
    return aKeys.every((key) => deepEqual(aRecord[key], bRecord[key]));
  }
  return false;
}

/** Indica si el borrador local difiere de la escena persistida. */
export function isSceneDirty(saved: Scene, draft: Scene | null): boolean {
  if (!draft || draft.id !== saved.id) return false;
  return (
    saved.narration !== draft.narration ||
    saved.onScreenText !== draft.onScreenText ||
    saved.durationSec !== draft.durationSec ||
    !deepEqual(saved.composition, draft.composition)
  );
}
