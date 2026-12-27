import { useState } from 'react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { CatalogResponse } from '../../api/client';
import type { SceneComposition } from '../../types/storyboard.generated';
import { CompositionFields } from './CompositionFields';

const CUSTOM_CATALOG = {
  schema_version: '1.0.0',
  stylePacks: [
    {
      id: 'editorial',
      label: 'Editorial',
      colorTokens: ['primary', 'ink'],
      angles: ['front', 'side'],
    },
  ],
  templates: [
    {
      id: 'flex-template',
      description: 'Plantilla con personaje opcional, prop-left y tarjeta.',
      slots: {
        character: { required: false, accepts: ['lumi'] },
        'prop-left': { required: false, accepts: ['lightbulb'] },
        card: { required: false, accepts: ['headline-card'] },
        captions: { required: false, mode: 'word-by-word' },
      },
    },
    {
      id: 'strict-template',
      description: 'Plantilla con personaje obligatorio y prop-right.',
      slots: {
        character: { required: true, accepts: ['lumi'] },
        'prop-right': { required: false, accepts: ['megaphone'] },
      },
    },
  ],
  characters: [
    {
      id: 'lumi',
      angles: ['front', 'side'],
      expressions: ['neutral', 'happy'],
      poses: ['standing'],
      variants: ['classic'],
      colorTokens: ['primary', 'ink'],
    },
  ],
  props: [
    {
      id: 'lightbulb',
      angles: ['front'],
      variants: ['classic'],
      colorTokens: ['primary'],
    },
    {
      id: 'megaphone',
      angles: ['side'],
      variants: ['bold'],
      colorTokens: ['ink'],
    },
  ],
  cards: [
    {
      id: 'headline-card',
      variants: ['note'],
      colorTokens: ['primary'],
    },
  ],
  colorTokens: ['primary', 'ink'],
  angles: ['front', 'side'],
  expressions: ['neutral', 'happy'],
  poses: ['standing'],
} as unknown as CatalogResponse;

const INITIAL_COMPOSITION: SceneComposition = {
  stylePack: 'editorial',
  template: 'flex-template',
  character: null,
  angle: null,
  expression: null,
  pose: null,
  characterVariant: null,
  characterColorToken: null,
  props: [] as SceneComposition['props'],
  card: null,
};

function Harness() {
  const [composition, setComposition] = useState<SceneComposition>(INITIAL_COMPOSITION);
  return (
    <CompositionFields
      composition={composition}
      catalog={CUSTOM_CATALOG}
      onChange={setComposition}
    />
  );
}

function optionValues(select: HTMLElement): string[] {
  return Array.from((select as HTMLSelectElement).options).map((option) => option.value);
}

describe('CompositionFields — restricción estricta a GET /catalog', () => {
  it('ofrece solo IDs, variantes, ángulos y tokens del catálogo, sin campos libres de color', async () => {
    const user = userEvent.setup();
    const { container } = render(<Harness />);

    // Cero inputs de color libre.
    expect(container.querySelector('input[type="color"]')).toBeNull();
    expect(screen.queryByLabelText(/hexadecimal|#hex|color libre/i)).toBeNull();

    const styleSelect = screen.getByLabelText('Style Pack (stylePack)');
    expect(optionValues(styleSelect)).toEqual(['editorial']);

    const templateSelect = screen.getByLabelText('Plantilla (template)');
    expect(optionValues(templateSelect)).toEqual(['flex-template', 'strict-template']);

    const characterSelect = screen.getByLabelText('Personaje (character)');
    expect(optionValues(characterSelect)).toEqual(['', 'lumi']);
    expect(within(characterSelect).getByRole('option', { name: /Sin personaje \(null\)/ })).toBeInTheDocument();

    // Al elegir personaje, los tokens de color salen únicamente del Style Pack / catálogo.
    await user.selectOptions(characterSelect, 'lumi');
    const colorSelect = screen.getByLabelText('Color del personaje (characterColorToken)');
    expect(optionValues(colorSelect)).toEqual(['', 'primary', 'ink']);
    for (const option of Array.from((colorSelect as HTMLSelectElement).options)) {
      expect(option.value.startsWith('#')).toBe(false);
    }
    expect(
      within(colorSelect)
        .getAllByRole('option')
        .some((option) => option.textContent?.includes('#')),
    ).toBe(false);
    expect(screen.getByRole('img', { name: 'Muestra de color primary' })).toBeInTheDocument();

    // Los props se derivan dinámicamente de template.slots.
    const propLeft = screen.getByLabelText('Prop en slot prop-left');
    expect(optionValues(propLeft)).toEqual(['', 'lightbulb']);
    expect(screen.queryByLabelText(/Prop en slot prop-right/)).not.toBeInTheDocument();

    await user.selectOptions(propLeft, 'lightbulb');
    expect(screen.getByLabelText('Variante de lightbulb (prop-left)')).toHaveValue('classic');
    expect(screen.getByLabelText('Ángulo de lightbulb (prop-left)')).toHaveValue('front');
    const propColor = screen.getByLabelText('Color de lightbulb (prop-left)');
    expect(optionValues(propColor)).toEqual(['primary']);

    // Tarjeta opcional: id, variante y color desde catálogo; textos con límites del esquema.
    await user.click(screen.getByLabelText('Incluir tarjeta en la escena'));
    const cardId = screen.getByLabelText('Tarjeta (card.id)');
    expect(optionValues(cardId)).toEqual(['headline-card']);
    const cardVariant = screen.getByLabelText('Variante de tarjeta (card.variant)');
    expect(optionValues(cardVariant)).toEqual(['note']);
    const cardColor = screen.getByLabelText('Color de tarjeta (card.color)');
    expect(optionValues(cardColor)).toEqual(['primary']);

    const headline = screen.getByLabelText('Titular de tarjeta (card.headline)');
    expect(headline).toHaveAttribute('maxlength', '120');
    await user.type(headline, 'Dato clave');
    expect(headline).toHaveValue('Dato clave');
    expect(screen.getByLabelText('Texto de tarjeta (card.body)')).toHaveAttribute('maxlength', '240');
    expect(screen.getByLabelText('Etiqueta de tarjeta (card.badge)')).toHaveAttribute('maxlength', '40');

    // Cambiar de plantilla recalcula slots de props, tarjeta y si el personaje admite null.
    await user.selectOptions(templateSelect, 'strict-template');
    const strictCharacter = screen.getByLabelText('Personaje (character)');
    expect(within(strictCharacter).queryByRole('option', { name: /Sin personaje/ })).toBeNull();
    expect(strictCharacter).toHaveValue('lumi');
    expect(screen.queryByLabelText(/Prop en slot prop-left/)).not.toBeInTheDocument();
    expect(screen.getByLabelText('Prop en slot prop-right')).toBeInTheDocument();
    expect(screen.getByLabelText('Incluir tarjeta en la escena')).toBeDisabled();
  });

  it('muestra aviso y no ofrece campos si falta GET /catalog', () => {
    const { container } = render(
      <CompositionFields
        composition={INITIAL_COMPOSITION}
        catalog={null}
        onChange={() => undefined}
      />,
    );
    expect(screen.getByText(/El catálogo visual no está disponible/)).toBeInTheDocument();
    expect(container.querySelectorAll('select, input, textarea')).toHaveLength(0);
  });
});
