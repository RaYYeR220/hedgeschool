"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { FACULTY, FACULTY_ROLE, describe, isPrivate, type Faculty, type LaneItem, type ReplayState, type Timeline } from "@/lib/replay";
import { clock, pctSmart, short, sitterLabel, SITTERS, usd } from "@/lib/format";
import { LineChart } from "./Chart";
import styles from "./replay.module.css";

const NAMES: Record<Faculty, string> = { dean: "Dean", examiner: "Examiner", tutor: "Tutor", bursar: "Bursar" };
const APPROVAL_WINDOW_S = 900;

function Panel({ title, aside, children, className = "" }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`${styles.panel} ${className}`} aria-label={title}>
      <header className={styles.panelHead}>
        <h2>{title}</h2>
        {aside ? <div className={styles.panelAside}>{aside}</div> : null}
      </header>
      {children}
    </section>
  );
}

const Empty = ({ children }: { children: ReactNode }) => <p className={styles.empty}>{children}</p>;

const num = (x: unknown): number | undefined => (typeof x === "number" && Number.isFinite(x) ? x : undefined);

/* ---------------------------------------------------------------- faculty lanes */

const SOURCE_LABELS: Record<string, string> = {
  llm: "Faculty and reference tokens",
  gpu: "GPU time on Vast",
  "vast.gpu": "GPU time on Vast",
  "vast.brains": "Faculty server on Vast",
};

function sourceLabel(k: string): string {
  return SOURCE_LABELS[k] ?? k;
}

export function Lanes({ state, tl, models }: { state: ReplayState; tl: Timeline; models?: Record<string, string> }) {
  return (
    <section className={styles.lanes} aria-label="Faculty">
      {FACULTY.map((f) => (
        <Lane key={f} who={f} items={state.lanes[f]} marks={state.laneMarks[f]} total={tl.total} now={tl.t[state.upto] ?? 0} model={models?.[f]} />
      ))}
    </section>
  );
}

type Group = { sealed: true; items: LaneItem[] } | { sealed: false; item: LaneItem };

function Lane({ who, items, marks, total, now, model }: { who: Faculty; items: LaneItem[]; marks: ReplayState["laneMarks"][Faculty]; total: number; now: number; model?: string }) {
  const listRef = useRef<HTMLOListElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = listRef.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items]);

  const groups: Group[] = [];
  for (const it of items) {
    const g = groups[groups.length - 1];
    if (it.sealed && g && g.sealed) g.items.push(it);
    else if (it.sealed) groups.push({ sealed: true, items: [it] });
    else groups.push({ sealed: false, item: it });
  }
  const last = items[items.length - 1];

  return (
    <article className={styles.lane} aria-label={NAMES[who]}>
      <header className={styles.laneHead}>
        <div>
          <h3>{NAMES[who]}</h3>
          <p>{FACULTY_ROLE[who]}</p>
        </div>
        {model ? <span className="mono">{model}</span> : null}
      </header>
      <div className={styles.track} aria-hidden="true">
        {marks.map((m, i) => (
          <i key={i} className={styles[`mk_${m.kind}`]} style={{ left: `${total ? (m.t / total) * 100 : 0}%` }} />
        ))}
        <b style={{ left: `${total ? (now / total) * 100 : 0}%` }} />
      </div>
      <ol
        ref={listRef}
        className={styles.laneList}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        aria-live="off"
      >
        {groups.length === 0 ? <li className={styles.quiet}>Not called on yet.</li> : null}
        {groups.map((g, gi) =>
          g.sealed ? (
            <li key={`s${g.items[0].seq}`} className={styles.sealed}>
              <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="5.2" width="8" height="5.8" rx="1.2" fill="none" stroke="currentColor" /><path d="M3.8 5.2V3.8a2.2 2.2 0 0 1 4.4 0v1.4" fill="none" stroke="currentColor" /></svg>
              <span>
                {g.items.length} sealed {g.items.length === 1 ? "entry" : "entries"}. The Examiner&rsquo;s work opens when the exam is sat.
              </span>
            </li>
          ) : (
            <LaneEntry key={g.item.seq} it={g.item} fresh={g.item === last && gi === groups.length - 1} />
          ),
        )}
      </ol>
    </article>
  );
}

