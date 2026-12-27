import { useMemo } from 'react';
import type { CatalogResponse } from '../../api/client';
import type {
  Angle,
  CardSpec,
  PropPlacement,
  SceneComposition,
} from '../../types/storyboard.generated';
import {
  changeCompositionStylePack,
  changeCompositionTemplate,
  createDefaultCard,
  createDefaultPropPlacement,
  getCardOptionLists,
  getCardOptions,
  getCharacterColorTokens,
  getCharacterFieldOptions,
  getCharacterOptions,
  getPropOptionLists,
  getPropSlots,
  getTemplateById,
  getTokenSwatchColor,
  parseCatalog,
  selectCompositionCharacter,
  templateAllowsNullCharacter,
  toCompositionProps,
} from './catalog';

export interface CompositionFieldsProps {
  composition: SceneComposition;
  catalog: CatalogResponse | null;
  onChange: (composition: SceneComposition) => void;
  disabled?: boolean;
}

const SELECT_CLASS =
  'mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 disabled:opacity-60';
const LABEL_CLASS = 'block text-xs font-medium text-slate-300';

function TokenSwatch({
  stylePackId,
  token,
}: {
  stylePackId: string;
  token: string | null | undefined;
}) {
  if (!token) return null;
  const color = getTokenSwatchColor(stylePackId, token);
  return (
    <span
      role="img"
      aria-label={`Muestra de color ${token}`}
      title={`Token de color: ${token}`}
      className="inline-block h-5 w-5 shrink-0 rounded border border-slate-500"
      style={color ? { backgroundColor: color } : undefined}
    />
  );
}

