/** Plain-SVG charts for Data Studio. Colours come from theme CSS variables (dark/light). */
import { useId } from 'react';

import type { CorrelationMatrix, HistogramBin } from '@/api/types';

import { fmtNum } from './qualityModel';

export interface HistogramProps {
  column: string;
  bins: readonly HistogramBin[];
  width?: number;
  height?: number;
}

/** One bar per bin, heights relative to the largest bin. Each bar has a <title> with its range and count. */
export function Histogram({ column, bins, width = 140, height = 36 }: HistogramProps) {
  const titleId = useId();
  if (bins.length === 0) return <span className="text-xs text-fg-subtle">no bins</span>;
  const max = Math.max(1, ...bins.map((b) => b.count));
  const gap = bins.length > 1 ? 1 : 0;
  const barW = Math.max(1, (width - gap * (bins.length - 1)) / bins.length);
  return (
    <svg
      role="img"
      aria-labelledby={titleId}
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="block"
      data-testid="histogram"
    >
      <title id={titleId}>{`Histogram of ${column}: ${bins.length} bins from ${fmtNum(bins[0]!.lower)} to ${fmtNum(bins[bins.length - 1]!.upper)}`}</title>
      <line x1={0} x2={width} y1={height - 0.5} y2={height - 0.5} stroke="var(--wf-line)" strokeWidth={1} />
      {bins.map((b, i) => {
        const h = b.count === 0 ? 0 : Math.max(1, (b.count / max) * (height - 2));
        return (
          <rect
            key={i}
            data-testid="histogram-bar"
            x={i * (barW + gap)}
            y={height - 1 - h}
            width={barW}
            height={h}
            fill="var(--wf-accent)"
            rx={barW > 4 ? 1 : 0}
          >
            <title>{`${fmtNum(b.lower)} – ${fmtNum(b.upper)}: ${b.count.toLocaleString()} values`}</title>
          </rect>
        );
      })}
      {/* Transparent hit targets so thin bars still show their tooltip. */}
      {bins.map((b, i) => (
        <rect key={`hit-${i}`} x={i * (barW + gap)} y={0} width={barW + gap} height={height} fill="transparent">
          <title>{`${fmtNum(b.lower)} – ${fmtNum(b.upper)}: ${b.count.toLocaleString()} values`}</title>
        </rect>
      ))}
    </svg>
  );
}

const CELL = 46;
const LABEL_W = 130;
const LABEL_H = 90;

function truncate(s: string, n: number) {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}

/**
 * n x n correlation heatmap. Diverging encoding: positive = accent, negative =
 * danger, opacity = |r|, neutral (no fill) at 0. Undefined cells are "n/a".
 * Every cell prints its value and has a <title> with the pair count.
 */
export function CorrelationHeatmap({ matrix }: { matrix: CorrelationMatrix }) {
  const titleId = useId();
  const n = matrix.columns.length;
  const width = LABEL_W + n * CELL;
  const height = LABEL_H + n * CELL;
  const label = matrix.method === 'pearson' ? 'Pearson r' : 'Spearman ρ';
  return (
    <svg
      role="img"
      aria-labelledby={titleId}
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="block max-w-none"
      data-testid="correlation-heatmap"
    >
      <title id={titleId}>{`${label} correlation matrix of ${n} numeric columns`}</title>
      {matrix.columns.map((c, j) => (
        <text
          key={`top-${c}`}
          transform={`translate(${LABEL_W + j * CELL + CELL / 2}, ${LABEL_H - 6}) rotate(-45)`}
          fontSize={11}
          fill="var(--wf-fg-muted)"
        >
          <title>{c}</title>
          {truncate(c, 16)}
        </text>
      ))}
      {matrix.columns.map((rowName, i) => (
        <g key={`row-${rowName}`}>
          <text x={LABEL_W - 6} y={LABEL_H + i * CELL + CELL / 2 + 4} fontSize={11} textAnchor="end" fill="var(--wf-fg-muted)">
            <title>{rowName}</title>
            {truncate(rowName, 18)}
          </text>
          {matrix.columns.map((colName, j) => {
            const v = matrix.matrix[i]?.[j] ?? null;
            const pairs = matrix.pair_counts[i]?.[j] ?? 0;
            const x = LABEL_W + j * CELL;
            const y = LABEL_H + i * CELL;
            const fill = v === null ? 'var(--wf-surface-3)' : v >= 0 ? 'var(--wf-accent)' : 'var(--wf-danger)';
            // Capped so the cell text (always --wf-fg) keeps readable contrast in both themes.
            const opacity = v === null ? 1 : Math.min(1, Math.abs(v)) * 0.45;
            const tip =
              v === null
                ? `${rowName} × ${colName}: n/a (undefined: constant column or fewer than 3 pairs), n = ${pairs.toLocaleString()} pairs`
                : `${rowName} × ${colName}: ${label} = ${v.toFixed(3)}, n = ${pairs.toLocaleString()} pairs`;
            return (
              <g key={`${rowName}-${colName}`} data-testid="corr-cell" data-value={v === null ? 'null' : String(v)}>
                <title>{tip}</title>
                <rect x={x + 1} y={y + 1} width={CELL - 2} height={CELL - 2} rx={3} fill="var(--wf-surface)" stroke="var(--wf-line)" />
                <rect x={x + 1} y={y + 1} width={CELL - 2} height={CELL - 2} rx={3} fill={fill} fillOpacity={opacity} />
                <text
                  x={x + CELL / 2}
                  y={y + CELL / 2 + 4}
                  fontSize={11}
                  textAnchor="middle"
                  fill="var(--wf-fg)"
                  className="tabular"
                >
                  {v === null ? 'n/a' : v.toFixed(2)}
                </text>
              </g>
            );
          })}
        </g>
      ))}
    </svg>
  );
}
