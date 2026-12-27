import React from 'react';
import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {HeadlineCard} from '../assets/cards';
import {Lumi} from '../assets/characters';
import {Lightbulb, Megaphone} from '../assets/props';
import {colorVar, tokensToCssVariables} from '../styles/tokens';
import type {StylePackTokens} from '../styles/tokens';
import {useLocalFonts} from './fonts';
import {getStylePack} from './style-registry';
import type {CaptionWord, Scene} from './types';

export const VERTICAL_EXPLAINER_TEMPLATE_ID = 'vertical-explainer';

export interface VerticalExplainerTemplateProps {
  scene: Scene;
}

const capOrClamp = {
  extrapolateLeft: 'clamp',
  extrapolateRight: 'clamp',
} as const;

export const groupCaptionWords = (
  words: CaptionWord[],
  maxWords = 5,
): CaptionWord[][] => {
  const lines: CaptionWord[][] = [];
  let current: CaptionWord[] = [];

  for (const word of words) {
    current.push(word);
    const closesSentence = /[.!?]$/.test(word.word);
    if (current.length >= maxWords || closesSentence) {
      lines.push(current);
      current = [];
    }
  }

  if (current.length > 0) {
    lines.push(current);
  }
  return lines;
};

const findCaptionLineIndex = (lines: CaptionWord[][], timeSec: number): number => {
  if (lines.length === 0) {
    return -1;
  }
  const active = lines.findIndex(
    (line) =>
      timeSec >= line[0].startSec && timeSec < line[line.length - 1].endSec,
  );
  if (active !== -1) {
    return active;
  }
  const upcoming = lines.findIndex((line) => timeSec < line[0].startSec);
  if (upcoming !== -1) {
    return upcoming;
  }
  return lines.length - 1;
};

const TextureLayer: React.FC<{tokens: StylePackTokens}> = ({tokens}) => {
  const {kind, color, opacity, tile, dotRadius} = tokens.texture;
  const patternId = `laina-texture-${tokens.id}`;

  return (
    <svg
      aria-hidden="true"
      width="1080"
      height="1920"
      viewBox="0 0 1080 1920"
      style={{
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'none',
      }}
    >
      <defs>
        <pattern id={patternId} width={tile} height={tile} patternUnits="userSpaceOnUse">
          {kind === 'halftone' ? (
            <>
              <circle cx={tile / 2} cy={tile / 2} r={dotRadius} fill={colorVar(color)} />
              <circle cx={0} cy={0} r={dotRadius * 0.55} fill={colorVar(color)} />
            </>
          ) : (
            <>
              <circle cx={tile * 0.3} cy={tile * 0.35} r={dotRadius} fill={colorVar(color)} />
              <circle cx={tile * 0.78} cy={tile * 0.82} r={dotRadius * 0.7} fill={colorVar(color)} />
              <line
                x1={0}
                y1={tile}
                x2={tile}
                y2={tile}
                stroke={colorVar(color)}
                strokeWidth={1}
              />
            </>
          )}
        </pattern>
      </defs>
      <rect width="1080" height="1920" fill={`url(#${patternId})`} opacity={opacity} />
    </svg>
  );
};

const HeaderPill: React.FC<{children: React.ReactNode; primary?: boolean}> = ({
  children,
  primary = false,
}) => (
  <div
    style={{
      display: 'inline-flex',
      alignItems: 'center',
      gap: 10,
      padding: primary ? '13px 24px 12px' : '12px 22px 11px',
      backgroundColor: primary ? 'var(--color-primary)' : 'var(--color-surface)',
      color: primary ? 'var(--color-surface)' : 'var(--color-ink)',
      border: 'var(--border-thin) solid var(--border-color)',
      borderRadius: 'var(--radius-pill)',
      boxShadow: 'var(--shadow-small)',
      fontFamily: 'var(--font-body)',
      fontWeight: 800,
      fontSize: 'var(--font-size-badge)',
      letterSpacing: '0.14em',
      textTransform: 'uppercase',
      lineHeight: 1,
      whiteSpace: 'nowrap',
    }}
  >
    {children}
  </div>
);

