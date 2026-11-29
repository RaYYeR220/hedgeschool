"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { verifyLines, type ChainResult } from "@/lib/chain";
import { buildTimeline, deriveState, indexAt, parseLines, type Timeline } from "@/lib/replay";
import { clock, dateOf, modelName, short, skillTitle } from "@/lib/format";
import type { RunEvent, Summary } from "@/lib/types";
import {
  BudgetPanel, ChecksPanel, CurvesPanel, DoubleEntryPanel, ExamBoardPanel, FeedPanel, Lanes, MachinesPanel,
  MarketPanel, ReceiptPanel, SealedExamPanel, SignoffPanel,
} from "./panels";
import styles from "./replay.module.css";

// panels redraw only when the playhead crosses an event, not on every clock tick
const MLanes = memo(Lanes), MBudget = memo(BudgetPanel), MMachines = memo(MachinesPanel), MDouble = memo(DoubleEntryPanel);
const MSealed = memo(SealedExamPanel), MMarket = memo(MarketPanel), MCurves = memo(CurvesPanel), MBoard = memo(ExamBoardPanel);
const MChecks = memo(ChecksPanel), MReceipt = memo(ReceiptPanel), MFeed = memo(FeedPanel);

type Props = { id: string; summary: Summary | null; staticLog: boolean; liveApi: string | null };

type Chain =
  | { state: "checking" }
  | { state: "ok"; count: number; head: string | null }
  | { state: "broken"; at: number; count: number }
  | { state: "live"; count: number; brokenAt: number | null };

const SPEEDS = [1, 10, 60] as const;

