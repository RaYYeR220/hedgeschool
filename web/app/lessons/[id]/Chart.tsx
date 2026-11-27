// A small, precise line chart in SVG: hairline axes, a handful of ticks, the series drawn up to the playhead.

type Pt = { x: number; y: number };

type Props = {
  points: Pt[];
  xMax: number;
  yMin: number;
  yMax: number;
  log?: boolean;
  yTicks: number[];
  yFmt: (v: number) => string;
  /** raw points shown as dots under a smoothed line */
  smooth?: number;
  label: string;
  marks?: { x: number; label: string }[];
};

const W = 560, H = 190, L = 44, R = 12, T = 12, B = 26;

export function LineChart({ points, xMax, yMin, yMax, log, yTicks, yFmt, smooth, label, marks = [] }: Props) {
  const fy = (v: number) => {
    const a = log ? Math.log10(Math.max(v, yMin)) : v, lo = log ? Math.log10(yMin) : yMin, hi = log ? Math.log10(yMax) : yMax;
    const k = (a - lo) / (hi - lo || 1);
    return T + (1 - Math.max(0, Math.min(1, k))) * (H - T - B);
  };
  const fx = (x: number) => L + (Math.max(0, Math.min(xMax, x)) / (xMax || 1)) * (W - L - R);
  const xTicks = niceTicks(xMax);
  let line = points;
  if (smooth && points.length > 2) {
    line = points.map((p, i) => {
      const lo = Math.max(0, i - smooth + 1), win = points.slice(lo, i + 1);
      return { x: p.x, y: win.reduce((s, q) => s + q.y, 0) / win.length };
    });
  }
  const d = line.map((p, i) => `${i ? "L" : "M"}${fx(p.x).toFixed(1)},${fy(p.y).toFixed(1)}`).join("");
  const last = line[line.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={label} style={{ display: "block", overflow: "visible" }}>
      {yTicks.map((v) => (
        <g key={`y${v}`}>
          <line x1={L} x2={W - R} y1={fy(v)} y2={fy(v)} stroke="rgba(238,244,241,.10)" />
          <text x={L - 8} y={fy(v) + 3.5} textAnchor="end" fontSize="10.5" fill="rgba(238,244,241,.54)" fontFamily="var(--mono)">
            {yFmt(v)}
          </text>
        </g>
      ))}
      <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="rgba(238,244,241,.28)" />
      {xTicks.map((v) => (
        <text key={`x${v}`} x={fx(v)} y={H - B + 16} textAnchor="middle" fontSize="10.5" fill="rgba(238,244,241,.54)" fontFamily="var(--mono)">
          {v}
        </text>
      ))}
      {marks.map((m) => (
        <g key={`m${m.x}`}>
          <line x1={fx(m.x)} x2={fx(m.x)} y1={T} y2={H - B} stroke="rgba(238,244,241,.5)" strokeDasharray="2 3" />
          <text x={fx(m.x) + 4} y={T + 9} fontSize="10.5" fill="rgba(238,244,241,.76)" fontFamily="var(--mono)">
            {m.label}
          </text>
        </g>
      ))}
      {smooth
        ? points.map((p, i) => <circle key={i} cx={fx(p.x)} cy={fy(p.y)} r="1.6" fill="rgba(238,244,241,.38)" />)
        : null}
      {points.length > 1 ? <path d={d} fill="none" stroke="#ffb547" strokeWidth="1.5" strokeLinejoin="round" /> : null}
      {last ? <circle cx={fx(last.x)} cy={fy(last.y)} r="3.2" fill="#ffb547" /> : null}
    </svg>
  );
}

function niceTicks(max: number): number[] {
  if (max <= 0) return [0];
  const raw = max / 4, mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = 0; v <= max + 1e-9; v += step) out.push(Math.round(v));
  return out;
}