/**
 * Plantilla "vertical-explainer": ensambla personaje, props, tarjeta y subtítulos
 * palabra por palabra. Todo el movimiento depende de useCurrentFrame().
 */
export const VerticalExplainerTemplate: React.FC<VerticalExplainerTemplateProps> = ({
  scene,
}) => {
  useLocalFonts();
  const frame = useCurrentFrame();
  const {fps, durationInFrames, width, height} = useVideoConfig();

  const tokens = getStylePack(scene.composition.stylePack);
  const cssVariables = tokensToCssVariables(tokens);
  const composition = scene.composition;
  const timeSec = frame / fps;

  const headerEnter = interpolate(frame, [0, 12], [0, 1], {
    ...capOrClamp,
    easing: Easing.out(Easing.cubic),
  });
  const characterSpring = spring({
    frame: frame - 2,
    fps,
    config: {damping: 15, mass: 0.75, stiffness: 110},
  });
  const cardSpring = spring({
    frame: frame - 5,
    fps,
    config: {damping: 14, mass: 0.7, stiffness: 115},
  });
  const leftPropEnter = interpolate(frame, [7, 21], [0, 1], {
    ...capOrClamp,
    easing: Easing.out(Easing.back(1.4)),
  });
  const rightPropEnter = interpolate(frame, [10, 24], [0, 1], {
    ...capOrClamp,
    easing: Easing.out(Easing.back(1.4)),
  });
  const captionEnter = interpolate(frame, [3, 16], [0, 1], {
    ...capOrClamp,
    easing: Easing.out(Easing.cubic),
  });
  const progress = Math.min(1, Math.max(0, frame / Math.max(1, durationInFrames - 1)));

  const titleWords = scene.onScreenText.trim().split(/\s+/);
  const lastTitleWord = titleWords.pop() ?? scene.onScreenText;
  const leadTitle = titleWords.join(' ');

  const leftProp = composition.props.find((prop) => prop.slot === 'prop-left') ?? null;
  const rightProp = composition.props.find((prop) => prop.slot === 'prop-right') ?? null;
  const card = composition.card;

  const captions = scene.captions ?? [];
  const captionLines = groupCaptionWords(captions, 5);
  const captionLineIndex = findCaptionLineIndex(captionLines, timeSec);
  const activeCaptionLine = captionLineIndex >= 0 ? captionLines[captionLineIndex] : [];
  const lineStartFrame = activeCaptionLine[0]
    ? activeCaptionLine[0].startSec * fps
    : 0;
  const lineEnter = interpolate(frame, [lineStartFrame - 1, lineStartFrame + 7], [0, 1], {
    ...capOrClamp,
    easing: Easing.out(Easing.cubic),
  });

  const headingWeight = 'var(--weight-heading)' as unknown as number;
  const captionWeight = 'var(--weight-caption)' as unknown as number;

  return (
    <AbsoluteFill
      style={{
        ...cssVariables,
        backgroundColor: 'var(--color-background)',
        color: 'var(--color-ink)',
        fontFamily: 'var(--font-body)',
        overflow: 'hidden',
      }}
    >
      <TextureLayer tokens={tokens} />

      {/* Forma decorativa detrás del personaje */}
      <div
        style={{
          position: 'absolute',
          left: 24,
          top: 688,
          width: 580,
          height: 580,
          borderRadius: '50%',
          backgroundColor: 'var(--color-highlight)',
          border: 'var(--border-card-width) solid var(--border-color)',
          boxShadow: 'var(--shadow-card)',
        }}
      />

      {/* Cabecera */}
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          top: 54,
          display: 'flex',
          flexDirection: 'column',
          gap: 26,
          opacity: headerEnter,
          transform: `translateY(${(1 - headerEnter) * -18}px)`,
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 20,
          }}
        >
          <HeaderPill primary>LAINA STUDIO</HeaderPill>
          <HeaderPill>
            <span
              style={{
                display: 'inline-block',
                width: 13,
                height: 13,
                borderRadius: '50%',
                backgroundColor: 'var(--color-primary)',
                border: 'var(--border-thin) solid var(--border-color)',
              }}
            />
            {tokens.label}
          </HeaderPill>
        </div>

        <h1
          style={{
            margin: 0,
            fontFamily: 'var(--font-heading)',
            fontWeight: headingWeight,
            fontSize: 'var(--font-size-title)',
            lineHeight: 'var(--leading-heading)' as unknown as number,
            letterSpacing: 'var(--tracking-heading)',
            color: 'var(--color-ink)',
          }}
        >
          {leadTitle ? `${leadTitle} ` : ''}
          <span style={{color: 'var(--color-primary)'}}>{lastTitleWord}</span>
        </h1>

        <div
          style={{
            width: 150,
            height: 16,
            borderRadius: 'var(--radius-pill)',
            backgroundColor: 'var(--color-accent)',
            border: 'var(--border-thin) solid var(--border-color)',
          }}
        />
      </div>

      {/* Personaje */}
      {composition.character === 'lumi' ? (
        <div
          style={{
            position: 'absolute',
            left: 42,
            top: 714,
            width: 536,
            height: 742,
            opacity: Math.min(1, characterSpring),
            transform: `translateY(${(1 - characterSpring) * 26}px)`,
          }}
        >
          <Lumi
            angle={composition.angle ?? 'front'}
            expression={composition.expression}
            pose={composition.pose}
            variant={composition.characterVariant}
            color={composition.characterColorToken}
          />
        </div>
      ) : null}

      {/* Prop izquierdo */}
      {leftProp ? (
        <div
          style={{
            position: 'absolute',
            left: 30,
            top: 520,
            width: 198,
            height: 238,
            opacity: Math.min(1, Math.max(0, leftPropEnter)),
            transform: `translateY(${(1 - Math.min(1, Math.max(0, leftPropEnter))) * 18}px)`,
          }}
        >
          {leftProp.id === 'lightbulb' ? (
            <Lightbulb angle={leftProp.angle} color={leftProp.color} variant={leftProp.variant} />
          ) : leftProp.id === 'megaphone' ? (
            <Megaphone angle={leftProp.angle} color={leftProp.color} variant={leftProp.variant} />
          ) : null}
        </div>
      ) : null}

      {/* Prop derecho */}
      {rightProp ? (
        <div
          style={{
            position: 'absolute',
            left: 636,
            top: 1068,
            width: 356,
            height: 286,
            opacity: Math.min(1, Math.max(0, rightPropEnter)),
            transform: `translateY(${(1 - Math.min(1, Math.max(0, rightPropEnter))) * 18}px)`,
          }}
        >
          {rightProp.id === 'megaphone' ? (
            <Megaphone angle={rightProp.angle} color={rightProp.color} variant={rightProp.variant} />
          ) : rightProp.id === 'lightbulb' ? (
            <Lightbulb angle={rightProp.angle} color={rightProp.color} variant={rightProp.variant} />
          ) : null}
        </div>
      ) : null}

      {/* Tarjeta gráfica */}
      {card && card.id === 'headline-card' ? (
        <div
          style={{
            position: 'absolute',
            left: 572,
            top: 520,
            width: 446,
            opacity: Math.min(1, cardSpring),
            transform: `translateY(${(1 - cardSpring) * 22}px) rotate(${(1 - cardSpring) * -2}deg)`,
          }}
        >
          <HeadlineCard
            variant={card.variant}
            color={card.color}
            headline={card.headline}
            body={card.body}
            badge={card.badge}
          />
        </div>
      ) : null}

      {/* Subtítulos palabra por palabra */}
      {captions.length > 0 ? (
        <div
          style={{
            position: 'absolute',
            left: 64,
            right: 64,
            top: 1504,
            minHeight: 206,
            boxSizing: 'border-box',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '44px 40px 34px',
            backgroundColor: 'var(--color-surface)',
            border: 'var(--border-card-width) solid var(--border-color)',
            borderRadius: 'var(--radius-card)',
            boxShadow: 'var(--shadow-card)',
            opacity: captionEnter,
            transform: `translateY(${(1 - captionEnter) * 26}px)`,
          }}
        >
          <div
            style={{
              position: 'absolute',
              top: -20,
              left: 34,
              padding: '8px 18px 7px',
              backgroundColor: 'var(--color-primary)',
              color: 'var(--color-surface)',
              border: 'var(--border-thin) solid var(--border-color)',
              borderRadius: 'var(--radius-pill)',
              boxShadow: 'var(--shadow-small)',
              fontFamily: 'var(--font-body)',
              fontWeight: 800,
              fontSize: 'var(--font-size-badge)',
              letterSpacing: '0.14em',
              lineHeight: 1,
            }}
          >
            SUBTÍTULOS
          </div>

          <div
            style={{
              width: '100%',
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '10px 12px',
              opacity: lineEnter,
              transform: `translateY(${(1 - lineEnter) * 16}px)`,
            }}
          >
            {activeCaptionLine.map((captionWord) => {
              const isActive =
                timeSec >= captionWord.startSec && timeSec < captionWord.endSec;
              const isSpoken = timeSec >= captionWord.endSec;
              const wordDuration = Math.max(0.05, captionWord.endSec - captionWord.startSec);
              const wordProgress = Math.min(
                1,
                Math.max(0, (timeSec - captionWord.startSec) / wordDuration),
              );
              const activePop = isActive
                ? 1 + Math.sin(wordProgress * Math.PI) * 0.07
                : 1;

              return (
                <span
                  key={`${captionWord.word}-${captionWord.startSec}`}
                  style={{
                    display: 'inline-block',
                    whiteSpace: 'nowrap',
                    fontFamily: 'var(--font-caption)',
                    fontWeight: captionWeight,
                    fontSize: 'var(--font-size-caption)',
                    lineHeight: 'var(--leading-caption)' as unknown as number,
                    letterSpacing: 'var(--tracking-caption)',
                    padding: '4px 14px 8px',
                    backgroundColor: isActive ? 'var(--color-primary)' : 'transparent',
                    color: isActive
                      ? 'var(--color-surface)'
                      : isSpoken
                        ? 'var(--color-ink)'
                        : 'var(--color-muted)',
                    border: isActive
                      ? 'var(--border-thin) solid var(--border-color)'
                      : 'var(--border-thin) solid transparent',
                    borderRadius: 'var(--radius-pill)',
                    boxShadow: isActive ? 'var(--shadow-small)' : 'none',
                    transform: isActive
                      ? `translateY(-4px) scale(${activePop})`
                      : 'translateY(0px) scale(1)',
                  }}
                >
                  {captionWord.word}
                </span>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Pie y barra de progreso */}
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          bottom: 86,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 20,
          fontFamily: 'var(--font-body)',
          fontWeight: 700,
          fontSize: 'var(--font-size-small)',
          letterSpacing: '0.08em',
          textTransform: 'uppercase',
          color: 'var(--color-ink)',
          opacity: 0.82,
        }}
      >
        <span>Laina Studio · Demo visual</span>
        <span>{`${width}×${height} · ${fps} fps`}</span>
      </div>
      <div
        style={{
          position: 'absolute',
          left: 64,
          right: 64,
          bottom: 54,
          height: 14,
          boxSizing: 'border-box',
          backgroundColor: 'var(--color-surface)',
          border: 'var(--border-thin) solid var(--border-color)',
          borderRadius: 'var(--radius-pill)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: `${Math.max(0.02, progress) * 100}%`,
            height: '100%',
            backgroundColor: 'var(--color-primary)',
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
