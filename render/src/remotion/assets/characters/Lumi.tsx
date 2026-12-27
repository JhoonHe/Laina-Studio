import React from 'react';
import {useCurrentFrame} from 'remotion';
import {
  ANGLE_NAMES,
  CHARACTER_VARIANT_NAMES,
  EXPRESSION_NAMES,
  POSE_NAMES,
  colorVar,
} from '../../styles/tokens';
import type {
  CharacterExpression,
  CharacterPose,
  CharacterVariant,
  ColorToken,
  ViewAngle,
} from '../../styles/tokens';

export interface LumiProps {
  /** Ángulo de vista: front | side | 3/4. */
  angle?: ViewAngle | null;
  /** Expresión facial registrada en catalog.json. */
  expression?: string | null;
  /** Pose corporal registrada en catalog.json. */
  pose?: string | null;
  /** Variante de vestuario: classic | hoodie. */
  variant?: string | null;
  /** Nombre de token de color del Style Pack activo (nunca un valor fijo). */
  color?: ColorToken | null;
}

const pick = <T extends string>(
  value: string | null | undefined,
  allowed: readonly T[],
  fallback: T,
): T => {
  if (value && (allowed as readonly string[]).includes(value)) {
    return value as T;
  }
  return fallback;
};

const Eye: React.FC<{
  x: number;
  y: number;
  expression: CharacterExpression;
  scaleX?: number;
}> = ({x, y, expression, scaleX = 1}) => {
  if (expression === 'happy') {
    return (
      <g transform={`translate(${x} ${y}) scale(${scaleX} 1)`}>
        <path
          d="M -19 6 Q 0 -20 19 6"
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth={9}
          strokeLinecap="round"
        />
      </g>
    );
  }
  if (expression === 'surprised') {
    return (
      <g transform={`translate(${x} ${y}) scale(${scaleX} 1)`}>
        <circle r={15} fill="var(--color-ink)" />
        <circle cx={-5} cy={-5} r={4.5} fill="var(--color-surface)" />
      </g>
    );
  }
  if (expression === 'thinking') {
    return (
      <g transform={`translate(${x} ${y - 3}) scale(${scaleX} 1)`}>
        <circle r={12} fill="var(--color-ink)" />
        <circle cx={4} cy={-4} r={3.5} fill="var(--color-surface)" />
      </g>
    );
  }
  return (
    <g transform={`translate(${x} ${y}) scale(${scaleX} 1)`}>
      <circle r={12} fill="var(--color-ink)" />
    </g>
  );
};

const Mouth: React.FC<{
  x: number;
  y: number;
  expression: CharacterExpression;
}> = ({x, y, expression}) => {
  if (expression === 'happy') {
    return (
      <g transform={`translate(${x} ${y})`}>
        <path
          d="M -27 0 Q 0 34 27 0 Z"
          fill="var(--color-ink)"
          stroke="var(--color-ink)"
          strokeWidth={5}
          strokeLinejoin="round"
        />
      </g>
    );
  }
  if (expression === 'surprised') {
    return (
      <g transform={`translate(${x} ${y - 2})`}>
        <ellipse rx={13} ry={17} fill="var(--color-ink)" />
      </g>
    );
  }
  if (expression === 'thinking') {
    return (
      <g transform={`translate(${x} ${y + 2})`}>
        <path
          d="M -16 8 Q 0 -2 18 6"
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth={7}
          strokeLinecap="round"
        />
      </g>
    );
  }
  return (
    <g transform={`translate(${x} ${y})`}>
      <path
        d="M -20 2 Q 0 18 20 2"
        fill="none"
        stroke="var(--color-ink)"
        strokeWidth={7}
        strokeLinecap="round"
      />
    </g>
  );
};

const Arm: React.FC<{d: string; handX: number; handY: number; color: string}> = ({
  d,
  handX,
  handY,
  color,
}) => (
  <g>
    <path d={d} fill="none" stroke="var(--color-ink)" strokeWidth={44} strokeLinecap="round" />
    <path d={d} fill="none" stroke={color} strokeWidth={30} strokeLinecap="round" />
    <circle
      cx={handX}
      cy={handY}
      r={22}
      fill="var(--color-surface)"
      stroke="var(--color-ink)"
      strokeWidth="var(--border-detail-width)"
    />
  </g>
);

