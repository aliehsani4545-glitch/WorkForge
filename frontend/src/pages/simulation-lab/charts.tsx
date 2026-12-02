/** Plain-SVG charts for Simulation Lab, drawn from real simulated data. Colours are theme variables. */
import { useId } from 'react';

import type { Histogram, TornadoBar } from '@/api/simulationTypes';

import { fmt } from './simModel';

const W = 560;
const PAD = { l: 52, r: 12, t: 10, b: 30 };

function ticks(lo: number, hi: number, n = 4): number[] {
  if (!(hi > lo)) return [lo];
  return Array.from({ length: n + 1 }, (_, i) => lo + ((hi - lo) * i) / n);
}

export function HistogramChart({ hist, label, markers = [], height = 180 }: {
  hist: Histogram;
  label: string;
  markers?: ReadonlyArray<{ value: number | null; label: string; tone?: 'danger' | 'fg' }>;
  height?: number;
}) {
  const titleId = useId();
  if (hist.counts.length === 0) return <p className="text-xs text-fg-subtle">No finite simulated values to plot.</p>;
  const lo = hist.edges[0]!;
  const hi = hist.edges[hist.edges.length - 1]!;
  const max = Math.max(1, ...hist.counts);
  const iw = W - PAD.l - PAD.r;
  const ih = height - PAD.t - PAD.b;
  const x = (v: number) => PAD.l + (hi > lo ? ((v - lo) / (hi - lo)) * iw : iw / 2);
  const total = hist.counts.reduce((a, b) => a + b, 0);
  return (
    <svg role="img" aria-labelledby={titleId} viewBox={`0 0 ${W} ${height}`} className="block w-full max-w-[640px]" data-testid="sim-histogram">
      <title id={titleId}>{`${label}: histogram of ${total} simulated values from ${fmt(lo)} to ${fmt(hi)}`}</title>
      <line x1={PAD.l} x2={W - PAD.r} y1={PAD.t + ih} y2={PAD.t + ih} stroke="var(--wf-line-strong)" />
      {hist.counts.map((c, i) => {
        const x0 = x(hist.edges[i]!);
        const x1 = x(hist.edges[i + 1]!);
        const h = c === 0 ? 0 : Math.max(1, (c / max) * ih);
        return (
          <rect key={i} x={x0 + 0.5} y={PAD.t + ih - h} width={Math.max(1, x1 - x0 - 1)} height={h} fill="var(--wf-accent)" opacity={0.85}>
            <title>{`${fmt(hist.edges[i]!)} to ${fmt(hist.edges[i + 1]!)}: ${c} runs (${((c / total) * 100).toFixed(1)} %)`}</title>
          </rect>
        );
      })}
      {markers.filter((m) => m.value !== null && m.value >= lo && m.value <= hi).map((m) => (
        <g key={m.label}>
          <line x1={x(m.value!)} x2={x(m.value!)} y1={PAD.t} y2={PAD.t + ih} stroke={m.tone === 'danger' ? 'var(--wf-danger)' : 'var(--wf-fg-muted)'} strokeDasharray="4 3" />
          <text x={x(m.value!) + 3} y={PAD.t + 10} fontSize={10} fill="var(--wf-fg-muted)">{m.label}</text>
        </g>
      ))}
      {ticks(lo, hi).map((t) => (
        <text key={t} x={x(t)} y={height - 10} fontSize={10} textAnchor="middle" fill="var(--wf-fg-subtle)">{fmt(t)}</text>
      ))}
      <text x={PAD.l - 6} y={PAD.t + 8} fontSize={10} textAnchor="end" fill="var(--wf-fg-subtle)">{max}</text>
      <text x={PAD.l - 6} y={PAD.t + ih} fontSize={10} textAnchor="end" fill="var(--wf-fg-subtle)">0</text>
    </svg>
  );
}

export interface FanPoint {
  x: number;
  p5: number | null;
  p50: number | null;
  p95: number | null;
  line?: number | null;
}

