/** Plain-SVG charts for Statistics Lab, drawn from the result payload (real data). Colours come from theme tokens. */
import { useId, type ReactNode } from 'react';

import type { BoxStats, Chart, ChartSeries } from '@/api/statisticsTypes';

import { dayToDate, fmt } from './statsModel';

const W = 560;
const H = 250;
const M = { top: 12, right: 16, bottom: 40, left: 58 };
const IW = W - M.left - M.right;
const IH = H - M.top - M.bottom;
const SERIES_COLORS = ['var(--wf-accent)', 'var(--wf-warning)', 'var(--wf-success)', 'var(--wf-danger)', 'var(--wf-fg-muted)', 'var(--wf-info)'];

/** "Nice" tick values covering [lo, hi]. */
export function niceTicks(lo: number, hi: number, count = 5): number[] {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [];
  if (lo === hi) return [lo];
  const span = hi - lo;
  const step0 = span / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const norm = step0 / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return out;
}

function extent(values: number[]): [number, number] {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of values) {
    if (!Number.isFinite(v)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (lo === Infinity) return [0, 1];
  if (lo === hi) return [lo - 1, hi + 1];
  const pad = (hi - lo) * 0.04;
  return [lo - pad, hi + pad];
}

function scale(d: [number, number], r: [number, number]) {
  return (v: number) => r[0] + ((v - d[0]) / (d[1] - d[0] || 1)) * (r[1] - r[0]);
}

function Frame({ title, children, xLabel, yLabel, testId }: { title: string; children: ReactNode; xLabel?: string | null; yLabel?: string | null; testId: string }) {
  const id = useId();
  return (
    <svg role="img" aria-labelledby={id} viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full max-w-[640px]" data-testid={testId}>
      <title id={id}>{title}</title>
      <g transform={`translate(${M.left},${M.top})`}>{children}</g>
      {xLabel && (
        <text x={M.left + IW / 2} y={H - 4} textAnchor="middle" fontSize={11} fill="var(--wf-fg-muted)">
          {xLabel}
        </text>
      )}
      {yLabel && (
        <text transform={`translate(12,${M.top + IH / 2}) rotate(-90)`} textAnchor="middle" fontSize={11} fill="var(--wf-fg-muted)">
          {yLabel}
        </text>
      )}
    </svg>
  );
}

function YAxis({ ticks, y }: { ticks: number[]; y: (v: number) => number }) {
  return (
    <g>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={0} x2={IW} y1={y(t)} y2={y(t)} stroke="var(--wf-line)" strokeWidth={0.5} />
          <text x={-6} y={y(t) + 3.5} textAnchor="end" fontSize={10} fill="var(--wf-fg-subtle)">
            {fmt(t, 3)}
          </text>
        </g>
      ))}
    </g>
  );
}

function XAxis({ ticks, x, time }: { ticks: number[]; x: (v: number) => number; time?: boolean }) {
  return (
    <g>
      <line x1={0} x2={IW} y1={IH} y2={IH} stroke="var(--wf-line-strong)" strokeWidth={1} />
      {ticks.map((t) => (
        <text key={t} x={x(t)} y={IH + 14} textAnchor="middle" fontSize={10} fill="var(--wf-fg-subtle)">
          {time ? dayToDate(t) : fmt(t, 3)}
        </text>
      ))}
    </g>
  );
}

function Legend({ series }: { series: ChartSeries[] }) {
  if (series.length < 2) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-fg-muted" aria-label="Legend">
      {series.map((s, i) => (
        <li key={s.name} className="flex items-center gap-1.5">
          <span aria-hidden="true" className="inline-block h-0.5 w-4" style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} />
          {s.name}
        </li>
      ))}
    </ul>
  );
}

