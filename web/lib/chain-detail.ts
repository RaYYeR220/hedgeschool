// Explains a chain verdict from lib/chain.ts: for any line, the hash it stores, the hash its bytes give,
// and whether its `prev` names the line before it. Uses the same byte rule as verifyLines.

export type LinkInfo = {
  index: number;
  seq: number | null;
  kind: string | null;
  actor: string | null;
  prev: string | null;
  stored: string | null;
  recomputed: string | null;
  hashOk: boolean;
  prevOk: boolean;
  seqOk: boolean;
};

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function inspectLink(lines: string[], i: number): Promise<LinkInfo> {
  const line = lines[i] ?? "";
  const cut = line.lastIndexOf(',"hash":"');
  let ev: { seq?: number; kind?: string; actor?: string; prev?: string } = {};
  try {
    ev = JSON.parse(line);
  } catch {}
  const stored = cut >= 0 && line.endsWith('"}') ? line.slice(cut + 9, -2) : null;
  const recomputed = cut >= 0 ? await sha256Hex(line.slice(0, cut) + "}") : null;
  let prevStored = "0".repeat(64);
  if (i > 0) {
    const pl = lines[i - 1] ?? "";
    const pc = pl.lastIndexOf(',"hash":"');
    prevStored = pc >= 0 ? pl.slice(pc + 9, -2) : "";
  }
  return {
    index: i,
    seq: typeof ev.seq === "number" ? ev.seq : null,
    kind: ev.kind ?? null,
    actor: ev.actor ?? null,
    prev: ev.prev ?? null,
    stored,
    recomputed,
    hashOk: !!stored && stored === recomputed,
    prevOk: ev.prev === prevStored,
    seqOk: ev.seq === i,
  };
}

export type Tamper = { index: number; field: string; before: string; after: string };

/** Changes one value in one event, the way someone polishing a result might, and leaves its hash alone. */
export function tamperOne(lines: string[]): { lines: string[]; tamper: Tamper } | null {
  const pick = (pred: (l: string) => boolean) => {
    for (let i = lines.length - 1; i >= 0; i--) if (pred(lines[i])) return i;
    return -1;
  };
  const tries: { i: number; re: RegExp; field: string; to: (v: string) => string }[] = [
    {
      i: pick((l) => l.includes('"kind":"exam.sat"') && l.includes('"who":"graduate"')),
      re: /"accuracy":(-?[0-9.eE+-]+)/,
      field: "payload.accuracy of the graduate's exam",
      to: (v) => String(Math.min(1, Math.round((Number(v) + 0.5) * 1000) / 1000)),
    },
    {
      i: pick((l) => l.includes('"kind":"ledger.charge"')),
      re: /"usd":(-?[0-9.eE+-]+)/,
      field: "payload.usd of a ledger charge",
      to: () => "0.0",
    },
  ];
  for (const t of tries) {
    if (t.i < 0) continue;
    const m = lines[t.i].match(t.re);
    if (!m) continue;
    const after = t.to(m[1]);
    if (after === m[1]) continue;
    const out = lines.slice();
    out[t.i] = lines[t.i].replace(t.re, m[0].replace(m[1], after));
    return { lines: out, tamper: { index: t.i, field: t.field, before: m[1], after } };
  }
  // anything else: flip one digit in the middle event's payload
  const i = Math.floor(lines.length / 2);
  const at = lines[i]?.indexOf('"payload":');
  if (at === undefined || at < 0) return null;
  const j = lines[i].slice(at).search(/[0-9]/);
  if (j < 0) return null;
  const k = at + j, d = lines[i][k];
  const nd = d === "9" ? "8" : String(Number(d) + 1);
  const out = lines.slice();
  out[i] = lines[i].slice(0, k) + nd + lines[i].slice(k + 1);
  return { lines: out, tamper: { index: i, field: "one digit in the payload", before: d, after: nd } };
}