/** P5-P95 band with the median line; an optional second line (e.g. deterministic values or capacity). */
export function FanChart({ points, label, xLabel, yLabel, lineLabel, height = 200, step = false }: {
  points: readonly FanPoint[];
  label: string;
  xLabel: string;
  yLabel: string;
  lineLabel?: string;
  height?: number;
  step?: boolean;
}) {
  const titleId = useId();
  const valid = points.filter((p) => p.p5 !== null || p.p50 !== null || p.line != null);
  if (valid.length < 2) return <p className="text-xs text-fg-subtle">Not enough points to plot.</p>;
  const ys = valid.flatMap((p) => [p.p5, p.p95, p.p50, p.line ?? null]).filter((v): v is number => v !== null);
  let lo = Math.min(0, ...ys);
  let hi = Math.max(...ys);
  if (hi <= lo) hi = lo + 1;
  const xs = valid.map((p) => p.x);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const iw = W - PAD.l - PAD.r;
  const ih = height - PAD.t - PAD.b;
  const sx = (v: number) => PAD.l + (x1 > x0 ? ((v - x0) / (x1 - x0)) * iw : 0);
  const sy = (v: number) => PAD.t + ih - ((v - lo) / (hi - lo)) * ih;
  lo = Math.min(lo, 0);
  const band = valid.filter((p) => p.p5 !== null && p.p95 !== null);
  const path = (sel: (p: FanPoint) => number | null | undefined) => {
    const pts = valid.filter((p) => sel(p) != null);
    return pts.map((p, i) => {
      const xy = `${sx(p.x).toFixed(1)},${sy(sel(p)!).toFixed(1)}`;
      if (i === 0) return `M${xy}`;
      return step ? `H${sx(p.x).toFixed(1)}V${sy(sel(p)!).toFixed(1)}` : `L${xy}`;
    }).join(' ');
  };
  const poly = band.length >= 2
    ? [...band.map((p) => `${sx(p.x).toFixed(1)},${sy(p.p95!).toFixed(1)}`), ...[...band].reverse().map((p) => `${sx(p.x).toFixed(1)},${sy(p.p5!).toFixed(1)}`)].join(' ')
    : null;
  return (
    <figure className="flex flex-col gap-1">
      <svg role="img" aria-labelledby={titleId} viewBox={`0 0 ${W} ${height}`} className="block w-full max-w-[640px]" data-testid="sim-fan-chart">
        <title id={titleId}>{`${label}: ${yLabel} against ${xLabel}, median with P5 to P95 band over ${valid.length} points`}</title>
        <line x1={PAD.l} x2={W - PAD.r} y1={PAD.t + ih} y2={PAD.t + ih} stroke="var(--wf-line-strong)" />
        {poly && <polygon points={poly} fill="var(--wf-accent)" opacity={0.18} />}
        {band.length >= 2 && <path d={path((p) => p.p50)} fill="none" stroke="var(--wf-accent)" strokeWidth={2} />}
        {valid.some((p) => p.line != null) && <path d={path((p) => p.line)} fill="none" stroke="var(--wf-warning)" strokeWidth={1.5} strokeDasharray="5 3" />}
        {valid.map((p) => (
          <rect key={p.x} x={sx(p.x) - 3} y={PAD.t} width={6} height={ih} fill="transparent">
            <title>{`${xLabel} ${fmt(p.x)}: median ${fmt(p.p50)}, P5 ${fmt(p.p5)}, P95 ${fmt(p.p95)}${p.line != null ? `, ${lineLabel ?? 'line'} ${fmt(p.line)}` : ''}`}</title>
          </rect>
        ))}
        {ticks(x0, x1).map((t) => (
          <text key={`x${t}`} x={sx(t)} y={height - 10} fontSize={10} textAnchor="middle" fill="var(--wf-fg-subtle)">{fmt(t)}</text>
        ))}
        {ticks(lo, hi, 3).map((t) => (
          <text key={`y${t}`} x={PAD.l - 6} y={sy(t) + 3} fontSize={10} textAnchor="end" fill="var(--wf-fg-subtle)">{fmt(t)}</text>
        ))}
      </svg>
      <figcaption className="text-[11px] text-fg-subtle">
        Shaded: P5 to P95 of simulated runs; solid: median{lineLabel ? `; dashed: ${lineLabel}` : ''}. {xLabel} on the horizontal axis, {yLabel} vertically.
      </figcaption>
    </figure>
  );
}

/** One-at-a-time sensitivity: bars from the base value to the output at each input's low and high value. */
export function TornadoChart({ bars, base, output }: { bars: readonly TornadoBar[]; base: number | null; output: string }) {
  const titleId = useId();
  const usable = bars.filter((b) => b.output_at_low !== null && b.output_at_high !== null);
  if (usable.length === 0 || base === null) return <p className="text-xs text-fg-subtle">Sensitivity is not computable for this output.</p>;
  const vals = usable.flatMap((b) => [b.output_at_low!, b.output_at_high!, base]);
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (hi <= lo) {
    lo -= 1;
    hi += 1;
  }
  const label = 130;
  const row = 22;
  const height = PAD.t + usable.length * row + PAD.b;
  const iw = W - label - PAD.r;
  const sx = (v: number) => label + ((v - lo) / (hi - lo)) * iw;
  return (
    <svg role="img" aria-labelledby={titleId} viewBox={`0 0 ${W} ${height}`} className="block w-full max-w-[640px]" data-testid="sim-tornado">
      <title id={titleId}>{`Tornado chart of ${output}: ${usable.length} inputs, base ${fmt(base)}`}</title>
      {usable.map((b, i) => {
        const y = PAD.t + i * row;
        const seg = (v: number, tone: string, which: string) => (
          <rect x={Math.min(sx(base), sx(v))} y={y + 3} width={Math.max(1, Math.abs(sx(v) - sx(base)))} height={row - 6} fill={tone} opacity={0.85}>
            <title>{`${b.variable} at ${which} (${fmt(which === 'low' ? b.low_input : b.high_input)}): ${output} = ${fmt(v)}`}</title>
          </rect>
        );
        return (
          <g key={b.variable} data-testid="tornado-bar">
            <text x={label - 6} y={y + row / 2 + 3} fontSize={11} textAnchor="end" fill="var(--wf-fg)">{b.variable}</text>
            {seg(b.output_at_low!, 'var(--wf-info)', 'low')}
            {seg(b.output_at_high!, 'var(--wf-warning)', 'high')}
          </g>
        );
      })}
      <line x1={sx(base)} x2={sx(base)} y1={PAD.t} y2={height - PAD.b} stroke="var(--wf-fg-muted)" />
      {ticks(lo, hi).map((t) => (
        <text key={t} x={sx(t)} y={height - 10} fontSize={10} textAnchor="middle" fill="var(--wf-fg-subtle)">{fmt(t)}</text>
      ))}
    </svg>
  );
}