export function Replay({ id, summary, staticLog, liveApi: envApi }: Props) {
  // a school other than the default can be followed with ?api=<url>
  const [liveApi] = useState<string | null>(() =>
    typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("api") || envApi : envApi);
  const [load, setLoad] = useState<{ status: "loading" | "ready" | "error"; message?: string }>({ status: "loading" });
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [chain, setChain] = useState<Chain>({ state: "checking" });
  const [live, setLive] = useState(false);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(10);
  const timeRef = useRef(0);
  const followRef = useRef(true);

  // the static replay: fetch the exported log, check the chain byte for byte, then start playing
  useEffect(() => {
    if (!staticLog) {
      if (liveApi) setLive(true);
      else setLoad({ status: "error", message: "This run has no exported log." });
      return;
    }
    let gone = false;
    (async () => {
      try {
        const res = await fetch(`/runs/${encodeURIComponent(id)}/log.jsonl`, { cache: "no-store" });
        if (!res.ok) throw new Error(`The log could not be loaded (HTTP ${res.status}).`);
        const text = await res.text();
        const { lines, events: evs, badLine } = parseLines(text);
        if (gone) return;
        setEvents(evs);
        setLoad({ status: "ready" });
        const r: ChainResult = await verifyLines(lines);
        if (gone) return;
        if (badLine !== null) setChain({ state: "broken", at: badLine, count: lines.length });
        else if (r.ok) setChain({ state: "ok", count: r.count, head: r.head });
        else setChain({ state: "broken", at: r.firstBad ?? 0, count: r.count });
        const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (reduce) {
          const tl = buildTimeline(evs);
          timeRef.current = tl.total;
          setTime(tl.total);
        } else setPlaying(true);
      } catch (e) {
        if (!gone) setLoad({ status: "error", message: e instanceof Error ? e.message : String(e) });
      }
    })();
    return () => {
      gone = true;
    };
  }, [id, staticLog, liveApi]);

  // live mode: follow an active run on the school's API; links are checked as events arrive
  useEffect(() => {
    if (!live || !liveApi) return;
    setEvents([]);
    setChain({ state: "live", count: 0, brokenAt: null });
    setLoad({ status: "ready" });
    followRef.current = true;
    const es = new EventSource(`${liveApi.replace(/\/$/, "")}/api/runs/${encodeURIComponent(id)}/events`);
    const buf: RunEvent[] = [];
    let flush = 0;
    es.onmessage = (m) => {
      try {
        buf.push(JSON.parse(m.data) as RunEvent);
      } catch {
        return;
      }
      if (!flush)
        flush = window.setTimeout(() => {
          flush = 0;
          const add = buf.splice(0);
          setEvents((prev) => {
            const next = [...prev, ...add];
            let brokenAt: number | null = null;
            for (let i = 0; i < next.length; i++) {
              const want = i ? next[i - 1].hash : "0".repeat(64);
              if (next[i].seq !== i || next[i].prev !== want) {
                brokenAt = i;
                break;
              }
            }
            setChain({ state: "live", count: next.length, brokenAt });
            return next;
          });
        }, 120);
    };
    es.onerror = () => {
      if (es.readyState === EventSource.CLOSED) setLoad((l) => (l.status === "ready" ? l : { status: "error", message: "The live stream closed." }));
    };
    return () => {
      es.close();
      clearTimeout(flush);
    };
  }, [live, liveApi, id]);

  const tl: Timeline = useMemo(() => buildTimeline(events), [events]);

  // in live mode the playhead sits on the newest event unless the viewer scrubs back
  useEffect(() => {
    if (live && followRef.current) {
      timeRef.current = tl.total;
      setTime(tl.total);
    }
  }, [live, tl.total]);

  // the clock: advance the playhead while playing, at the chosen speed
  useEffect(() => {
    if (!playing || live) return;
    let raf = 0, last = performance.now(), lastPaint = 0;
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      const next = Math.min(tl.total, timeRef.current + dt * speed);
      timeRef.current = next;
      if (now - lastPaint > 66 || next >= tl.total) {
        lastPaint = now;
        setTime(next);
      }
      if (next >= tl.total) {
        setPlaying(false);
        return;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, tl.total, live]);

  const seek = useCallback(
    (t: number) => {
      const v = Math.max(0, Math.min(tl.total, t));
      timeRef.current = v;
      setTime(v);
      followRef.current = v >= tl.total;
    },
    [tl.total],
  );

  const togglePlay = useCallback(() => {
    if (live) return;
    if (!playing && timeRef.current >= tl.total) seek(0);
    setPlaying((p) => !p);
  }, [live, playing, tl.total, seek]);

  // space bar plays and pauses, unless the viewer is typing or on a control
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.code !== "Space" || el.closest("input, textarea, button, select, summary, a")) return;
      e.preventDefault();
      togglePlay();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [togglePlay]);

  const upto = indexAt(tl, time);
  const state = useMemo(() => deriveState(tl, upto, upto >= 0 ? tl.t[upto] : 0), [tl, upto]);
  const onSeek = useCallback(
    (t: number) => {
      setPlaying(false);
      seek(t);
    },
    [seek],
  );
  const phaseNow = state.phase;
  const models = summary?.faculty_models ?? (tl.events[0]?.payload?.models as Record<string, string> | undefined);
  const skill = summary?.skill ?? summary?.syllabus?.skill_name;

  return (
    <div className={styles.app}>
      <header className={`wrap ${styles.head}`}>
        <div className={styles.crumbs}>
          <Link href="/lessons">Lessons</Link>
          <span aria-hidden="true">/</span>
          <span className="mono">{id}</span>
        </div>
        <div className={styles.titleRow}>
          <div>
            <h1 className={styles.h1}>{skill ? skillTitle(skill) : "Lesson replay"}</h1>
            {summary?.request ? <p className={styles.request}>{summary.request}</p> : null}
          </div>
          <ChainBadge chain={chain} />
        </div>
        <dl className={styles.meta}>
          {summary?.student ? (
            <div>
              <dt>Student</dt>
              <dd>{modelName(summary.student)}</dd>
            </div>
          ) : null}
          {models?.dean ? (
            <div>
              <dt>Faculty</dt>
              <dd>{[...new Set(Object.values(models))].join(", ")}</dd>
            </div>
          ) : null}
          {summary?.started ? (
            <div>
              <dt>Enrolled</dt>
              <dd>{dateOf(summary.started)}</dd>
            </div>
          ) : null}
          {liveApi && staticLog ? (
            <div>
              <dt>Source</dt>
              <dd>
                <button className={styles.linkish} onClick={() => setLive((v) => !v)}>
                  {live ? "Back to the exported replay" : "Follow the live run"}
                </button>
              </dd>
            </div>
          ) : null}
        </dl>
      </header>

      {load.status === "error" ? (
        <div className="wrap">
          <p className={styles.notice}>{load.message}</p>
        </div>
      ) : load.status === "loading" ? (
        <div className="wrap">
          <p className={styles.notice}>Loading the run log…</p>
        </div>
      ) : (
        <>
          <div className={styles.transportWrap}>
            <div className={`wrap ${styles.transport}`}>
              <button
                className={styles.play}
                onClick={togglePlay}
                disabled={live}
                aria-label={playing ? "Pause the replay" : "Play the replay"}
              >
                {playing ? (
                  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="2" y="1" width="3.5" height="12" rx="1" fill="currentColor" /><rect x="8.5" y="1" width="3.5" height="12" rx="1" fill="currentColor" /></svg>
                ) : (
                  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 1.2v11.6a.6.6 0 0 0 .9.5l9.2-5.8a.6.6 0 0 0 0-1L3.9.7a.6.6 0 0 0-.9.5Z" fill="currentColor" /></svg>
                )}
              </button>
              <div className={styles.scrub}>
                <div className={styles.ticks} aria-hidden="true">
                  {tl.phases.map((p) => (
                    <i key={p.seq} style={{ left: `${tl.total ? (p.t / tl.total) * 100 : 0}%` }} title={p.name} />
                  ))}
                  <b style={{ width: `${tl.total ? (time / tl.total) * 100 : 0}%` }} />
                </div>
                <input
                  type="range"
                  min={0}
                  max={tl.total || 1}
                  step="any"
                  value={time}
                  onChange={(e) => {
                    setPlaying(false);
                    seek(Number(e.target.value));
                  }}
                  aria-label="Replay position"
                  aria-valuetext={`${clock(time)} of ${clock(tl.total)}, phase ${phaseNow ?? "start"}`}
                />
              </div>
              <p className={styles.clock}>
                <span className="mono">{clock(time)}</span>
                <span className="mono muted"> / {clock(tl.total)}</span>
              </p>
              <div className={styles.speeds} role="group" aria-label="Replay speed">
                {SPEEDS.map((s) => (
                  <button key={s} aria-pressed={speed === s} onClick={() => setSpeed(s)} disabled={live}>
                    ×{s}
                  </button>
                ))}
              </div>
              <p className={styles.phase}>
                {live ? <span className={styles.liveDot} aria-hidden="true" /> : null}
                {phaseNow ?? "Enrolling"}
                <span className="mono muted"> #{upto >= 0 ? tl.events[upto].seq : 0}</span>
              </p>
            </div>
          </div>

          <div className={`wrap ${styles.body}`}>
            {tl.rebuilt && !live ? (
              <p className={styles.rebuilt}>
                This log&rsquo;s clock was compressed when it was exported, so the replay paces events by their recorded
                training-step and exam durations.
              </p>
            ) : null}
            {chain.state === "broken" ? (
              <p className={styles.alarm}>
                The chain breaks at event #{chain.at}. Everything after it may have been edited; the replay is shown as
                stored. <Link href="/verify">See exactly where it breaks</Link>.
              </p>
            ) : null}

            <MLanes state={state} tl={tl} models={models} />

            <div className={styles.grid3}>
              <MBudget state={state} />
              <SignoffPanel state={state} now={time} live={live && liveApi ? { api: liveApi, runId: id } : null} />
              <MMachines state={state} live={live && liveApi ? { api: liveApi, runId: id } : null} />
            </div>

            <div className={styles.grid2}>
              <MDouble state={state} />
              <MSealed state={state} tl={tl} />
            </div>

            <MMarket state={state} />

            <MCurves state={state} />

            <div className={styles.grid2}>
              <MBoard state={state} />
              <MChecks state={state} chain={chain} />
            </div>

            <MReceipt state={state} runId={id} />

            <MFeed state={state} tl={tl} onSeek={onSeek} runId={id} staticLog={staticLog && !live} />
          </div>
        </>
      )}
    </div>
  );
}

function ChainBadge({ chain }: { chain: Chain }) {
  if (chain.state === "checking")
    return (
      <p className={styles.badge} role="status">
        <span className={styles.badgeDot} aria-hidden="true" />
        Checking the chain…
      </p>
    );
  if (chain.state === "ok")
    return (
      <p className={`${styles.badge} ${styles.badgeOk}`} role="status">
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.4 5.6 10.4 11.5 3.8" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
        <span>
          Chain verified · {chain.count} events · head <span className="mono">{short(chain.head, 4)}</span>
        </span>
      </p>
    );
  if (chain.state === "live")
    return (
      <p className={`${styles.badge} ${chain.brokenAt === null ? "" : styles.badgeBad}`} role="status">
        <span className={styles.liveDot} aria-hidden="true" />
        {chain.brokenAt === null
          ? `Live · ${chain.count} events · links continuous, byte check after the run`
          : `Live · link broken at #${chain.brokenAt}`}
      </p>
    );
  return (
    <p className={`${styles.badge} ${styles.badgeBad}`} role="status">
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
      Broken at #{chain.at} of {chain.count}
    </p>
  );
}