export function HistogramChart({ chart }: { chart: Chart }) {
  const bins = chart.bins ?? [];
  if (bins.length === 0) return <p className="text-xs text-fg-subtle">No values to plot.</p>;
  const curves = chart.series ?? [];
  const maxCount = Math.max(1, ...bins.map((b) => b.count), ...curves.flatMap((s) => s.points.map((p) => p.y)));
  const x = scale([bins[0]!.lower, bins[bins.length - 1]!.upper === bins[0]!.lower ? bins[0]!.lower + 1 : bins[bins.length - 1]!.upper], [0, IW]);
  const y = scale([0, maxCount * 1.05], [IH, 0]);
  const xt = niceTicks(bins[0]!.lower, bins[bins.length - 1]!.upper);
  return (
    <>
      <Frame title={`${chart.title}: ${bins.length} bins`} xLabel={chart.x_label} yLabel={chart.y_label} testId="stat-histogram">
        <YAxis ticks={niceTicks(0, maxCount)} y={y} />
        {bins.map((b, i) => {
          const x0 = x(b.lower);
          const w = Math.max(1, x(b.upper) - x0 - (bins.length > 1 ? 1 : 0)) || IW;
          return (
            <rect key={i} data-testid="stat-histogram-bar" x={x0} y={y(b.count)} width={bins.length === 1 ? IW : w} height={IH - y(b.count)} fill="var(--wf-accent)" opacity={0.8}>
              <title>{`${fmt(b.lower)} – ${fmt(b.upper)}: ${b.count} values`}</title>
            </rect>
          );
        })}
        {curves.map((s, i) => (
          <polyline
            key={s.name}
            points={s.points.map((p) => `${x(p.x)},${y(p.y)}`).join(' ')}
            fill="none"
            stroke={SERIES_COLORS[(i + 1) % SERIES_COLORS.length]}
            strokeWidth={1.5}
          />
        ))}
        <XAxis ticks={xt} x={x} />
      </Frame>
      {curves.length > 0 && <Legend series={[{ name: 'Observed counts', points: [], style: 'line' }, ...curves]} />}
    </>
  );
}

export function BoxChart({ chart }: { chart: Chart }) {
  const boxes = (chart.boxes ?? []).filter((b) => b.median !== null);
  if (boxes.length === 0) return <p className="text-xs text-fg-subtle">No values to plot.</p>;
  const vals = boxes.flatMap((b) => [b.whisker_low!, b.whisker_high!, ...b.outliers]);
  const d = extent(vals);
  const y = scale(d, [IH, 0]);
  const band = IW / boxes.length;
  const bw = Math.min(48, band * 0.5);
  return (
    <Frame title={`${chart.title}: ${boxes.length} box(es)`} xLabel={chart.x_label} yLabel={chart.y_label} testId="stat-boxplot">
      <YAxis ticks={niceTicks(d[0], d[1])} y={y} />
      <line x1={0} x2={IW} y1={IH} y2={IH} stroke="var(--wf-line-strong)" />
      {boxes.map((b: BoxStats, i) => {
        const cx = band * i + band / 2;
        return (
          <g key={b.label} data-testid="stat-box">
            <title>{`${b.label}: n ${b.n}, median ${fmt(b.median)}, Q1 ${fmt(b.q1)}, Q3 ${fmt(b.q3)}, whiskers ${fmt(b.whisker_low)} – ${fmt(b.whisker_high)}, ${b.outliers.length} outlier(s)`}</title>
            <line x1={cx} x2={cx} y1={y(b.whisker_low!)} y2={y(b.whisker_high!)} stroke="var(--wf-fg-muted)" />
            <line x1={cx - bw / 4} x2={cx + bw / 4} y1={y(b.whisker_low!)} y2={y(b.whisker_low!)} stroke="var(--wf-fg-muted)" />
            <line x1={cx - bw / 4} x2={cx + bw / 4} y1={y(b.whisker_high!)} y2={y(b.whisker_high!)} stroke="var(--wf-fg-muted)" />
            <rect x={cx - bw / 2} y={y(b.q3!)} width={bw} height={Math.max(1, y(b.q1!) - y(b.q3!))} fill="var(--wf-accent-soft)" stroke="var(--wf-accent)" />
            <line x1={cx - bw / 2} x2={cx + bw / 2} y1={y(b.median!)} y2={y(b.median!)} stroke="var(--wf-accent)" strokeWidth={2} />
            {b.mean !== null && <circle cx={cx} cy={y(b.mean)} r={2.5} fill="var(--wf-fg)" />}
            {b.outliers.map((o, j) => (
              <circle key={j} cx={cx} cy={y(o)} r={2.5} fill="none" stroke="var(--wf-danger)" />
            ))}
            <text x={cx} y={IH + 14} textAnchor="middle" fontSize={10} fill="var(--wf-fg-subtle)">
              {b.label.length > 14 ? `${b.label.slice(0, 13)}…` : b.label}
            </text>
          </g>
        );
      })}
    </Frame>
  );
}