function prettyArgs(raw: string): string {
  try {
    const o = JSON.parse(raw);
    if (o && typeof o === "object" && typeof o.code === "string") return o.code;
    return JSON.stringify(o, null, 1);
  } catch {
    return raw.replace(/\\n/g, "\n").replace(/\\"/g, '"');
  }
}

function LaneEntry({ it, fresh }: { it: LaneItem; fresh: boolean }) {
  if (it.type === "say")
    return (
      <li className={`${styles.say} ${fresh ? styles.fresh : ""}`}>
        {it.thought ? (
          <details>
            <summary>
              {it.say || "…"}
              {it.done ? <span className={styles.done}>done</span> : null}
            </summary>
            <p className={styles.thought}>{it.thought}</p>
          </details>
        ) : (
          <p>
            {it.say}
            {it.done ? <span className={styles.done}>done</span> : null}
          </p>
        )}
      </li>
    );
  if (it.type === "refused")
    return (
      <li className={`${styles.refused} ${fresh ? styles.fresh : ""}`}>
        <p>{it.text}</p>
      </li>
    );
  const status = it.result === undefined ? "running" : it.ok === false ? "rejected" : "ok";
  return (
    <li className={`${styles.tool} ${fresh ? styles.fresh : ""}`}>
      <details>
        <summary>
          <span className={styles.toolName}>{it.tool}</span>
          <span className={status === "rejected" ? styles.stBad : status === "ok" ? styles.stOk : styles.stRun}>
            {status === "running" ? "running" : status === "rejected" ? "sent back" : "accepted"}
          </span>
        </summary>
        <div className={styles.toolBody}>
          {it.problem ? <p className={styles.problem}>{it.problem}</p> : null}
          <pre>{prettyArgs(it.args)}</pre>
          {it.result ? <pre className={styles.result}>{it.result.length > 600 ? `${it.result.slice(0, 600)}…` : it.result}</pre> : null}
        </div>
      </details>
      {it.problem ? <p className={styles.problemShort}>{it.problem}</p> : null}
    </li>
  );
}

/* ---------------------------------------------------------------- money */

export function BudgetPanel({ state }: { state: ReplayState }) {
  const cap = state.cap ?? 0;
  const frac = cap ? Math.min(1, state.spent / cap) : 0;
  const src = Object.entries(state.bySource);
  return (
    <Panel title="Budget" aside={<span className="mono">{state.charges.length} charges</span>}>
      <p className={styles.big}>
        <span className="mono">{usd(state.spent, 4)}</span>
      </p>
      <p className={styles.sub}>{cap ? `spent of the ${usd(cap, 2)} hard cap` : "spent"}</p>
      <div className={styles.meter} role="meter" aria-valuemin={0} aria-valuemax={cap || 1} aria-valuenow={state.spent} aria-label="Spend against the cap">
        <i style={{ width: `${frac * 100}%` }} />
        {state.deanBudget && cap ? <em style={{ left: `${Math.min(1, state.deanBudget / cap) * 100}%` }} title="The Dean's budget" /> : null}
      </div>
      <div className={styles.meterScale} aria-hidden="true">
        <span>$0</span>
        <span>{cap ? usd(cap, 2) : ""}</span>
      </div>
      <ul className={styles.kv}>
        {state.deanBudget ? (
          <li>
            <span>
              <i className={styles.deanKey} aria-hidden="true" />
              The Dean&rsquo;s budget for this skill
            </span>
            <b>{usd(state.deanBudget, 2)}</b>
          </li>
        ) : null}
        {src.length === 0 ? <li><span>Nothing charged yet</span></li> : null}
        {src.map(([k, v]) => (
          <li key={k}>
            <span>{sourceLabel(k)}</span>
            <b>{usd(v, 4)}</b>
          </li>
        ))}
        {!state.bySource.gpu && !state.bySource["vast.gpu"] ? (
          <li>
            <span>GPU time on Vast</span>
            <b>$0.0000</b>
          </li>
        ) : null}
      </ul>
    </Panel>
  );
}

const TOOL_LABEL: Record<string, string> = {
  propose_rent: "Rent a machine",
  raise_budget: "Raise the budget",
  publish: "Publish the graduate",
  on_demand: "Rent on demand",
  high_bid: "Bid above the threshold",
};

function OwnerDecision({ live, approvalId }: { live: { api: string; runId: string }; approvalId: string }) {
  const [token, setToken] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => setToken(window.localStorage.getItem("hs-owner-token")), []);
  async function decide(approved: boolean) {
    if (!token) return;
    setBusy(true);
    try {
      const r = await fetch(`${live.api.replace(/\/$/, "")}/api/runs/${encodeURIComponent(live.runId)}/approvals/${approvalId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Owner-Token": token },
        body: JSON.stringify({ approved }),
      });
      setNote(r.ok ? (approved ? "Approved" : "Denied") : `Refused (${r.status})`);
    } catch {
      setNote("The school did not answer");
    } finally {
      setBusy(false);
    }
  }
  if (!token) {
    return (
      <button type="button" className={styles.ownerLink} onClick={() => {
        const t = window.prompt("Owner token for this school");
        if (t) { window.localStorage.setItem("hs-owner-token", t); setToken(t); }
      }}>I own this school</button>
    );
  }
  return (
    <span className={styles.ownerRow}>
      <button type="button" className={styles.denyBtn} disabled={busy} onClick={() => decide(false)}>Deny</button>
      <button type="button" className={styles.approveBtn} disabled={busy} onClick={() => decide(true)}>Approve</button>
      {note ? <span className="mono muted">{note}</span> : null}
    </span>
  );
}

export function SignoffPanel({ state, now, live }: { state: ReplayState; now: number; live?: { api: string; runId: string } | null }) {
  const list = [...state.approvals].reverse();
  const pending = list.filter((a) => a.status === "pending").length;
  return (
    <Panel title="Sign-offs" aside={pending ? <span className={styles.waiting}>{pending} waiting</span> : <span className="mono">{list.length}</span>}>
      {list.length === 0 ? <Empty>Nothing has needed a signature yet. Rentals, high bids, budget raises and publishing all wait here.</Empty> : null}
      <ul className={styles.cards}>
        {list.map((a) => {
          const args = a.args;
          const left = APPROVAL_WINDOW_S - (now - a.t);
          return (
            <li key={a.id + a.seq} className={`${styles.card} ${styles[`card_${a.status}`]}`}>
              <p className={styles.cardHead}>
                <span>{TOOL_LABEL[a.tool] ?? a.tool}</span>
                <span className="mono muted">{a.id}</span>
              </p>
              <p className={styles.cardReason}>{a.reason}</p>
              <dl className={styles.cardArgs}>
                {typeof args.gpu_name === "string" ? <div><dt>GPU</dt><dd>{args.gpu_name}</dd></div> : null}
                {num(args.bid) !== undefined ? <div><dt>Bid</dt><dd className="mono">{usd(num(args.bid), 4)}/h</dd></div> : null}
                {typeof args.interruptible === "boolean" ? <div><dt>Kind</dt><dd>{args.interruptible ? "Interruptible" : "On demand"}</dd></div> : null}
                {num(args.hours_est) !== undefined ? <div><dt>Hours</dt><dd className="mono">{num(args.hours_est)}</dd></div> : null}
                {a.est !== undefined ? <div><dt>Estimate</dt><dd className="mono">{usd(a.est, 2)}</dd></div> : null}
              </dl>
              {a.status === "pending" && live ? <OwnerDecision live={live} approvalId={a.id} /> : null}
              <p className={styles.cardStatus}>
                {a.status === "pending" ? (
                  <>Waiting for a person · {clock(Math.max(0, left))} left, then it counts as no</>
                ) : a.status === "approved" ? (
                  <>Approved by {a.by ?? "the owner"}{a.tResolved !== undefined ? ` after ${clock(a.tResolved - a.t)}` : ""}</>
                ) : a.status === "denied" ? (
                  <>Denied by {a.by ?? "the owner"}</>
                ) : (
                  <>No answer in 15 minutes, counted as no</>
                )}
              </p>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function DrillButton({ live }: { live: { api: string; runId: string } }) {
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function pull() {
    const token = window.localStorage.getItem("hs-owner-token");
    if (!token) { setNote("Owner token needed (use a sign-off card first)"); return; }
    setBusy(true);
    try {
      const r = await fetch(`${live.api.replace(/\/$/, "")}/api/runs/${encodeURIComponent(live.runId)}/drill/evict`, {
        method: "POST", headers: { "X-Owner-Token": token },
      });
      setNote(r.ok ? "Machine stopped. Watch the school move." : `Refused (${r.status})`);
    } catch {
      setNote("The school did not answer");
    } finally {
      setBusy(false);
    }
  }
  return (
    <span className={styles.ownerRow}>
      <button type="button" className={styles.denyBtn} disabled={busy} onClick={pull}>Eviction drill: pull this machine</button>
      {note ? <span className="mono muted">{note}</span> : null}
    </span>
  );
}

export function MachinesPanel({ state, live }: { state: ReplayState; live?: { api: string; runId: string } | null }) {
  const ms = state.machines;
  return (
    <Panel title="Machines" aside={<span className="mono">{ms.length}</span>}>
      {ms.length === 0 ? <Empty>No machine rented yet. Nothing is rented until a person approves it.</Empty> : null}
      <ol className={styles.machines}>
        {ms.map((m, i) => {
          const isLast = i === ms.length - 1;
          const running = isLast && !m.ended && !state.frozen && !state.finished;
          return (
            <li key={m.seq} className={running ? styles.machineOn : undefined}>
              <p className={styles.machineName}>{m.gpu ?? "GPU"}</p>
              <p className={styles.machineWhere}>{m.where ?? "–"}</p>
              <dl className={styles.cardArgs}>
                <div><dt>Price</dt><dd className="mono">{m.price !== undefined ? `${usd(m.price, 4)}/h` : "–"}</dd></div>
                <div><dt>Kind</dt><dd>{m.interruptible ? "Interruptible bid" : "On demand"}</dd></div>
                <div>
                  <dt>Campus</dt>
                  <dd>{m.backend === "vast" ? `Vast instance ${m.instanceId ?? ""}` : m.backend === "local" ? "School GPU (dev run)" : m.backend ?? "–"}</dd>
                </div>
              </dl>
              {m.resume ? <p className={styles.machineNote}>Continued from the lesson&rsquo;s last checkpoint on the Hugging Face Hub</p> : null}
              {m.ended ? (
                <p className={`${styles.machineNote} ${styles.machineEnd}`}>
                  {m.ended.why === "outbid" ? "Outbid" : m.ended.why === "drill" ? "Eviction drill" : "Stopped"}
                  {m.ended.at ? ` at ${m.ended.at.phase.toUpperCase()} step ${m.ended.at.step}` : ""}
                  {m.ended.why !== "stopped" && ms[i + 1] ? `, moved to ${ms[i + 1].where ?? "another host"}` : ""}
                </p>
              ) : running ? (
                <>
                  <p className={styles.machineNote}>
                    <span className={styles.liveDot} aria-hidden="true" />
                    {state.lastStep && state.lastStepSeq > m.seq
                      ? `Teaching · ${state.lastStep.phase.toUpperCase()} step ${state.lastStep.step}`
                      : m.resume
                        ? "Starting · loading the checkpoint"
                        : "Starting"}
                  </p>
                  {live && m.backend === "vast" ? <DrillButton live={live} /> : null}
                </>
              ) : null}
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}

/* ---------------------------------------------------------------- the exam's integrity */

export function DoubleEntryPanel({ state }: { state: ReplayState }) {
  const rounds = state.doubleEntry;
  const failing = [...rounds].reverse().find((r) => !r.passed && r.mismatches.length);
  return (
    <Panel title="Double entry" aside={state.syllabusRevisions > 1 ? <span>Syllabus revised {state.syllabusRevisions - 1}×</span> : null}>
      {rounds.length === 0 ? <Empty>The Examiner&rsquo;s and the Tutor&rsquo;s graders have not marked the same answers yet. Below 98% agreement the syllabus is rewritten.</Empty> : null}
      <ol className={styles.rounds}>
        {rounds.map((r, i) => (
          <li key={r.seq}>
            <div className={styles.roundTop}>
              <span>Round {i + 1}{r.n_pairs ? <span className="muted">, {r.n_pairs} pairs</span> : null}</span>
              <b className={r.passed ? "acc" : "bad"}>{pctSmart(r.agreement)}</b>
            </div>
            <div className={styles.bar}>
              <i className={r.passed ? styles.barOk : styles.barBad} style={{ width: `${r.agreement * 100}%` }} />
              <em style={{ left: "98%" }} title="98% to pass" />
            </div>
            <p className={styles.roundNote}>{r.passed ? "Both graders agree. The rule is unambiguous." : "Below 98%: the graders read the rule differently, so the Dean rewrites it."}</p>
          </li>
        ))}
      </ol>
      {failing ? (
        <div className={styles.mismatch}>
          <h3>Where they disagreed</h3>
          <ul>
            {failing.mismatches.slice(0, 3).map((m, i) => (
              <li key={i}>
                <pre>{m.prompt}</pre>
                <p>
                  answer <code>{JSON.stringify(m.completion)}</code> · Examiner <b>{m.examiner ?? "–"}</b> · Tutor <b>{m.tutor ?? "–"}</b>
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Panel>
  );
}

export function SealedExamPanel({ state, tl }: { state: ReplayState; tl: Timeline }) {
  const ex = state.examSealed;
  const privateSoFar = tl.events.slice(0, state.upto + 1).filter(isPrivate).length;
  const ctl = ex
    ? [
        { k: "Gold answers", v: num(ex.gold_pass_rate), want: "must pass", ok: (v: number) => v >= 0.999 },
        { k: "Shuffled answers", v: num(ex.shuffled_pass_rate), want: "must fail", ok: (v: number) => v <= 0.1 },
        { k: "Always the most common answer", v: num(ex.always_most_common_rate), want: "must fail", ok: (v: number) => v <= 0.25 },
      ].filter((c) => c.v !== undefined)
    : [];
  return (
    <Panel
      title="Sealed exam"
      aside={
        tl.firstExamSat !== null ? (
          <span className={state.unsealed ? "acc" : undefined}>{state.unsealed ? `Opened at #${tl.firstExamSat}` : `Opens at #${tl.firstExamSat}`}</span>
        ) : null
      }
    >
      {!ex ? (
        <Empty>The Examiner has not drawn the exam yet. When it does, the items are sealed with a seed nobody sees.</Empty>
      ) : (
        <>
          <p className={styles.big}>
            {num(ex.n) ?? "?"} <span className={styles.bigUnit}>items</span>
          </p>
          <p className={styles.sub}>
            sha256 <span className="mono">{short(String(ex.sha256 ?? ""), 8)}</span>
          </p>
          <ul className={styles.kv}>
            {ctl.map((c) => (
              <li key={c.k}>
                <span>
                  {c.k} <span className="muted">{c.want}</span>
                </span>
                <b className={c.ok(c.v!) ? "acc" : "bad"}>{pctSmart(c.v)}</b>
              </li>
            ))}
          </ul>
        </>
      )}
      {privateSoFar ? (
        <p className={styles.note}>
          {privateSoFar} of the Examiner&rsquo;s events so far are private.{" "}
          {state.unsealed ? "The exam has been sat, so they are shown in the lanes and the log." : "They stay sealed in this replay until the exam is sat."}
        </p>
      ) : null}
    </Panel>
  );
}

