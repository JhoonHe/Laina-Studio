import React from 'react';
import {useCurrentFrame} from 'remotion';
import {colorVar} from '../../styles/tokens';
import type {ColorToken, ViewAngle} from '../../styles/tokens';

export const MEGAPHONE_IDS = ['megaphone'] as const;
export const MEGAPHONE_VARIANTS = ['bold', 'wave'] as const;
export type MegaphoneVariant = (typeof MEGAPHONE_VARIANTS)[number];

export interface MegaphoneProps {
  angle?: ViewAngle | null;
  color?: ColorToken | null;
  variant?: string | null;
}

/** Prop SVG "megaphone": ángulo front | side | 3/4, color por token y variante bold | wave. */
export const Megaphone: React.FC<MegaphoneProps> = ({
  angle = 'side',
  color = 'accent',
  variant = 'bold',
}) => {
  const frame = useCurrentFrame();
  const floatY = Math.sin(frame / 13 + 1.2) * 4;
  const waveShift = Math.sin(frame / 9) * 4;
  const waveOpacity = 0.7 + 0.3 * Math.sin(frame / 7 + 0.6);
  const resolvedVariant: MegaphoneVariant = variant === 'wave' ? 'wave' : 'bold';
  const hornColor = colorVar(color, 'accent');
  const isFront = angle === 'front';
  const tilt = angle === '3/4' ? -14 : 0;

  const boldWavePaths = [
    'M 278 94 Q 294 124 278 154',
    'M 298 76 Q 324 124 298 172',
    'M 320 58 Q 354 124 320 190',
  ];
  const wavyLinePaths = [
    'M 278 96 q 11 -13 22 0 t 22 0',
    'M 278 124 q 11 -13 22 0 t 22 0',
    'M 278 152 q 11 -13 22 0 t 22 0',
  ];

  if (isFront) {
    return (
      <svg
        viewBox="0 0 350 280"
        width="100%"
        height="100%"
        role="img"
        aria-label="Megáfono"
        style={{display: 'block', overflow: 'visible'}}
      >
        <g transform={`translate(0 ${floatY})`}>
          <rect
            x={132}
            y={190}
            width={38}
            height={64}
            rx={14}
            fill="var(--color-surface)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <circle
            cx={151}
            cy={126}
            r={78}
            fill={hornColor}
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <circle
            cx={151}
            cy={126}
            r={56}
            fill="var(--color-surface)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <circle
            cx={151}
            cy={126}
            r={34}
            fill={hornColor}
            stroke="var(--color-ink)"
            strokeWidth="var(--border-detail-width)"
          />
          <circle cx={151} cy={126} r={12} fill="var(--color-ink)" />
          <ellipse
            cx={127}
            cy={98}
            rx={12}
            ry={20}
            transform="rotate(-32 127 98)"
            fill="var(--color-surface)"
            opacity={0.55}
          />

          <g
            opacity={waveOpacity}
            transform={`translate(${waveShift * 0.4} 0)`}
            fill="none"
            stroke="var(--color-ink)"
            strokeLinecap="round"
          >
            {resolvedVariant === 'bold' ? (
              <>
                <path d="M 56 92 Q 38 126 56 160" strokeWidth={8} />
                <path d="M 34 72 Q 8 126 34 180" strokeWidth={8} />
                <path d="M 246 92 Q 264 126 246 160" strokeWidth={8} />
                <path d="M 268 72 Q 294 126 268 180" strokeWidth={8} />
              </>
            ) : (
              <>
                <path d="M 58 100 q -10 12 0 24 t 0 24" strokeWidth={6} />
                <path d="M 38 84 q -10 12 0 24 t 0 24 t 0 24" strokeWidth={6} />
                <path d="M 244 100 q 10 12 0 24 t 0 24" strokeWidth={6} />
                <path d="M 264 84 q 10 12 0 24 t 0 24 t 0 24" strokeWidth={6} />
              </>
            )}
          </g>
        </g>
      </svg>
    );
  }

  return (
    <svg
      viewBox="0 0 350 280"
      width="100%"
      height="100%"
      role="img"
      aria-label="Megáfono"
      style={{display: 'block', overflow: 'visible'}}
    >
      <g transform={`translate(0 ${floatY})`}>
        <g transform={`rotate(${tilt} 162 142)`}>
          <g transform="rotate(-8 150 170)">
            <rect
              x={132}
              y={156}
              width={38}
              height={86}
              rx={14}
              fill="var(--color-surface)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-prop-width)"
            />
            <line
              x1={151}
              y1={190}
              x2={151}
              y2={224}
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinecap="round"
            />
          </g>

          <path
            d="M 98 84 L 240 32 L 240 216 L 98 164 Z"
            fill={hornColor}
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
            strokeLinejoin="round"
          />
          <path
            d="M 126 98 L 214 58"
            fill="none"
            stroke="var(--color-surface)"
            strokeWidth={10}
            strokeLinecap="round"
            opacity={0.55}
          />
          <rect
            x={38}
            y={94}
            width={66}
            height={72}
            rx={18}
            fill="var(--color-surface)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <rect
            x={228}
            y={24}
            width={40}
            height={200}
            rx={20}
            fill="var(--color-surface)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <ellipse cx={250} cy={124} rx={9} ry={62} fill="var(--color-ink)" opacity={0.9} />

          <g
            opacity={waveOpacity}
            transform={`translate(${waveShift} 0)`}
            fill="none"
            stroke="var(--color-ink)"
            strokeLinecap="round"
          >
            {resolvedVariant === 'bold' ? (
              <>
                {boldWavePaths.map((d) => (
                  <path key={d} d={d} strokeWidth={8} />
                ))}
              </>
            ) : (
              <>
                {wavyLinePaths.map((d) => (
                  <path key={d} d={d} strokeWidth={6} />
                ))}
                <circle cx={334} cy={86} r={4} fill="var(--color-ink)" stroke="none" />
                <circle cx={326} cy={124} r={4} fill="var(--color-ink)" stroke="none" />
                <circle cx={334} cy={162} r={4} fill="var(--color-ink)" stroke="none" />
              </>
            )}
          </g>
        </g>
      </g>
    </svg>
  );
};
