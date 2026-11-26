// Byte-level check of a Hedgeschool run log, mirroring `hedgeschool verify`.
// Each line is the event JSON with its hash appended as the last field; the hash is
// sha256 of the line with that field removed, and every event names the previous hash.

export const GENESIS = "0".repeat(64);

export type ChainResult = { ok: boolean; firstBad: number | null; count: number; head: string | null };

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function verifyLines(raw: string[]): Promise<ChainResult> {
  const lines = raw.filter((l) => l.trim().length > 0);
  let prev = GENESIS;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const cut = line.lastIndexOf(',"hash":"');
    if (cut < 0 || !line.endsWith('"}')) return { ok: false, firstBad: i, count: lines.length, head: null };
    const body = line.slice(0, cut) + "}";
    const hash = line.slice(cut + 9, -2);
    let ev: { seq?: number; prev?: string };
    try {
      ev = JSON.parse(line);
    } catch {
      return { ok: false, firstBad: i, count: lines.length, head: null };
    }
    if (ev.seq !== i || ev.prev !== prev || (await sha256Hex(body)) !== hash) {
      return { ok: false, firstBad: i, count: lines.length, head: null };
    }
    prev = hash;
  }
  return { ok: true, firstBad: null, count: lines.length, head: lines.length ? prev : null };
}