export function CompositionFields({
  composition,
  catalog,
  onChange,
  disabled = false,
}: CompositionFieldsProps) {
  const visual = useMemo(() => parseCatalog(catalog), [catalog]);

  if (!catalog) {
    return (
      <div
        role="note"
        className="rounded-md border border-amber-500/60 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
      >
        El catálogo visual no está disponible (`GET /catalog`). No se pueden editar los campos de
        composición hasta recibirlo.
      </div>
    );
  }

  const template = getTemplateById(visual, composition.template);
  const stylePackKnown = visual.stylePacks.some((pack) => pack.id === composition.stylePack);
  const characterOptions = getCharacterOptions(template, visual);
  const allowsNullCharacter = templateAllowsNullCharacter(template);
  const characterSelectable = characterOptions.includes(composition.character ?? '');
  const characterValue = characterSelectable ? (composition.character ?? '') : '';
  const characterFieldOptions = getCharacterFieldOptions(visual, composition.character);
  const characterColorTokens = getCharacterColorTokens(
    visual,
    composition.character,
    composition.stylePack,
  );
  const propSlots = getPropSlots(template, visual);
  const cardOptions = getCardOptions(template, visual);
  const card = composition.card;

  function handleStylePackChange(nextStylePack: string) {
    onChange(changeCompositionStylePack(composition, nextStylePack, visual));
  }

  function handleTemplateChange(nextTemplateId: string) {
    onChange(changeCompositionTemplate(composition, nextTemplateId, visual));
  }

  function handleCharacterChange(value: string) {
    onChange(selectCompositionCharacter(composition, value === '' ? null : value, visual));
  }

  function updateProp(slotName: string, patch: Partial<PropPlacement>) {
    onChange({
      ...composition,
      props: toCompositionProps(
        composition.props.map((placement) =>
          placement.slot === slotName ? { ...placement, ...patch } : placement,
        ),
      ),
    });
  }

  function handlePropSelect(slotName: string, propId: string, accepts: string[]) {
    const remaining = composition.props.filter((placement) => placement.slot !== slotName);
    if (propId === '') {
      onChange({ ...composition, props: toCompositionProps(remaining) });
      return;
    }
    if (!accepts.includes(propId)) return;
    const placement = createDefaultPropPlacement(slotName, propId, composition.stylePack, visual);
    onChange({
      ...composition,
      props: toCompositionProps(placement ? [...remaining, placement] : remaining),
    });
  }

  function handleToggleCard(checked: boolean) {
    if (!checked) {
      onChange({ ...composition, card: null });
      return;
    }
    const firstCardId = cardOptions[0];
    if (!firstCardId) return;
    const created = createDefaultCard(firstCardId, composition.stylePack, visual);
    if (created) onChange({ ...composition, card: created });
  }

  function updateCard(patch: Partial<CardSpec>) {
    if (!card) return;
    onChange({ ...composition, card: { ...card, ...patch } });
  }

  function handleCardIdChange(nextCardId: string) {
    if (!card || !cardOptions.includes(nextCardId)) return;
    const replacement = createDefaultCard(nextCardId, composition.stylePack, visual);
    if (!replacement) return;
    onChange({
      ...composition,
      card: {
        ...replacement,
        headline: card.headline,
        body: card.body,
        badge: card.badge,
      },
    });
  }

  const cardLists = card ? getCardOptionLists(visual, card.id, composition.stylePack) : null;
  const cardIdValue = card && cardOptions.includes(card.id) ? card.id : '';
  const cardVariantValue =
    card && cardLists?.variants.includes(card.variant) ? card.variant : '';
  const cardColorValue =
    card && cardLists?.colorTokens.includes(card.color) ? card.color : '';

  return (
    <div className="space-y-5">
      <p className="text-xs text-slate-400">
        Todos los IDs, variantes, ángulos y tokens de color provienen de `GET /catalog`. No hay
        campos libres de color ni de assets.
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="composition-style-pack" className={LABEL_CLASS}>
            Style Pack (stylePack)
          </label>
          <select
            id="composition-style-pack"
            value={stylePackKnown ? composition.stylePack : ''}
            disabled={disabled || visual.stylePacks.length === 0}
            onChange={(event) => handleStylePackChange(event.target.value)}
            className={SELECT_CLASS}
          >
            {!stylePackKnown ? (
              <option value="" disabled>
                Selecciona un Style Pack…
              </option>
            ) : null}
            {visual.stylePacks.map((stylePack) => (
              <option key={stylePack.id} value={stylePack.id}>
                {stylePack.label} ({stylePack.id})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-template" className={LABEL_CLASS}>
            Plantilla (template)
          </label>
          <select
            id="composition-template"
            value={template ? composition.template : ''}
            disabled={disabled || visual.templates.length === 0}
            onChange={(event) => handleTemplateChange(event.target.value)}
            className={SELECT_CLASS}
          >
            {!template ? (
              <option value="" disabled>
                Selecciona una plantilla…
              </option>
            ) : null}
            {visual.templates.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-character" className={LABEL_CLASS}>
            Personaje (character)
          </label>
          <select
            id="composition-character"
            value={characterValue}
            disabled={disabled || (characterOptions.length === 0 && !allowsNullCharacter)}
            onChange={(event) => handleCharacterChange(event.target.value)}
            className={SELECT_CLASS}
          >
            {!allowsNullCharacter && !characterSelectable ? (
              <option value="" disabled>
                Selecciona un personaje…
              </option>
            ) : null}
            {allowsNullCharacter ? (
              <option value="">Sin personaje (null)</option>
            ) : null}
            {characterOptions.map((characterId) => (
              <option key={characterId} value={characterId}>
                {characterId}
              </option>
            ))}
            {!allowsNullCharacter &&
            composition.character !== null &&
            !characterSelectable ? (
              <option value={composition.character} disabled>
                {composition.character} (no admitido por la plantilla)
              </option>
            ) : null}
          </select>
        </div>

        <div>
          <label htmlFor="composition-angle" className={LABEL_CLASS}>
            Ángulo (angle)
          </label>
          <select
            id="composition-angle"
            value={
              composition.angle && characterFieldOptions.angles.includes(composition.angle)
                ? composition.angle
                : ''
            }
            disabled={disabled || composition.character === null}
            onChange={(event) =>
              onChange({
                ...composition,
                angle: event.target.value === '' ? null : (event.target.value as Angle),
              })
            }
            className={SELECT_CLASS}
          >
            <option value="">Sin ángulo (null)</option>
            {characterFieldOptions.angles.map((angle) => (
              <option key={angle} value={angle}>
                {angle}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-expression" className={LABEL_CLASS}>
            Expresión (expression)
          </label>
          <select
            id="composition-expression"
            value={
              composition.expression &&
              characterFieldOptions.expressions.includes(composition.expression)
                ? composition.expression
                : ''
            }
            disabled={disabled || composition.character === null}
            onChange={(event) =>
              onChange({
                ...composition,
                expression: event.target.value === '' ? null : event.target.value,
              })
            }
            className={SELECT_CLASS}
          >
            <option value="">Sin expresión (null)</option>
            {characterFieldOptions.expressions.map((expression) => (
              <option key={expression} value={expression}>
                {expression}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-pose" className={LABEL_CLASS}>
            Pose (pose)
          </label>
          <select
            id="composition-pose"
            value={
              composition.pose && characterFieldOptions.poses.includes(composition.pose)
                ? composition.pose
                : ''
            }
            disabled={disabled || composition.character === null}
            onChange={(event) =>
              onChange({
                ...composition,
                pose: event.target.value === '' ? null : event.target.value,
              })
            }
            className={SELECT_CLASS}
          >
            <option value="">Sin pose (null)</option>
            {characterFieldOptions.poses.map((pose) => (
              <option key={pose} value={pose}>
                {pose}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-character-variant" className={LABEL_CLASS}>
            Variante del personaje (characterVariant)
          </label>
          <select
            id="composition-character-variant"
            value={
              composition.characterVariant &&
              characterFieldOptions.variants.includes(composition.characterVariant)
                ? composition.characterVariant
                : ''
            }
            disabled={disabled || composition.character === null}
            onChange={(event) =>
              onChange({
                ...composition,
                characterVariant: event.target.value === '' ? null : event.target.value,
              })
            }
            className={SELECT_CLASS}
          >
            <option value="">Sin variante (null)</option>
            {characterFieldOptions.variants.map((variant) => (
              <option key={variant} value={variant}>
                {variant}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="composition-character-color" className={LABEL_CLASS}>
            Color del personaje (characterColorToken)
          </label>
          <div className="mt-1 flex items-center gap-2">
            <select
              id="composition-character-color"
              value={
                composition.characterColorToken &&
                characterColorTokens.includes(composition.characterColorToken)
                  ? composition.characterColorToken
                  : ''
              }
              disabled={disabled || composition.character === null}
              onChange={(event) =>
                onChange({
                  ...composition,
                  characterColorToken: event.target.value === '' ? null : event.target.value,
                })
              }
              className={`${SELECT_CLASS} mt-0 flex-1`}
            >
              <option value="">Sin color (null)</option>
              {characterColorTokens.map((token) => (
                <option key={token} value={token}>
                  {token}
                </option>
              ))}
            </select>
            <TokenSwatch stylePackId={composition.stylePack} token={composition.characterColorToken} />
          </div>
        </div>
      </div>

      <fieldset className="rounded-lg border border-slate-700 p-3">
        <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-300">
          Props por slot de plantilla
        </legend>
        {propSlots.length === 0 ? (
          <p className="text-xs text-slate-400">
            La plantilla seleccionada no define slots de props en el catálogo.
          </p>
        ) : (
          <div className="space-y-3">
            {propSlots.map((slot) => {
              const placement = composition.props.find(
                (candidate) =>
                  candidate.slot === slot.name && slot.accepts.includes(candidate.id),
              );
              const lists = placement
                ? getPropOptionLists(visual, placement.id, composition.stylePack)
                : null;
              return (
                <div
                  key={slot.name}
                  className="rounded-md border border-slate-800 bg-slate-950/40 p-2"
                >
                  <div className="grid gap-2 sm:grid-cols-2">
                    <div>
                      <label htmlFor={`prop-slot-${slot.name}`} className={LABEL_CLASS}>
                        Prop en slot {slot.name}
                        {slot.required ? ' (obligatorio)' : ''}
                      </label>
                      <select
                        id={`prop-slot-${slot.name}`}
                        value={placement?.id ?? ''}
                        disabled={disabled || slot.accepts.length === 0}
                        onChange={(event) =>
                          handlePropSelect(slot.name, event.target.value, slot.accepts)
                        }
                        className={SELECT_CLASS}
                      >
                        <option value="">Sin prop</option>
                        {slot.accepts.map((propId) => (
                          <option key={propId} value={propId}>
                            {propId}
                          </option>
                        ))}
                      </select>
                    </div>

                    {placement && lists ? (
                      <>
                        <div>
                          <label
                            htmlFor={`prop-variant-${slot.name}`}
                            className={LABEL_CLASS}
                          >
                            Variante de {placement.id} ({slot.name})
                          </label>
                          <select
                            id={`prop-variant-${slot.name}`}
                            value={
                              lists.variants.includes(placement.variant)
                                ? placement.variant
                                : ''
                            }
                            disabled={disabled || lists.variants.length === 0}
                            onChange={(event) =>
                              updateProp(slot.name, { variant: event.target.value })
                            }
                            className={SELECT_CLASS}
                          >
                            {!lists.variants.includes(placement.variant) ? (
                              <option value="" disabled>
                                Selecciona una variante…
                              </option>
                            ) : null}
                            {lists.variants.map((variant) => (
                              <option key={variant} value={variant}>
                                {variant}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div>
                          <label
                            htmlFor={`prop-angle-${slot.name}`}
                            className={LABEL_CLASS}
                          >
                            Ángulo de {placement.id} ({slot.name})
                          </label>
                          <select
                            id={`prop-angle-${slot.name}`}
                            value={
                              lists.angles.includes(placement.angle) ? placement.angle : ''
                            }
                            disabled={disabled || lists.angles.length === 0}
                            onChange={(event) =>
                              updateProp(slot.name, {
                                angle: event.target.value as Angle,
                              })
                            }
                            className={SELECT_CLASS}
                          >
                            {!lists.angles.includes(placement.angle) ? (
                              <option value="" disabled>
                                Selecciona un ángulo…
                              </option>
                            ) : null}
                            {lists.angles.map((angle) => (
                              <option key={angle} value={angle}>
                                {angle}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div>
                          <label
                            htmlFor={`prop-color-${slot.name}`}
                            className={LABEL_CLASS}
                          >
                            Color de {placement.id} ({slot.name})
                          </label>
                          <div className="mt-1 flex items-center gap-2">
                            <select
                              id={`prop-color-${slot.name}`}
                              value={
                                lists.colorTokens.includes(placement.color)
                                  ? placement.color
                                  : ''
                              }
                              disabled={disabled || lists.colorTokens.length === 0}
                              onChange={(event) =>
                                updateProp(slot.name, { color: event.target.value })
                              }
                              className={`${SELECT_CLASS} mt-0 flex-1`}
                            >
                              {!lists.colorTokens.includes(placement.color) ? (
                                <option value="" disabled>
                                  Selecciona un token…
                                </option>
                              ) : null}
                              {lists.colorTokens.map((token) => (
                                <option key={token} value={token}>
                                  {token}
                                </option>
                              ))}
                            </select>
                            <TokenSwatch
                              stylePackId={composition.stylePack}
                              token={placement.color}
                            />
                          </div>
                        </div>
                      </>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </fieldset>

      <fieldset className="rounded-lg border border-slate-700 p-3">
        <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-300">
          Tarjeta opcional (card)
        </legend>
        <label className="inline-flex items-center gap-2 text-sm text-slate-200">
          <input
            type="checkbox"
            checked={card !== null}
            disabled={
              disabled ||
              (!card &&
                (cardOptions.length === 0 ||
                  createDefaultCard(cardOptions[0], composition.stylePack, visual) === null))
            }
            onChange={(event) => handleToggleCard(event.target.checked)}
          />
          Incluir tarjeta en la escena
        </label>

        {card ? (
          <div className="mt-3 space-y-3">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="composition-card-id" className={LABEL_CLASS}>
                  Tarjeta (card.id)
                </label>
                <select
                  id="composition-card-id"
                  value={cardIdValue}
                  disabled={disabled || cardOptions.length === 0}
                  onChange={(event) => handleCardIdChange(event.target.value)}
                  className={SELECT_CLASS}
                >
                  {cardIdValue === '' ? (
                    <option value="" disabled>
                      Selecciona una tarjeta…
                    </option>
                  ) : null}
                  {cardOptions.map((cardId) => (
                    <option key={cardId} value={cardId}>
                      {cardId}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="composition-card-variant" className={LABEL_CLASS}>
                  Variante de tarjeta (card.variant)
                </label>
                <select
                  id="composition-card-variant"
                  value={cardVariantValue}
                  disabled={disabled || (cardLists?.variants.length ?? 0) === 0}
                  onChange={(event) => updateCard({ variant: event.target.value })}
                  className={SELECT_CLASS}
                >
                  {cardVariantValue === '' ? (
                    <option value="" disabled>
                      Selecciona una variante…
                    </option>
                  ) : null}
                  {(cardLists?.variants ?? []).map((variant) => (
                    <option key={variant} value={variant}>
                      {variant}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="composition-card-color" className={LABEL_CLASS}>
                  Color de tarjeta (card.color)
                </label>
                <div className="mt-1 flex items-center gap-2">
                  <select
                    id="composition-card-color"
                    value={cardColorValue}
                    disabled={disabled || (cardLists?.colorTokens.length ?? 0) === 0}
                    onChange={(event) => updateCard({ color: event.target.value })}
                    className={`${SELECT_CLASS} mt-0 flex-1`}
                  >
                    {cardColorValue === '' ? (
                      <option value="" disabled>
                        Selecciona un token…
                      </option>
                    ) : null}
                    {(cardLists?.colorTokens ?? []).map((token) => (
                      <option key={token} value={token}>
                        {token}
                      </option>
                    ))}
                  </select>
                  <TokenSwatch stylePackId={composition.stylePack} token={card.color} />
                </div>
              </div>
            </div>

            <div>
              <label htmlFor="composition-card-headline" className={LABEL_CLASS}>
                Titular de tarjeta (card.headline)
              </label>
              <input
                id="composition-card-headline"
                type="text"
                value={card.headline}
                maxLength={120}
                disabled={disabled}
                onChange={(event) => updateCard({ headline: event.target.value })}
                className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="composition-card-body" className={LABEL_CLASS}>
                  Texto de tarjeta (card.body)
                </label>
                <textarea
                  id="composition-card-body"
                  value={card.body ?? ''}
                  maxLength={240}
                  rows={2}
                  disabled={disabled}
                  onChange={(event) =>
                    updateCard({ body: event.target.value === '' ? null : event.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
                />
              </div>

              <div>
                <label htmlFor="composition-card-badge" className={LABEL_CLASS}>
                  Etiqueta de tarjeta (card.badge)
                </label>
                <input
                  id="composition-card-badge"
                  type="text"
                  value={card.badge ?? ''}
                  maxLength={40}
                  disabled={disabled}
                  onChange={(event) =>
                    updateCard({ badge: event.target.value === '' ? null : event.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-slate-600 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
                />
              </div>
            </div>
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-400">
            Sin tarjeta superpuesta. Puedes activarla si la plantilla y el catálogo lo permiten.
          </p>
        )}
      </fieldset>
    </div>
  );
}
