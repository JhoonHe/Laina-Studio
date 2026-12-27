import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CaptionsViewer } from './CaptionsViewer';
import { SAMPLE_CAPTIONS } from './testFixtures';

describe('CaptionsViewer', () => {
  it('muestra palabra, tiempos y confianza en modo solo lectura', () => {
    const { container } = render(<CaptionsViewer captions={SAMPLE_CAPTIONS} />);

    expect(screen.getByText('Hola')).toBeInTheDocument();
    expect(screen.getByText('mundo')).toBeInTheDocument();
    expect(screen.getByText('0.10 s – 0.45 s')).toBeInTheDocument();
    expect(screen.getByText('0.50 s – 0.95 s')).toBeInTheDocument();
    expect(screen.getByText('confianza 0.98')).toBeInTheDocument();
    expect(screen.getAllByText(/confianza/)).toHaveLength(1);

    expect(container.querySelector('input, textarea, select, button')).toBeNull();
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
  });

  it('muestra un aviso cuando la escena no tiene subtítulos', () => {
    render(<CaptionsViewer captions={[]} />);
    expect(screen.getByText(/Sin subtítulos disponibles/)).toBeInTheDocument();
  });
});