/* ---------------------------------------------------------------- the market */

export function MarketPanel({ state }: { state: ReplayState }) {
  const m = state.market;
  return (
    <Panel
      title="Market the Bursar saw"
      aside={m ? <span>{m.offers.length} offers{m.interruptible ? ", interruptible" : ""} · event #{m.seq}</span> : null}
      className={styles.wide}
    >
      {!m ? (
        <Empty>The Bursar has not searched the Vast market yet.</Empty>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>GPU</th>
                <th>Where</th>
                <th className={styles.r}>Bid $/h</th>
                <th className={styles.r}>On demand $/h</th>
                <th className={styles.r}>VRAM</th>
                <th className={styles.r}>Reliability</th>
                <th className={styles.r}>Perf per $</th>
                <th className={styles.r}>CUDA</th>
              </tr>
            </thead>
            <tbody>
              {m.offers.map((o) => {
                const picked = o.offer_id === state.pickedOffer;
                return (
                  <tr key={o.offer_id} className={picked ? styles.picked : undefined}>
                    <td>
                      {o.gpu_name}
                      {picked ? <span className={styles.pickTag}>proposed</span> : null}
                      <span className={styles.offerId}>#{o.offer_id}</span>
                    </td>
                    <td>{o.where ?? "–"}</td>
                    <td className={styles.r}>{o.price_per_hour?.toFixed(4) ?? "–"}</td>
                    <td className={styles.r}>{o.on_demand_per_hour?.toFixed(4) ?? "–"}</td>
                    <td className={styles.r}>{o.vram_gb !== undefined ? `${o.vram_gb} GB` : "–"}</td>
                    <td className={styles.r}>{o.reliability?.toFixed(3) ?? "–"}</td>
                    <td className={styles.r}>{o.perf_per_dollar?.toFixed(0) ?? "–"}</td>
                    <td className={styles.r}>{o.cuda ?? "–"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {state.bench && state.bench.length ? (
        <div className={styles.tableWrap}>
          <h3 className={styles.subhead}>Timed on a real training step</h3>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>GPU</th>
                <th>Where</th>
                <th className={styles.r}>Step</th>
                <th className={styles.r}>$ per 1,000 steps</th>
              </tr>
            </thead>
            <tbody>
              {state.bench.map((r, i) => (
                <tr key={i}>
                  <td>{String(r.gpu_name ?? "–")}</td>
                  <td>{String(r.where ?? "–")}</td>
                  <td className={styles.r}>{num(r.step_s) !== undefined ? `${num(r.step_s)!.toFixed(2)} s` : String(r.error ?? "–")}</td>
                  <td className={styles.r}>{num(r.usd_per_1k_steps) !== undefined ? usd(num(r.usd_per_1k_steps), 4) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Panel>
  );
}

/* ---------------------------------------------------------------- training */

export function CurvesPanel({ state }: { state: ReplayState }) {
  const sftMax = Math.max(state.plan?.sft ?? 0, state.sft[state.sft.length - 1]?.step ?? 0, 1);
  const grpoMax = Math.max(state.plan?.grpo ?? 0, state.grpo[state.grpo.length - 1]?.step ?? 0, 1);
  const losses = state.sft.map((p) => p.v).filter((v) => v > 0);
  const lossTop = Math.max(0.01, ...losses) * 1.15;
  const lossMin = Math.pow(10, Math.floor(Math.log10(Math.max(1e-4, Math.min(lossTop / 10, ...losses)))));
  const decades: number[] = [];
  for (let v = lossMin; v <= lossTop * 1.0001; v *= 10) decades.push(Number(v.toPrecision(1)));
  const lastLoss = state.sft[state.sft.length - 1];
  const lastRw = state.grpo[state.grpo.length - 1];
  const evictMarks = (phase: string) =>
    state.machines
      .filter((m) => m.ended?.at?.phase === phase)
      .map((m) => ({ x: m.ended!.at!.step, label: m.ended!.why === "drill" ? "drill" : "outbid" }));
  return (
    <div className={styles.grid2}>
      <Panel title="SFT loss" aside={lastLoss ? <span className="mono">step {lastLoss.step} · {lastLoss.v.toFixed(4)}</span> : null}>
        {state.sft.length === 0 ? (
          <Empty>Supervised fine-tuning has not started. The curve draws here step by step.</Empty>
        ) : (
          <LineChart
            points={state.sft.map((p) => ({ x: p.step, y: p.v }))}
            xMax={sftMax}
            yMin={lossMin}
            yMax={lossTop}
            log
            yTicks={decades}
            yFmt={(v) => (v >= 1 ? v.toFixed(0) : String(v))}
            label="SFT loss by step, log scale"
            marks={evictMarks("sft")}
          />
        )}
      </Panel>
      <Panel title="GRPO reward" aside={lastRw ? <span className="mono">step {lastRw.step} · {lastRw.v.toFixed(3)}</span> : null}>
        {state.grpo.length === 0 ? (
          <Empty>
            {state.frozen || state.grpoSeen
              ? "GRPO checkpoints from the rented machine reached this log, but its per-step rewards did not."
              : "Reinforcement with the Tutor’s reward starts after SFT. Dots are single steps, the line a moving average."}
          </Empty>
        ) : (
          <LineChart
            points={state.grpo.map((p) => ({ x: p.step, y: p.v }))}
            xMax={grpoMax}
            yMin={0}
            yMax={1}
            yTicks={[0, 0.25, 0.5, 0.75, 1]}
            yFmt={(v) => v.toFixed(2)}
            smooth={8}
            label="GRPO mean reward by step, with an 8-step moving average"
            marks={evictMarks("grpo")}
          />
        )}
      </Panel>
    </div>
  );
}

/* ---------------------------------------------------------------- results */

export function ExamBoardPanel({ state }: { state: ReplayState }) {
  const order = (w: string) => {
    const i = SITTERS.findIndex((s) => s.key === w);
    return i < 0 ? 99 : i;
  };
  const rows = [...state.examSat].sort((a, b) => order(a.who) - order(b.who));
  const gradSat = state.examSat.find((x) => x.who === "graduate");
  return (
    <Panel title="Exam board" aside={rows[0]?.n ? <span>{rows[0].n} sealed items each</span> : null}>
      {rows.length === 0 ? <Empty>Nobody has sat the exam yet. The bar is set before any training: the untaught student, then the reference.</Empty> : null}
      <ul className={styles.board}>
        {rows.map((r) => (
          <li key={r.seq} className={r.who === "graduate" ? styles.boardGrad : undefined}>
            <span className={styles.boardWho}>{sitterLabel(r.who)}</span>
            <span className={styles.boardVal}>{pctSmart(r.accuracy)}</span>
            <span className={styles.boardBar} aria-hidden="true">
              <i style={{ width: `${Math.max(0, Math.min(1, r.accuracy)) * 100}%` }} />
            </span>
            <span className={styles.boardMeta}>
              event #{r.seq}
              {r.seconds !== undefined ? ` · ${Math.round(r.seconds)} s` : ""}
            </span>
          </li>
        ))}
      </ul>
      {state.frozen ? (
        <p className={styles.note}>
          Graduate frozen at #{state.frozen.seq}, sha256 <span className="mono">{short(state.frozen.sha256, 6)}</span>
          {gradSat ? `, before it sat the exam at #${gradSat.seq}.` : ". Its exam comes next."}
        </p>
      ) : null}
    </Panel>
  );
}

type Check = { label: string; state: "ok" | "bad" | "wait"; detail: string };

export function ChecksPanel({ state, chain }: { state: ReplayState; chain: { state: string; count?: number; at?: number; brokenAt?: number | null } }) {
  const de = state.doubleEntry[state.doubleEntry.length - 1];
  const ex = state.examSealed;
  const gradSat = state.examSat.find((x) => x.who === "graduate");
  const launches = state.machines.length;
  const approvedRent = state.approvals.filter((a) => a.tool === "propose_rent" && a.status === "approved").length;
  const checks: Check[] = [
    chain.state === "ok"
      ? { label: "Log recomputed byte for byte", state: "ok", detail: `${chain.count} events, each naming the hash of the one before` }
      : chain.state === "broken"
        ? { label: "Log recomputed byte for byte", state: "bad", detail: `broken at event #${chain.at}` }
        : chain.state === "live"
          ? { label: "Log links continuous", state: chain.brokenAt == null ? "ok" : "bad", detail: "full byte check once the run is exported" }
          : { label: "Log recomputed byte for byte", state: "wait", detail: "checking" },
    de
      ? { label: "Graders agree on the rule", state: de.passed ? "ok" : "wait", detail: `${pctSmart(de.agreement)} in round ${state.doubleEntry.length}, 98% needed` }
      : { label: "Graders agree on the rule", state: "wait", detail: "no double entry yet" },
    ex
      ? {
          label: "Exam controls behave",
          state: (num(ex.gold_pass_rate) ?? 0) >= 0.999 && (num(ex.shuffled_pass_rate) ?? 1) <= 0.1 ? "ok" : "bad",
          detail: `gold ${pctSmart(num(ex.gold_pass_rate))}, shuffled ${pctSmart(num(ex.shuffled_pass_rate))}`,
        }
      : { label: "Exam controls behave", state: "wait", detail: "exam not sealed yet" },
    launches
      ? { label: "Every rental was signed off", state: approvedRent >= launches ? "ok" : "bad", detail: `${approvedRent} approved for ${launches} ${launches === 1 ? "launch" : "launches"}` }
      : { label: "Every rental was signed off", state: "wait", detail: "nothing rented yet" },
    state.frozen && gradSat
      ? { label: "Graduate frozen before its exam", state: state.frozen.seq < gradSat.seq ? "ok" : "bad", detail: `#${state.frozen.seq} before #${gradSat.seq}` }
      : { label: "Graduate frozen before its exam", state: "wait", detail: state.frozen ? `frozen at #${state.frozen.seq}` : "not frozen yet" },
    {
      label: "Spend under the cap",
      state: state.cap == null ? "wait" : state.spent <= state.cap ? "ok" : "bad",
      detail: state.cap == null ? "no cap recorded yet" : `${usd(state.spent, 4)} of ${usd(state.cap, 2)}`,
    },
    { label: "Tutor kept away from the exam", state: "ok", detail: state.denied ? `${state.denied} read${state.denied === 1 ? "" : "s"} refused by the sandbox` : "no read of the exam attempted so far" },
  ];
  return (
    <Panel title="Checks">
      <ul className={styles.checks}>
        {checks.map((c) => (
          <li key={c.label} className={styles[`ck_${c.state}`]}>
            <span className={styles.ckMark} aria-hidden="true">
              {c.state === "ok" ? (
                <svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 6.4 4.8 9 10 3.4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
              ) : c.state === "bad" ? (
                <svg width="12" height="12" viewBox="0 0 12 12"><path d="M3 3l6 6M9 3 3 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>
              ) : (
                <svg width="12" height="12" viewBox="0 0 12 12"><circle cx="6" cy="6" r="3.5" fill="none" stroke="currentColor" /></svg>
              )}
            </span>
            <span className={styles.ckLabel}>{c.label}</span>
            <span className={styles.ckDetail}>{c.detail}</span>
            <span className="sr-only">{c.state === "ok" ? "passed" : c.state === "bad" ? "failed" : "pending"}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function ReceiptPanel({ state, runId }: { state: ReplayState; runId: string }) {
  const r = state.receipt;
  const bySource = (r?.by_source ?? {}) as Record<string, number>;
  const machines = (Array.isArray(r?.machines) ? r!.machines : []) as Record<string, unknown>[];
  const exam = (r?.exam ?? {}) as Record<string, unknown>;
  return (
    <Panel title="Tuition receipt" aside={r ? <span className="mono">{runId}</span> : null} className={styles.wide}>
      {!r ? (
        <Empty>The receipt is written when the run ends: every GPU second and every token, against the cap.</Empty>
      ) : (
        <div className={styles.receipt}>
          <div>
            <p className={styles.big}>
              <span className="mono">{usd(num(r.spent_usd), 4)}</span>
            </p>
            <p className={styles.sub}>total tuition</p>
            <ul className={styles.kv}>
              {Object.entries(bySource).map(([k, v]) => (
                <li key={k}>
                  <span>{sourceLabel(k)}</span>
                  <b>{usd(v, 4)}</b>
                </li>
              ))}
              <li>
                <span>Relocations</span>
                <b>{num(r.relocations) ?? 0}</b>
              </li>
            </ul>
          </div>
          <div>
            <ul className={styles.kv}>
              {machines.map((m, i) => (
                <li key={i}>
                  <span>
                    {String(m.gpu_name ?? "GPU")} · {String(m.where ?? "")}
                  </span>
                  <b>{num(m.price_per_hour) !== undefined ? `${usd(num(m.price_per_hour), 4)}/h` : "–"}</b>
                </li>
              ))}
              <li>
                <span>Graduate sha256</span>
                <b>{short(String(r.graduate_sha256 ?? ""), 8)}</b>
              </li>
              <li>
                <span>Exam sha256</span>
                <b>{short(String(exam.sha256 ?? ""), 8)}</b>
              </li>
              <li>
                <span>Log head when written</span>
                <b>{short(String(r.log_head ?? ""), 8)}</b>
              </li>
            </ul>
          </div>
        </div>
      )}
    </Panel>
  );
}

/* ---------------------------------------------------------------- raw log */

export function FeedPanel({ state, tl, onSeek, runId, staticLog }: { state: ReplayState; tl: Timeline; onSeek: (t: number) => void; runId: string; staticLog: boolean }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <Panel
      title="Log"
      aside={
        staticLog ? (
          <a className={styles.linkish} href={`/runs/${encodeURIComponent(runId)}/log.jsonl`} download>
            Download log.jsonl
          </a>
        ) : null
      }
      className={styles.wide}
    >
      {state.recent.length === 0 ? <Empty>The log starts when the skill is enrolled.</Empty> : null}
      <ol className={styles.feed}>
        {state.recent.map((i) => {
          const e = tl.events[i];
          const sealed = isPrivate(e) && !state.unsealed;
          const isOpen = open === e.seq;
          return (
            <li key={e.seq} className={sealed ? styles.feedSealed : undefined}>
              <button
                className={styles.feedRow}
                aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? null : e.seq)}
              >
                <span className={styles.feedSeq}>#{e.seq}</span>
                <span className={styles.feedT}>{clock(tl.t[i])}</span>
                <span className={styles.feedActor}>{e.actor}</span>
                <span className={styles.feedKind}>{e.kind}</span>
                <span className={styles.feedText}>{sealed ? "Sealed until the exam is sat" : describe(e)}</span>
              </button>
              {isOpen ? (
                <div className={styles.feedBody}>
                  <pre>{sealed ? `{"private": "examiner"}  contents sealed until #${tl.firstExamSat ?? "?"}` : JSON.stringify(e.payload, null, 1).slice(0, 4000)}</pre>
                  <p className="mono muted">
                    prev {short(e.prev, 8)} · hash {short(e.hash, 8)}{" "}
                    <button className={styles.linkish} onClick={() => onSeek(tl.t[i])}>
                      Jump here
                    </button>
                  </p>
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
