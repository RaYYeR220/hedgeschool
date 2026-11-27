// Small, dependency-free formatters shared by server and client code.

export const pct = (x: number | undefined | null, digits = 0): string =>
  x == null || !Number.isFinite(x) ? "–" : `${(x * 100).toFixed(digits)}%`;

/** Percent with one decimal only when it carries information (39.5% but 40%, 0%, 100%). */
export const pctSmart = (x: number | undefined | null): string => {
  if (x == null || !Number.isFinite(x)) return "–";
  const v = x * 100;
  return Number.isInteger(Math.round(v * 10) / 10) && Math.abs(v - Math.round(v)) < 0.05 ? `${Math.round(v)}%` : `${v.toFixed(1)}%`;
};

export const usd = (x: number | undefined | null, digits?: number): string => {
  if (x == null || !Number.isFinite(x)) return "–";
  const d = digits ?? (x !== 0 && Math.abs(x) < 0.1 ? 4 : 2);
  return `$${x.toFixed(d)}`;
};

export const short = (h: string | undefined | null, n = 4): string =>
  !h ? "–" : h.length <= 2 * n + 1 ? h : `${h.slice(0, n)}…${h.slice(-n)}`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "26 Nov 2026" from unix seconds, in UTC so server and browser agree. */
export const dateOf = (ts: number | undefined | null): string => {
  if (ts == null || !Number.isFinite(ts)) return "–";
  const d = new Date(ts * 1000);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
};

/** "26 Nov 2026 17:22 UTC" from an ISO string. */
export const stampOf = (iso: string): string => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getUTCHours()).padStart(2, "0"), mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()} ${hh}:${mm} UTC`;
};

/** mm:ss or h:mm:ss for a duration in seconds. */
export const clock = (s: number): string => {
  const t = Math.max(0, Math.floor(s));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  const p = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${p(m)}:${p(sec)}` : `${p(m)}:${p(sec)}`;
};

/** "casual-date-resolution" → "Casual date resolution". */
export const skillTitle = (s: string | undefined | null): string => {
  if (!s) return "Untitled skill";
  const t = s.replace(/[-_]+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

/** Who sat the exam, in the order the board reads, with plain names. */
export const SITTERS: { key: string; label: string }[] = [
  { key: "base", label: "Student, untaught" },
  { key: "base+3shot", label: "Student with 3 solved examples" },
  { key: "reference", label: "Reference model" },
  { key: "reference+3shot", label: "Reference with 3 solved examples" },
  { key: "graduate", label: "Graduate" },
];

export const sitterLabel = (who: string): string => SITTERS.find((s) => s.key === who)?.label ?? who;

export const orderedScores = (scores: Record<string, number> | undefined): { key: string; label: string; value: number }[] => {
  if (!scores) return [];
  const known = SITTERS.filter((s) => typeof scores[s.key] === "number").map((s) => ({ ...s, value: scores[s.key] }));
  const extra = Object.keys(scores)
    .filter((k) => !SITTERS.some((s) => s.key === k))
    .map((k) => ({ key: k, label: k, value: scores[k] }));
  return [...known, ...extra];
};

export const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

/** The model id without its organisation prefix: "Qwen/Qwen3.5-0.8B" → "Qwen3.5-0.8B". */
export const modelName = (id: string | undefined | null): string => (id ? id.split("/").pop() ?? id : "–");
