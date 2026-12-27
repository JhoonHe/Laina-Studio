import React from 'react';
import {useCurrentFrame} from 'remotion';
import {colorVar} from '../../styles/tokens';
import type {ColorToken, ViewAngle} from '../../styles/tokens';

export const LIGHTBULB_IDS = ['lightbulb'] as const;
export const LIGHTBULB_VARIANTS = ['classic', 'spark'] as const;
export type LightbulbVariant = (typeof LIGHTBULB_VARIANTS)[number];

export interface LightbulbProps {
  angle?: ViewAngle | null;
  color?: ColorToken | null;
  variant?: string | null;
}

const RAY_ANGLES = [0, 45, 90, 135, 180, 225, 270, 315];
const SPARK_PATH =
  'M 0 -13 Q 2.4 -2.4 13 0 Q 2.4 2.4 0 13 Q -2.4 2.4 -13 0 Q -2.4 -2.4 0 -13 Z';

/** Prop SVG "lightbulb": ángulo front | side | 3/4, color por token y variante classic | spark. */
export const Lightbulb: React.FC<LightbulbProps> = ({
  angle = 'front',
  color = 'highlight',
  variant = 'classic',
}) => {
  const frame = useCurrentFrame();
  const floatY = Math.sin(frame / 14) * 4;
  const rayOpacity = 0.78 + 0.22 * Math.sin(frame / 8);
  const glowScale = 1 + Math.sin(frame / 10) * 0.035;
  const resolvedVariant: LightbulbVariant = variant === 'spark' ? 'spark' : 'classic';
  const rotation = angle === 'side' ? -24 : angle === '3/4' ? -10 : 0;
  const bulbColor = colorVar(color, 'highlight');

  return (
    <svg
      viewBox="0 0 200 240"
      width="100%"
      height="100%"
      role="img"
      aria-label="Foco de idea"
      style={{display: 'block', overflow: 'visible'}}
    >
      <g transform={`translate(0 ${floatY})`}>
        <circle
          cx={100}
          cy={96}
          r={78}
          fill={bulbColor}
          opacity={0.2}
          transform={`translate(100 96) scale(${glowScale}) translate(-100 -96)`}
        />

        <g opacity={rayOpacity}>
          {RAY_ANGLES.map((rayAngle) => (
            <line
              key={rayAngle}
              x1={100}
              y1={7}
              x2={100}
              y2={22}
              transform={`rotate(${rayAngle} 100 94)`}
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinecap="round"
            />
          ))}
        </g>

        {resolvedVariant === 'classic' ? (
          <circle
            cx={100}
            cy={94}
            r={68}
            fill="none"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-detail-width)"
            strokeDasharray="3 13"
            strokeLinecap="round"
            opacity={0.55}
          />
        ) : (
          <g>
            <path
              d={SPARK_PATH}
              transform="translate(36 44) rotate(-8)"
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinejoin="round"
            />
            <path
              d={SPARK_PATH}
              transform="translate(166 58) scale(0.8) rotate(12)"
              fill="var(--color-primary)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinejoin="round"
            />
            <path
              d={SPARK_PATH}
              transform="translate(170 132) scale(0.55) rotate(20)"
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinejoin="round"
            />
          </g>
        )}

        <g transform={`rotate(${rotation} 100 142)`}>
          <circle
            cx={100}
            cy={92}
            r={56}
            fill={bulbColor}
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <ellipse
            cx={78}
            cy={70}
            rx={10}
            ry={20}
            transform="rotate(-26 78 70)"
            fill="var(--color-surface)"
            opacity={0.6}
          />
          <path
            d="M 82 112 L 91 96 L 100 112 L 109 96 L 118 112"
            fill="none"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-detail-width)"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <rect
            x={78}
            y={142}
            width={44}
            height={54}
            rx={12}
            fill="var(--color-surface)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <path
            d="M 82 158 L 118 158 M 82 172 L 118 172"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-detail-width)"
            strokeLinecap="round"
          />
          <rect x={85} y={190} width={30} height={19} rx={9} fill="var(--color-ink)" />
        </g>
      </g>
    </svg>
  );
};