/** Scatter, line, and Q-Q charts: every series is drawn as points, a line or a dashed line. */
export function XYChart({ chart }: { chart: Chart }) {
  const series = chart.series ?? [];
  const pts = series.flatMap((s) => s.points);
  if (pts.length === 0) return <p className="text-xs text-fg-subtle">No values to plot.</p>;
  const dx = extent(pts.map((p) => p.x));
  const dy = extent(pts.map((p) => p.y));
  const x = scale(dx, [0, IW]);
  const y = scale(dy, [IH, 0]);
  const testId = chart.kind === 'line' ? 'stat-line' : chart.kind === 'qq' ? 'stat-qq' : 'stat-scatter';
  return (
    <>
      <Frame title={`${chart.title}: ${series.map((s) => `${s.name} (${s.points.length} points)`).join(', ')}`} xLabel={chart.x_label} yLabel={chart.y_label} testId={testId}>
        <YAxis ticks={niceTicks(dy[0], dy[1])} y={y} />
        {series.map((s, i) => {
          const color = SERIES_COLORS[i % SERIES_COLORS.length];
          if (s.style === 'points')
            return (
              <g key={s.name} data-testid="stat-points">
                {s.points.map((p, j) => (
                  <circle key={j} cx={x(p.x)} cy={y(p.y)} r={2.6} fill={color} fillOpacity={0.55} />
                ))}
              </g>
            );
          return (
            <polyline
              key={s.name}
              data-testid={s.style === 'dashed' ? 'stat-dashed' : 'stat-polyline'}
              points={s.points.map((p) => `${x(p.x)},${y(p.y)}`).join(' ')}
              fill="none"
              stroke={color}
              strokeWidth={1.6}
              strokeDasharray={s.style === 'dashed' ? '5 4' : undefined}
            />
          );
        })}
        <XAxis ticks={niceTicks(dx[0], dx[1], chart.x_is_time ? 4 : 5)} x={x} time={chart.x_is_time} />
      </Frame>
      <Legend series={series} />
    </>
  );
}

export function BarChart({ chart }: { chart: Chart }) {
  const bars = chart.bars ?? [];
  if (bars.length === 0) return <p className="text-xs text-fg-subtle">No values to plot.</p>;
  const known = bars.map((b) => b.value).filter((v): v is number => v !== null && Number.isFinite(v));
  const lo = Math.min(0, ...known);
  const hi = Math.max(0, ...known);
  const d: [number, number] = lo === hi ? [0, 1] : [lo, hi + (hi - lo) * 0.05];
  const y = scale(d, [IH, 0]);
  const band = IW / bars.length;
  return (
    <Frame title={`${chart.title}: ${bars.length} bars`} xLabel={chart.x_label} yLabel={chart.y_label} testId="stat-bar">
      <YAxis ticks={niceTicks(d[0], d[1])} y={y} />
      <line x1={0} x2={IW} y1={y(0)} y2={y(0)} stroke="var(--wf-line-strong)" />
      {bars.map((b, i) => {
        const x0 = band * i + band * 0.12;
        const w = Math.max(1, band * 0.76);
        return (
          <g key={`${b.label}-${i}`}>
            <title>{`${b.label}: ${b.value === null ? 'not computable' : fmt(b.value)}`}</title>
            {b.value === null ? (
              <text x={x0 + w / 2} y={y(0) - 4} textAnchor="middle" fontSize={9} fill="var(--wf-fg-subtle)">
                n/a
              </text>
            ) : (
              <rect data-testid="stat-bar-rect" x={x0} y={Math.min(y(0), y(b.value))} width={w} height={Math.max(0.5, Math.abs(y(b.value) - y(0)))} fill="var(--wf-accent)" opacity={0.85} />
            )}
            {bars.length <= 16 && (
              <text x={x0 + w / 2} y={IH + 14} textAnchor="middle" fontSize={10} fill="var(--wf-fg-subtle)">
                {b.label.length > 10 ? `${b.label.slice(0, 9)}…` : b.label}
              </text>
            )}
          </g>
        );
      })}
    </Frame>
  );
}

export function StatChart({ chart }: { chart: Chart }) {
  let body: ReactNode;
  if (chart.kind === 'histogram') body = <HistogramChart chart={chart} />;
  else if (chart.kind === 'box') body = <BoxChart chart={chart} />;
  else if (chart.kind === 'bar') body = <BarChart chart={chart} />;
  else body = <XYChart chart={chart} />;
  return (
    <figure className="flex min-w-0 flex-col gap-1" data-testid="stat-chart">
      <figcaption className="text-xs font-medium text-fg">{chart.title}</figcaption>
      {body}
      {chart.note && <p className="text-[11px] text-fg-subtle">{chart.note}</p>}
    </figure>
  );
}
