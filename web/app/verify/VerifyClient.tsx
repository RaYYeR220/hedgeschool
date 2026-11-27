"use client";

import { useCallback, useRef, useState } from "react";
import { verifyLines } from "@/lib/chain";
import { inspectLink, tamperOne, type LinkInfo, type Tamper } from "@/lib/chain-detail";
import { short } from "@/lib/format";
import styles from "./verify.module.css";

type Result = {
  source: string;
  ok: boolean;
  count: number;
  firstBad: number | null;
  head: string | null;
  links: LinkInfo[];
};

const splitLines = (text: string) => text.split(/\r?\n/).filter((l) => l.trim().length > 0);

export function VerifyClient({ sampleRun }: { sampleRun: string | null }) {
  const [lines, setLines] = useState<string[] | null>(null);
  const [original, setOriginal] = useState<string[] | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [tamper, setTamper] = useState<Tamper | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [paste, setPaste] = useState("");
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const check = useCallback(async (ls: string[], source: string) => {
    setBusy(true);
    setError(null);
    try {
      if (!ls.length) throw new Error("There are no lines to check. A run log has one JSON event per line.");
      const r = await verifyLines(ls);
      const around: number[] = [];
      if (r.firstBad !== null) for (let i = r.firstBad - 1; i <= r.firstBad + 1; i++) if (i >= 0 && i < ls.length) around.push(i);
      const links = await Promise.all(around.map((i) => inspectLink(ls, i)));
      setLines(ls);
      setResult({ source, ok: r.ok, count: r.count, firstBad: r.firstBad, head: r.head, links });
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  const loadText = useCallback(
    (text: string, source: string) => {
      const ls = splitLines(text);
      setOriginal(ls);
      setTamper(null);
      check(ls, source);
    },
    [check],
  );

  const loadSample = useCallback(async () => {
    if (!sampleRun) return;
    setBusy(true);
    try {
      const res = await fetch(`/runs/${encodeURIComponent(sampleRun)}/log.jsonl`, { cache: "no-store" });
      if (!res.ok) throw new Error(`The sample log could not be loaded (HTTP ${res.status}).`);
      loadText(await res.text(), `sample run ${sampleRun}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }, [sampleRun, loadText]);

  const readFile = useCallback(
    async (f: File | undefined | null) => {
      if (!f) return;
      if (f.size > 200 * 1024 * 1024) {
        setError("That file is over 200 MB. Run `hedgeschool verify` on it instead.");
        return;
      }
      loadText(await f.text(), f.name);
    },
    [loadText],
  );

  const doTamper = useCallback(() => {
    const base = original ?? lines;
    if (!base) return;
    const t = tamperOne(base);
    if (!t) {
      setError("No event in this log has a value that can be edited for the demonstration.");
      return;
    }
    setTamper(t.tamper);
    check(t.lines, result?.source ?? "log");
  }, [original, lines, check, result?.source]);

  const undo = useCallback(() => {
    if (!original) return;
    setTamper(null);
    check(original, result?.source ?? "log");
  }, [original, check, result?.source]);

  const bad = result?.firstBad ?? null;

  return (
    <div className="wrap">
      <header className={styles.head}>
        <h1>Verify a log</h1>
        <p>
          Every event in a run log carries the sha256 of the one before it. This page re-hashes each line in your browser
          with the same byte rule as <code>hedgeschool verify</code>. Nothing is uploaded.
        </p>
      </header>

      <div className={styles.tools}>
        <div
          className={`${styles.drop} ${drag ? styles.dropOn : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            readFile(e.dataTransfer.files?.[0]);
          }}
        >
          <p className={styles.dropTitle}>Drop a log.jsonl here</p>
          <p className={styles.dropSub}>or</p>
          <button className="btn btn-g btn-sm" onClick={() => fileRef.current?.click()}>
            Choose a file
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".jsonl,.json,.txt,application/json,text/plain"
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(e) => readFile(e.target.files?.[0])}
          />
        </div>
        <div className={styles.side}>
          <div className={styles.actions}>
            {sampleRun ? (
              <button className="btn btn-p" onClick={loadSample} disabled={busy}>
                Load the sample run
              </button>
            ) : null}
            <button className="btn btn-g" onClick={doTamper} disabled={busy || !(original ?? lines)}>
              Tamper with one event
            </button>
            {tamper ? (
              <button className="btn btn-g" onClick={undo} disabled={busy}>
                Undo the edit
              </button>
            ) : null}
          </div>
          <form
            className={styles.paste}
            onSubmit={(e) => {
              e.preventDefault();
              if (paste.trim()) loadText(paste, "pasted text");
            }}
          >
            <label htmlFor="paste">Or paste the lines</label>
            <textarea id="paste" rows={4} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder='{"seq":0,"ts":…,"hash":"…"}' spellCheck={false} />
            <button className="btn btn-g btn-sm" type="submit" disabled={!paste.trim() || busy}>
              Check the pasted lines
            </button>
          </form>
        </div>
      </div>

      {error ? <p className={styles.error}>{error}</p> : null}
      {busy ? <p className={styles.status}>Re-hashing…</p> : null}

      {result && lines ? (
        <section className={styles.result} aria-live="polite">
          <div className={`${styles.verdict} ${result.ok ? styles.ok : styles.broken}`}>
            {result.ok ? (
              <>
                <h2>Chain verified</h2>
                <p>
                  {result.count} events from {result.source}, each naming the hash of the one before. Head <span className="mono">{short(result.head, 8)}</span>.
                </p>
              </>
            ) : (
              <>
                <h2>Broken at event #{bad}</h2>
                <p>
                  {result.count} events from {result.source}. Events 0 to {Math.max(0, (bad ?? 0) - 1)} check out; nothing from #{bad} on can be trusted.
                </p>
              </>
            )}
          </div>

          <div className={styles.strip} aria-label={`${result.count} events`}>
            {lines.map((_, i) => (
              <i
                key={i}
                className={bad === null || i < bad ? styles.cOk : i === bad ? styles.cBad : styles.cOff}
                title={`#${i}`}
              />
            ))}
          </div>
          <p className={styles.legend}>
            <span><i className={styles.cOk} /> re-hashed and linked</span>
            {bad !== null ? (
              <>
                <span><i className={styles.cBad} /> first broken link</span>
                <span><i className={styles.cOff} /> after the break, unverifiable</span>
              </>
            ) : null}
          </p>

          {tamper && bad !== null ? (
            <div className={styles.edit}>
              <h3>What was edited</h3>
              <p>
                Event #{tamper.index}: {tamper.field} changed from <code>{tamper.before}</code> to <code>{tamper.after}</code>. Its stored hash
                was left as it was.
              </p>
            </div>
          ) : null}

          {result.links.length ? (
            <div className={styles.links}>
              <h3>The links around the break</h3>
              <ol>
                {result.links.map((l) => (
                  <li key={l.index} className={l.index === bad ? styles.linkBad : undefined}>
                    <p className={styles.linkHead}>
                      <span className="mono">#{l.index}</span> {l.kind ?? "unreadable line"}
                      {l.actor ? <span className="muted"> by {l.actor}</span> : null}
                    </p>
                    <dl>
                      <div>
                        <dt>prev it names</dt>
                        <dd className={l.prevOk ? undefined : styles.no}>
                          {short(l.prev, 10)} {l.prevOk ? "matches the hash stored on the line before" : "does not match the line before"}
                        </dd>
                      </div>
                      <div>
                        <dt>hash it stores</dt>
                        <dd>{short(l.stored, 10)}</dd>
                      </div>
                      <div>
                        <dt>hash its bytes give</dt>
                        <dd className={l.hashOk ? undefined : styles.no}>
                          {short(l.recomputed, 10)} {l.hashOk ? "same" : "different: the line was changed after it was hashed"}
                        </dd>
                      </div>
                      {!l.seqOk ? (
                        <div>
                          <dt>sequence</dt>
                          <dd className={styles.no}>
                            says {l.seq ?? "nothing"}, expected {l.index}
                          </dd>
                        </div>
                      ) : null}
                    </dl>
                  </li>
                ))}
              </ol>
              {tamper && bad !== null ? (
                <p className={styles.explain}>
                  Rewriting #{bad}&rsquo;s stored hash to match its new bytes would not help: #{bad + 1} names the old hash as its
                  prev, so the break would move one link down, and so on to the end of the log, whose head is published with the
                  run.
                </p>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : !error && !busy ? (
        <p className={styles.status}>Load the sample run to see a verified chain, then tamper with it to watch it break.</p>
      ) : null}
    </div>
  );
}
