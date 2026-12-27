import {useEffect, useState} from 'react';
import {continueRender, delayRender, staticFile} from 'remotion';

interface LocalFontFace {
  family: string;
  file: string;
  weight: string;
  loadDescriptor: string;
}

const LOCAL_FONTS: LocalFontFace[] = [
  {
    family: 'Fraunces',
    file: 'fonts/fraunces-latin-var.woff2',
    weight: '600 800',
    loadDescriptor: '700 48px "Fraunces"',
  },
  {
    family: 'DM Sans',
    file: 'fonts/dm-sans-latin-var.woff2',
    weight: '400 800',
    loadDescriptor: '700 48px "DM Sans"',
  },
  {
    family: 'Archivo Black',
    file: 'fonts/archivo-black-latin.woff2',
    weight: '400',
    loadDescriptor: '400 48px "Archivo Black"',
  },
];

const buildFontCss = (): string =>
  LOCAL_FONTS.map(
    (font) => `@font-face {
  font-family: "${font.family}";
  src: url("${staticFile(font.file)}") format("woff2");
  font-weight: ${font.weight};
  font-style: normal;
  font-display: block;
}`,
  ).join('\n');

/** Carga las fuentes locales empaquetadas en public/fonts antes de capturar cualquier fotograma. */
export const useLocalFonts = (): void => {
  const [handle] = useState(() =>
    delayRender('Cargando fuentes locales de Laina Studio'),
  );

  useEffect(() => {
    const style = document.createElement('style');
    style.dataset.lainaFonts = 'local';
    style.textContent = buildFontCss();
    document.head.appendChild(style);

    const loads = LOCAL_FONTS.map((font) =>
      document.fonts.load(font.loadDescriptor, 'Laina ideas ¿Por qué?'),
    );

    Promise.all(loads)
      .then(() => document.fonts.ready)
      .then(() => continueRender(handle))
      .catch(() => continueRender(handle));

    return () => {
      style.remove();
    };
  }, [handle]);
};