/** Personaje SVG parametrizable "Lumi". Todos los colores salen de tokens del Style Pack activo. */
export const Lumi: React.FC<LumiProps> = ({
  angle = 'front',
  expression = 'neutral',
  pose = 'standing',
  variant = 'classic',
  color = 'primary',
}) => {
  const frame = useCurrentFrame();
  const resolvedAngle = pick<ViewAngle>(angle, ANGLE_NAMES, 'front');
  const resolvedExpression = pick<CharacterExpression>(expression, EXPRESSION_NAMES, 'neutral');
  const resolvedPose = pick<CharacterPose>(pose, POSE_NAMES, 'standing');
  const resolvedVariant = pick<CharacterVariant>(variant, CHARACTER_VARIANT_NAMES, 'classic');
  const bodyColor = colorVar(color, 'primary');

  const isSide = resolvedAngle === 'side';
  const isThreeQuarter = resolvedAngle === '3/4';

  const bob = Math.sin(frame / 16) * 4;
  const waveSwing = resolvedPose === 'wave' ? Math.sin(frame / 7) * 10 : 0;
  const sparkPulse = 1 + Math.sin(frame / 9) * 0.08;

  const antennaX = isSide ? 304 : isThreeQuarter ? 278 : 260;
  const antennaTipX = isSide ? 312 : antennaX;

  const faceX = isSide ? 214 : isThreeQuarter ? 176 : 158;
  const faceW = isSide ? 164 : isThreeQuarter ? 188 : 204;
  const faceCenterX = isSide ? 310 : isThreeQuarter ? 277 : 260;
  const eyeY = 224;
  const mouthY = 272;

  const bodyX = isSide ? 206 : isThreeQuarter ? 188 : 176;
  const bodyW = isSide ? 108 : isThreeQuarter ? 144 : 168;
  const bodyTop = 372;
  const bodyH = 214;
  const bodyCx = bodyX + bodyW / 2;

  const shoulderY = 424;
  const leftShoulderX = bodyCx - bodyW / 2 + 8;
  const rightShoulderX = bodyCx + bodyW / 2 - 8;
  const leftHandX = bodyCx - bodyW / 2 - 34;
  const leftHandY = 546;
  const leftArmD = `M ${leftShoulderX} ${shoulderY} Q ${bodyCx - bodyW / 2 - 48} 478 ${leftHandX} ${leftHandY}`;

  let rightArmD = '';
  let rightHandX = 0;
  let rightHandY = 0;
  let fingerEndX = 0;
  let fingerEndY = 0;

  if (resolvedPose === 'wave') {
    rightHandX = bodyCx + bodyW / 2 + 68;
    rightHandY = 286;
    rightArmD = `M ${rightShoulderX} ${shoulderY} Q ${bodyCx + bodyW / 2 + 82} 372 ${rightHandX} ${rightHandY}`;
  } else if (resolvedPose === 'point') {
    rightHandX = bodyCx + bodyW / 2 + 86;
    rightHandY = 348;
    fingerEndX = rightHandX + 28;
    fingerEndY = rightHandY - 18;
    rightArmD = `M ${rightShoulderX} ${shoulderY} Q ${bodyCx + bodyW / 2 + 56} 398 ${rightHandX} ${rightHandY}`;
  } else if (resolvedPose === 'think') {
    rightHandX = bodyCx + 92;
    rightHandY = 356;
    const elbowX = bodyCx + bodyW / 2 + 54;
    const elbowY = 486;
    rightArmD = `M ${rightShoulderX} ${shoulderY} Q ${rightShoulderX + 58} 470 ${elbowX} ${elbowY} Q ${elbowX - 4} 392 ${rightHandX} ${rightHandY}`;
  } else {
    rightHandX = bodyCx + bodyW / 2 + 34;
    rightHandY = 546;
    rightArmD = `M ${rightShoulderX} ${shoulderY} Q ${bodyCx + bodyW / 2 + 48} 478 ${rightHandX} ${rightHandY}`;
  }

  const leftLegX = isSide ? bodyCx - 44 : bodyCx - 48;
  const rightLegX = isSide ? bodyCx + 2 : bodyCx + 8;
  const leftFootX = isSide ? bodyCx - 52 : bodyCx - 66;
  const rightFootX = isSide ? bodyCx + 2 : bodyCx + 2;

  const renderLeftEye = !isSide;
  const renderRightEye = true;
  const rightEyeX = isSide ? faceCenterX + 28 : faceCenterX + (isThreeQuarter ? 38 : 48);
  const leftEyeX = faceCenterX - (isThreeQuarter ? 44 : 48);
  const rightEyeScale = isThreeQuarter ? 0.72 : isSide ? 0.9 : 1;
  const mouthX = isSide ? 346 : faceCenterX + (isThreeQuarter ? 6 : 0);

  return (
    <svg
      viewBox="0 0 520 720"
      width="100%"
      height="100%"
      role="img"
      aria-label={`Personaje Lumi, ángulo ${resolvedAngle}, expresión ${resolvedExpression}, pose ${resolvedPose}`}
      style={{display: 'block', overflow: 'visible'}}
    >
      <ellipse cx={260} cy={672} rx={172} ry={22} fill="var(--color-ink)" opacity={0.16} />

      <g transform={`translate(0 ${bob})`}>
        {/* Piernas y zapatos */}
        <rect
          x={leftLegX}
          y={568}
          width={40}
          height={60}
          rx={18}
          fill={bodyColor}
          stroke="var(--color-ink)"
          strokeWidth="var(--border-detail-width)"
        />
        <rect
          x={rightLegX}
          y={568}
          width={40}
          height={60}
          rx={18}
          fill={bodyColor}
          stroke="var(--color-ink)"
          strokeWidth="var(--border-detail-width)"
        />
        <rect x={leftFootX} y={614} width={64} height={36} rx={18} fill="var(--color-ink)" />
        <rect x={rightFootX} y={614} width={64} height={36} rx={18} fill="var(--color-ink)" />

        {/* Torso */}
        <rect
          x={bodyX}
          y={bodyTop}
          width={bodyW}
          height={bodyH}
          rx={isSide ? 52 : 64}
          fill={bodyColor}
          stroke="var(--color-ink)"
          strokeWidth="var(--border-character-width)"
        />

        {resolvedVariant === 'hoodie' ? (
          <g>
            <path
              d={`M ${bodyCx - 46} 520 L ${bodyCx + 46} 520 L ${bodyCx + 54} 562 Q ${bodyCx} 586 ${bodyCx - 54} 562 Z`}
              fill="var(--color-highlight)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinejoin="round"
            />
            <path
              d={`M ${bodyCx - 80} 414 Q ${bodyCx - 76} 346 ${bodyCx} 338 Q ${bodyCx + 76} 346 ${bodyCx + 80} 414 Q ${bodyCx + 44} 442 ${bodyCx} 432 Q ${bodyCx - 44} 442 ${bodyCx - 80} 414 Z`}
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinejoin="round"
            />
            <path
              d={`M ${bodyCx - 16} 436 L ${bodyCx - 21} 480`}
              fill="none"
              stroke="var(--color-surface)"
              strokeWidth={6}
              strokeLinecap="round"
            />
            <path
              d={`M ${bodyCx + 16} 436 L ${bodyCx + 21} 480`}
              fill="none"
              stroke="var(--color-surface)"
              strokeWidth={6}
              strokeLinecap="round"
            />
            <circle
              cx={bodyCx - 21}
              cy={482}
              r={7}
              fill="var(--color-highlight)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
            />
            <circle
              cx={bodyCx + 21}
              cy={482}
              r={7}
              fill="var(--color-highlight)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
            />
          </g>
        ) : (
          <g transform={`translate(${bodyCx} 468)`}>
            <circle
              r={bodyW < 120 ? 26 : 31}
              fill="var(--color-highlight)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
            />
            <path
              d="M 0 -16 L 4.7 -5.2 L 16 -4.4 L 7.4 2.8 L 10.2 14 L 0 7.8 L -10.2 14 L -7.4 2.8 L -16 -4.4 L -4.7 -5.2 Z"
              fill="var(--color-ink)"
            />
          </g>
        )}

        {/* Orejas laterales */}
        {isSide ? (
          <g>
            <circle
              cx={170}
              cy={236}
              r={32}
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-character-width)"
            />
            <circle cx={170} cy={236} r={11} fill="var(--color-surface)" />
          </g>
        ) : (
          <g>
            <circle
              cx={isThreeQuarter ? 104 : 106}
              cy={236}
              r={isThreeQuarter ? 34 : 32}
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-character-width)"
            />
            <circle
              cx={isThreeQuarter ? 414 : 414}
              cy={236}
              r={isThreeQuarter ? 23 : 32}
              fill="var(--color-accent)"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-character-width)"
            />
            <circle cx={isThreeQuarter ? 104 : 106} cy={236} r={11} fill="var(--color-surface)" />
            <circle
              cx={414}
              cy={236}
              r={isThreeQuarter ? 7 : 11}
              fill="var(--color-surface)"
            />
          </g>
        )}

        {/* Antena con foco */}
        <path
          d={`M ${antennaX} 114 L ${antennaTipX} 74`}
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth="var(--border-prop-width)"
          strokeLinecap="round"
        />
        <g transform={`translate(${antennaTipX} 54) scale(${sparkPulse}) translate(${-antennaTipX} -54)`}>
          <circle
            cx={antennaTipX}
            cy={54}
            r={20}
            fill="var(--color-highlight)"
            stroke="var(--color-ink)"
            strokeWidth="var(--border-prop-width)"
          />
          <circle cx={antennaTipX - 6} cy={47} r={5} fill="var(--color-surface)" opacity={0.7} />
        </g>

        {/* Cabeza */}
        <rect
          x={110}
          y={110}
          width={300}
          height={245}
          rx={86}
          fill={bodyColor}
          stroke="var(--color-ink)"
          strokeWidth="var(--border-character-width)"
        />

        {/* Visor / cara */}
        <rect
          x={faceX}
          y={158}
          width={faceW}
          height={150}
          rx={48}
          fill="var(--color-surface)"
          stroke="var(--color-ink)"
          strokeWidth="var(--border-detail-width)"
        />

        {resolvedExpression === 'thinking' ? (
          <g
            fill="none"
            stroke="var(--color-ink)"
            strokeWidth={7}
            strokeLinecap="round"
          >
            {!isSide ? (
              <path d={`M ${leftEyeX - 22} ${eyeY - 34} L ${leftEyeX + 16} ${eyeY - 27}`} />
            ) : null}
            <path
              d={`M ${rightEyeX - 18} ${eyeY - 39} L ${rightEyeX + 18} ${eyeY - 31}`}
            />
          </g>
        ) : null}

        {renderLeftEye ? (
          <Eye x={leftEyeX} y={eyeY} expression={resolvedExpression} />
        ) : null}
        {renderRightEye ? (
          <Eye
            x={rightEyeX}
            y={eyeY}
            expression={resolvedExpression}
            scaleX={rightEyeScale}
          />
        ) : null}

        <Mouth x={mouthX} y={mouthY} expression={resolvedExpression} />

        {/* Mejillas */}
        {isSide ? (
          <ellipse
            cx={faceCenterX - 44}
            cy={268}
            rx={13}
            ry={7}
            fill="var(--color-accent)"
            opacity={0.45}
          />
        ) : (
          <g opacity={0.45} fill="var(--color-accent)">
            <ellipse
              cx={faceCenterX - (isThreeQuarter ? 76 : 80)}
              cy={266}
              rx={13}
              ry={7}
            />
            <ellipse
              cx={faceCenterX + (isThreeQuarter ? 66 : 80)}
              cy={266}
              rx={13}
              ry={7}
            />
          </g>
        )}

        {/* Brazos */}
        {!isSide ? (
          <Arm d={leftArmD} handX={leftHandX} handY={leftHandY} color={bodyColor} />
        ) : null}

        {resolvedPose === 'wave' ? (
          <g transform={`rotate(${waveSwing} ${rightShoulderX} ${shoulderY})`}>
            <Arm
              d={rightArmD}
              handX={rightHandX}
              handY={rightHandY}
              color={bodyColor}
            />
            <path
              d={`M ${rightHandX + 36} ${rightHandY - 30} L ${rightHandX + 50} ${rightHandY - 44}`}
              fill="none"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinecap="round"
            />
            <path
              d={`M ${rightHandX + 44} ${rightHandY + 2} L ${rightHandX + 62} ${rightHandY}`}
              fill="none"
              stroke="var(--color-ink)"
              strokeWidth="var(--border-detail-width)"
              strokeLinecap="round"
            />
          </g>
        ) : (
          <g>
            <Arm
              d={rightArmD}
              handX={rightHandX}
              handY={rightHandY}
              color={bodyColor}
            />
            {resolvedPose === 'point' ? (
              <g>
                <path
                  d={`M ${rightHandX + 8} ${rightHandY - 8} L ${fingerEndX} ${fingerEndY}`}
                  fill="none"
                  stroke="var(--color-ink)"
                  strokeWidth={16}
                  strokeLinecap="round"
                />
                <path
                  d={`M ${rightHandX + 8} ${rightHandY - 8} L ${fingerEndX} ${fingerEndY}`}
                  fill="none"
                  stroke="var(--color-surface)"
                  strokeWidth={7}
                  strokeLinecap="round"
                />
              </g>
            ) : null}
          </g>
        )}
      </g>
    </svg>
  );
};
