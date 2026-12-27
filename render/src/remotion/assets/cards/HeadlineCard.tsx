import React from 'react';
import {colorVar} from '../../styles/tokens';
import type {ColorToken} from '../../styles/tokens';

export const CARD_IDS = ['headline-card'] as const;
export const CARD_VARIANTS = ['note', 'stat'] as const;
export type HeadlineCardVariant = (typeof CARD_VARIANTS)[number];

export interface HeadlineCardProps {
  variant?: string | null;
  color?: ColorToken | null;
  headline: string;
  body?: string | null;
  badge?: string | null;
}

const SPARK_PATH =
  'M 0 -14 Q 2.6 -2.6 14 0 Q 2.6 2.6 0 14 Q -2.6 2.6 -14 0 Q -2.6 -2.6 0 -14 Z';

const SparkGlyph: React.FC<{fill: string; size?: number}> = ({fill, size = 40}) => (
  <svg width={size} height={size} viewBox="-18 -18 36 36" aria-hidden="true" style={{display: 'block'}}>
    <path
      d={SPARK_PATH}
      fill={fill}
      stroke="var(--color-ink)"
      strokeWidth="var(--border-detail-width)"
      strokeLinejoin="round"
    />
  </svg>
);

/** Tarjeta gráfica "headline-card": variantes note | stat y color de acento por token. */
export const HeadlineCard: React.FC<HeadlineCardProps> = ({
  variant = 'note',
  color = 'primary',
  headline,
  body = null,
  badge = null,
}) => {
  const resolvedVariant: HeadlineCardVariant = variant === 'stat' ? 'stat' : 'note';
  const accent = colorVar(color, 'primary');

  if (resolvedVariant === 'stat') {
    return (
      <div
        style={{
          position: 'relative',
          overflow: 'hidden',
          boxSizing: 'border-box',
          width: '100%',
          backgroundColor: 'var(--color-surface)',
          color: 'var(--color-ink)',
          border: 'var(--border-card-width) solid var(--border-color)',
          borderRadius: 'var(--radius-card)',
          boxShadow: 'var(--shadow-card)',
          padding: '34px 32px 34px 48px',
          fontFamily: 'var(--font-body)',
        }}
      >
        <div
          style={{
            position: 'absolute',
            left: 0,
            top: 0,
            bottom: 0,
            width: 16,
            backgroundColor: accent,
            borderRight: 'var(--border-thin) solid var(--border-color)',
          }}
        />
        <div style={{display: 'flex', alignItems: 'center', gap: 16}}>
          <div
            style={{
              width: 56,
              height: 56,
              flexShrink: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: accent,
              border: 'var(--border-thin) solid var(--border-color)',
              borderRadius: 'var(--radius-small)',
              boxShadow: 'var(--shadow-small)',
            }}
          >
            <SparkGlyph fill="var(--color-surface)" size={34} />
          </div>
          {badge ? (
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                fontFamily: 'var(--font-body)',
                fontWeight: 800,
                fontSize: 'var(--font-size-badge)',
                letterSpacing: '0.12em',
                textTransform: 'uppercase',
                lineHeight: 1,
                color: 'var(--color-ink)',
              }}
            >
              {badge}
            </span>
          ) : null}
        </div>
        <h2
          style={{
            margin: '20px 0 0',
            fontFamily: 'var(--font-heading)',
            fontWeight: 'var(--weight-heading)' as unknown as number,
            fontSize: 'var(--font-size-card-title)',
            lineHeight: 1.1,
            letterSpacing: 'var(--tracking-heading)',
            color: 'var(--color-ink)',
          }}
        >
          {headline}
        </h2>
        {body ? (
          <p
            style={{
              margin: '16px 0 0',
              fontFamily: 'var(--font-body)',
              fontWeight: 500,
              fontSize: 'var(--font-size-card-body)',
              lineHeight: 1.38,
              color: 'var(--color-ink)',
              opacity: 0.84,
            }}
          >
            {body}
          </p>
        ) : null}
      </div>
    );
  }

  return (
    <div
      style={{
        position: 'relative',
        boxSizing: 'border-box',
        width: '100%',
        backgroundColor: 'var(--color-surface)',
        color: 'var(--color-ink)',
        border: 'var(--border-card-width) solid var(--border-color)',
        borderRadius: 'var(--radius-card)',
        boxShadow: 'var(--shadow-card)',
        padding: '40px 32px 34px',
        fontFamily: 'var(--font-body)',
      }}
    >
      <div
        style={{
          position: 'absolute',
          top: -18,
          left: '50%',
          width: 150,
          height: 34,
          backgroundColor: accent,
          border: 'var(--border-detail-width) solid var(--border-color)',
          borderRadius: 'var(--radius-small)',
          boxShadow: 'var(--shadow-small)',
          transform: 'translateX(-50%) rotate(-3deg)',
        }}
      />
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 14,
          minHeight: 44,
        }}
      >
        {badge ? (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              backgroundColor: accent,
              color: 'var(--color-surface)',
              border: 'var(--border-thin) solid var(--border-color)',
              borderRadius: 'var(--radius-pill)',
              padding: '9px 16px 8px',
              fontFamily: 'var(--font-body)',
              fontWeight: 800,
              fontSize: 'var(--font-size-badge)',
              letterSpacing: '0.12em',
              textTransform: 'uppercase',
              lineHeight: 1,
            }}
          >
            {badge}
          </span>
        ) : (
          <span />
        )}
        <SparkGlyph fill={accent} size={38} />
      </div>
      <h2
        style={{
          margin: badge ? '18px 0 0' : '8px 0 0',
          fontFamily: 'var(--font-heading)',
          fontWeight: 'var(--weight-heading)' as unknown as number,
          fontSize: 'var(--font-size-card-title)',
          lineHeight: 1.1,
          letterSpacing: 'var(--tracking-heading)',
          color: 'var(--color-ink)',
        }}
      >
        {headline}
      </h2>
      {body ? (
        <p
          style={{
            margin: '16px 0 0',
            fontFamily: 'var(--font-body)',
            fontWeight: 500,
            fontSize: 'var(--font-size-card-body)',
            lineHeight: 1.38,
            color: 'var(--color-ink)',
            opacity: 0.84,
          }}
        >
          {body}
        </p>
      ) : null}
      <div
        style={{
          width: 86,
          height: 9,
          marginTop: 24,
          backgroundColor: accent,
          borderRadius: 'var(--radius-pill)',
        }}
      />
    </div>
  );
};
