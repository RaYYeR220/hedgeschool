// Turns a run log into a playable timeline and folds the events up to a playhead into the state the
// lesson page draws. Pure functions: the same log and playhead always give the same picture.
import type { Payload, RunEvent } from "./types";

export const FACULTY = ["dean", "examiner", "tutor", "bursar"] as const;
export type Faculty = (typeof FACULTY)[number];

export const FACULTY_ROLE: Record<Faculty, string> = {
  dean: "Writes the syllabus and holds the budget",
  examiner: "Writes the hidden exam and its grader",
  tutor: "Writes the lessons and the reward, never sees the exam",
  bursar: "Shops the Vast market and proposes machines",
};

export function parseLines(text: string): { lines: string[]; events: RunEvent[]; badLine: number | null } {
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  const events: RunEvent[] = [];
  for (let i = 0; i < lines.length; i++) {
    try {
      events.push(JSON.parse(lines[i]) as RunEvent);
    } catch {
      return { lines, events, badLine: i };
    }
  }
  return { lines, events, badLine: null };
}

const num = (x: unknown): number | undefined => (typeof x === "number" && Number.isFinite(x) ? x : undefined);
const str = (x: unknown): string | undefined => (typeof x === "string" ? x : undefined);

/** Seconds of work that most plausibly happened just before an event was written. */
function workBefore(e: RunEvent): number {
  const p = e.payload ?? {};
  switch (e.kind) {
    case "ledger.charge":
      return p.source === "llm" ? 9 : 0.4; // an LLM charge is written when the model call returns
    case "agent.turn":
      return 0.3;
    case "tool.call":
      return 0.3;
    case "tool.result": {
      const t = str(p.tool) ?? "";
      return t.startsWith("write_") ? 3 : t === "market_search" ? 2 : 0.6;
    }
    case "double_entry":
      return 18;
    case "exam.sealed":
      return 6;
    case "exam.sat":
      return num(p.seconds) ?? 60;
    case "train.metric": {
      const s = num(p.step_s);
      if (s !== undefined) return s;
      if (p.phase === "init") return 25;
      if (p.event === "start") return 20;
      if (p.event === "checkpoint") return 2;
      return 3;
    }
    case "campus.launch":
      return 4;
    case "graduate.frozen":
      return 8;
    case "approval.resolved":
      return 2;
    case "receipt":
      return 1;
    default:
      return 0.5;
  }
}

export type Timeline = {
  events: RunEvent[];
  /** seconds from the start of the run, one per event */
  t: number[];
  total: number;
  /** true when the log's own clock was too compressed to replay and times were rebuilt from durations */
  rebuilt: boolean;
  phases: { name: string; seq: number; t: number }[];
  firstExamSat: number | null;
};

export function buildTimeline(events: RunEvent[]): Timeline {
  const n = events.length;
  const t = new Array<number>(n).fill(0);
  const span = n > 1 ? events[n - 1].ts - events[0].ts : 0;
  const rebuilt = !(span >= 60);
  if (!rebuilt) {
    for (let i = 0; i < n; i++) t[i] = Math.max(i ? t[i - 1] : 0, events[i].ts - events[0].ts);
  } else {
    let acc = 0;
    for (let i = 0; i < n; i++) {
      if (i > 0) acc += workBefore(events[i]);
      t[i] = acc;
    }
  }
  const phases = events
    .map((e, i) => ({ e, i }))
    .filter(({ e }) => e.kind === "phase")
    .map(({ e, i }) => ({ name: str(e.payload?.name) ?? "phase", seq: e.seq, t: t[i] }));
  const fe = events.findIndex((e) => e.kind === "exam.sat");
  return { events, t, total: n ? t[n - 1] : 0, rebuilt, phases, firstExamSat: fe >= 0 ? events[fe].seq : null };
}

/** Index of the last event at or before time `time` (-1 before the first). */
export function indexAt(tl: Timeline, time: number): number {
  let lo = 0, hi = tl.t.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (tl.t[mid] <= time) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

export const isPrivate = (e: RunEvent): boolean => typeof e.payload?.private === "string" || e.payload?.sealed === true;

export type LaneItem =
  | { type: "say"; seq: number; t: number; say: string; thought?: string; done?: boolean; sealed: boolean }
  | {
      type: "tool";
      seq: number;
      t: number;
      tool: string;
      args: string;
      result?: string;
      ok?: boolean;
      problem?: string;
      sealed: boolean;
    }
  | { type: "refused"; seq: number; t: number; text: string; sealed: boolean };

export type Approval = {
  id: string;
  seq: number;
  t: number;
  tool: string;
  actor: string;
  reason: string;
  est?: number;
  args: Payload;
  status: "pending" | "approved" | "denied" | "timeout";
  by?: string;
  tResolved?: number;
  seqResolved?: number;
};

export type MachineRow = {
  seq: number;
  t: number;
  backend?: string;
  instanceId?: unknown;
  gpu?: string;
  where?: string;
  price?: number;
  interruptible?: boolean;
  resume?: boolean;
  fromStep?: { phase: string; step: number } | null;
  ended?: { seq: number; why: "outbid" | "drill" | "stopped"; at?: { phase: string; step: number } | null };
};

export type Offer = {
  offer_id: number;
  gpu_name: string;
  vram_gb?: number;
  price_per_hour?: number;
  on_demand_per_hour?: number;
  reliability?: number;
  perf_per_dollar?: number;
  inet_down_mbps?: number;
  where?: string;
  cuda?: number;
};

export type DoubleEntryRound = {
  seq: number;
  agreement: number;
  n_pairs?: number;
  passed?: boolean;
  mismatches: { prompt: string; completion: string; examiner?: number; tutor?: number }[];
};

export type ReplayState = {
  upto: number;
  now: number;
  phase: string | null;
  unsealed: boolean;
  lanes: Record<Faculty, LaneItem[]>;
  laneMarks: Record<Faculty, { t: number; kind: "say" | "tool" | "bad" }[]>;
  spent: number;
  cap: number | null;
  deanBudget: number | null;
  bySource: Record<string, number>;
  charges: { t: number; total: number; source: string }[];
  approvals: Approval[];
  market: { seq: number; offers: Offer[]; interruptible?: boolean } | null;
  pickedOffer: number | null;
  bench: Payload[] | null;
  machines: MachineRow[];
  doubleEntry: DoubleEntryRound[];
  syllabusRevisions: number;
  examSealed: Payload | null;
  examSat: { seq: number; who: string; accuracy: number; n?: number; seconds?: number }[];
  sft: { step: number; v: number }[];
  grpo: { step: number; v: number }[];
  plan: { sft: number; grpo: number } | null;
  lastStep: { phase: string; step: number } | null;
  /** seq of the event that set lastStep, so a machine shows only steps logged after its launch */
  lastStepSeq: number;
  /** any GRPO event (metric or checkpoint) has been logged */
  grpoSeen: boolean;
  frozen: { seq: number; sha256: string } | null;
  receipt: Payload | null;
  denied: number;
  rejected: number;
  recent: number[];
  finished: boolean;
};

const MAX_LANE = 60;

export function deriveState(tl: Timeline, upto: number, now: number): ReplayState {
  const lanes: Record<Faculty, LaneItem[]> = { dean: [], examiner: [], tutor: [], bursar: [] };
  const laneMarks: ReplayState["laneMarks"] = { dean: [], examiner: [], tutor: [], bursar: [] };
  const s: ReplayState = {
    upto, now, phase: null, unsealed: tl.firstExamSat !== null && upto >= 0 && tl.events[upto]?.seq >= tl.firstExamSat,
    lanes, laneMarks, spent: 0, cap: null, deanBudget: null, bySource: {}, charges: [], approvals: [], market: null,
    pickedOffer: null, bench: null, machines: [], doubleEntry: [], syllabusRevisions: 0, examSealed: null, examSat: [],
    sft: [], grpo: [], plan: null, lastStep: null, lastStepSeq: -1, grpoSeen: false, frozen: null, receipt: null, denied: 0, rejected: 0, recent: [],
    finished: false,
  };
  const isFac = (a: string): a is Faculty => (FACULTY as readonly string[]).includes(a);
  for (let i = 0; i <= upto && i < tl.events.length; i++) {
    const e = tl.events[i], p = e.payload ?? {}, t = tl.t[i];
    const sealed = isPrivate(e) && !s.unsealed;
    switch (e.kind) {
      case "run.start":
        s.cap = num(p.cap_usd) ?? s.cap;
        break;
      case "phase":
        s.phase = str(p.name) ?? s.phase;
        break;
      case "ledger.charge": {
        const usd = num(p.usd) ?? 0, src = str(p.source) ?? "other";
        s.spent = num(p.total) ?? s.spent + usd;
        s.cap = num(p.cap) ?? s.cap;
        s.bySource[src] = (s.bySource[src] ?? 0) + usd;
        s.charges.push({ t, total: s.spent, source: src });
        break;
      }
      case "syllabus":
        s.syllabusRevisions++;
        s.deanBudget = num(p.budget_usd) ?? s.deanBudget;
        break;
      case "agent.turn":
        if (isFac(e.actor)) {
          lanes[e.actor].push({ type: "say", seq: e.seq, t, say: str(p.say) ?? "", thought: str(p.thought), done: p.done === true, sealed });
          laneMarks[e.actor].push({ t, kind: "say" });
        }
        break;
      case "tool.call":
        if (isFac(e.actor)) {
          lanes[e.actor].push({ type: "tool", seq: e.seq, t, tool: str(p.tool) ?? "tool", args: typeof p.args === "string" ? p.args : JSON.stringify(p.args ?? {}), sealed });
          laneMarks[e.actor].push({ t, kind: "tool" });
        }
        break;
      case "tool.result":
        if (isFac(e.actor)) {
          const items = lanes[e.actor];
          for (let k = items.length - 1; k >= 0; k--) {
            const it = items[k];
            if (it.type === "tool" && it.result === undefined && it.tool === str(p.tool)) {
              const raw = typeof p.result === "string" ? p.result : JSON.stringify(p.result ?? "");
              it.result = raw;
              try {
                const r = JSON.parse(raw);
                if (r && typeof r === "object") {
                  if (r.accepted === false || typeof r.error === "string") {
                    it.ok = false;
                    it.problem = str(r.problem) ?? str(r.error);
                    laneMarks[e.actor].push({ t, kind: "bad" });
                  } else it.ok = true;
                }
              } catch {
                it.ok = true;
              }
              break;
            }
          }
        }
        break;
      case "tool.denied":
        s.denied++;
        if (isFac(e.actor)) {
          lanes[e.actor].push({ type: "refused", seq: e.seq, t, text: `Refused: ${str(p.reason) ?? str(p.path) ?? "read outside the sandbox"}`, sealed: false });
          laneMarks[e.actor].push({ t, kind: "bad" });
        }
        break;
      case "action.rejected":
        s.rejected++;
        if (isFac(e.actor)) {
          lanes[e.actor].push({ type: "refused", seq: e.seq, t, text: `Rejected: ${str(p.reason) ?? "bad action"}`, sealed });
          laneMarks[e.actor].push({ t, kind: "bad" });
        }
        break;
      case "double_entry": {
        const mm = Array.isArray(p.mismatches_tutor_side) ? (p.mismatches_tutor_side as DoubleEntryRound["mismatches"]) : [];
        s.doubleEntry.push({ seq: e.seq, agreement: num(p.agreement) ?? 0, n_pairs: num(p.n_pairs), passed: p.passed === true, mismatches: mm });
        break;
      }
      case "exam.sealed":
        s.examSealed = p;
        break;
      case "exam.sat":
        s.examSat.push({ seq: e.seq, who: str(p.who) ?? "?", accuracy: num(p.accuracy) ?? 0, n: num(p.n), seconds: num(p.seconds) });
        break;
      case "market.snapshot":
        s.market = { seq: e.seq, offers: Array.isArray(p.offers) ? (p.offers as Offer[]) : [], interruptible: p.interruptible === true };
        break;
      case "bench.result":
        s.bench = Array.isArray(p.rows) ? (p.rows as Payload[]) : null;
        break;
      case "approval.request": {
        const args = (p.args && typeof p.args === "object" ? p.args : {}) as Payload;
        s.approvals.push({
          id: str(p.id) ?? `#${e.seq}`, seq: e.seq, t, tool: str(p.tool) ?? "action", actor: str(p.actor) ?? e.actor,
          reason: str(p.reason) ?? "", est: num(p.est_usd), args, status: "pending",
        });
        if (str(p.tool) === "propose_rent" && num(args.offer_id) !== undefined) s.pickedOffer = num(args.offer_id)!;
        break;
      }
      case "approval.resolved":
      case "approval.timeout": {
        const a = [...s.approvals].reverse().find((x) => x.id === str(p.id));
        if (a) {
          a.status = e.kind === "approval.timeout" ? "timeout" : p.approved === true ? "approved" : "denied";
          a.by = str(p.by);
          a.tResolved = t;
          a.seqResolved = e.seq;
        }
        break;
      }
      case "campus.launch":
        s.machines.push({
          seq: e.seq, t, backend: str(p.backend), instanceId: p.instance_id, gpu: str(p.gpu_name), where: str(p.where),
          price: num(p.price_per_hour), interruptible: p.interruptible === true, resume: p.resume === true, fromStep: s.lastStep,
        });
        break;
      case "lesson.evicted":
      case "drill.evict":
      case "lesson.stopped": {
        const m = s.machines[s.machines.length - 1];
        if (m && !m.ended) m.ended = { seq: e.seq, why: e.kind === "drill.evict" ? "drill" : e.kind === "lesson.evicted" ? "outbid" : "stopped", at: s.lastStep };
        else if (m && m.ended && e.kind === "lesson.evicted") m.ended.at = s.lastStep;
        break;
      }
      case "train.metric": {
        const ph = str(p.phase), step = num(p.step);
        if (ph === "init") s.plan = { sft: num(p.sft_steps) ?? 0, grpo: num(p.grpo_steps) ?? 0 };
        if ((ph === "sft" || ph === "grpo") && step !== undefined) {
          s.lastStep = { phase: ph, step };
          s.lastStepSeq = e.seq;
          if (ph === "grpo") s.grpoSeen = true;
          if (ph === "sft" && num(p.loss) !== undefined) s.sft.push({ step, v: num(p.loss)! });
          const rw = num(p.reward_mean) ?? num(p.reward);
          if (ph === "grpo" && rw !== undefined && p.event === undefined) s.grpo.push({ step, v: rw });
        }
        break;
      }
      case "graduate.frozen":
        s.frozen = { seq: e.seq, sha256: str(p.sha256) ?? "" };
        break;
      case "receipt":
        s.receipt = p;
        s.finished = true;
        break;
      case "run.failed":
        s.finished = true;
        break;
    }
  }
  for (const f of FACULTY) if (lanes[f].length > MAX_LANE) lanes[f] = lanes[f].slice(-MAX_LANE);
  const from = Math.max(0, upto - 13);
  for (let i = upto; i >= from; i--) s.recent.push(i);
  return s;
}

/** One plain line describing an event, for the event feed. */
export function describe(e: RunEvent): string {
  const p = e.payload ?? {};
  switch (e.kind) {
    case "run.start":
      return `Enrolled: ${str(p.request) ?? ""}`;
    case "phase":
      return `Phase: ${str(p.name)}`;
    case "ledger.charge":
      return `Charged ${fmtUsd(num(p.usd))} for ${str(p.source) === "llm" ? `${str(p.role) ?? "an"} LLM call` : str(p.source)} · total ${fmtUsd(num(p.total))}`;
    case "agent.turn":
      return str(p.say) ?? "";
    case "tool.call":
      return `Calls ${str(p.tool)}`;
    case "tool.result":
      return `${str(p.tool)} returned`;
    case "syllabus":
      return `Syllabus saved: ${str(p.skill_name) ?? ""}`;
    case "double_entry":
      return `Double entry: ${fmtPct(num(p.agreement))} agreement on ${num(p.n_pairs) ?? "?"} pairs`;
    case "exam.sealed":
      return `Exam sealed: ${num(p.n) ?? "?"} items`;
    case "exam.sat":
      return `${str(p.who)} sat the exam: ${fmtPct(num(p.accuracy))}`;
    case "market.snapshot":
      return `Market searched: ${num(p.n) ?? "?"} offers`;
    case "approval.request":
      return `Sign-off requested: ${str(p.reason)}`;
    case "approval.resolved":
      return `Sign-off ${str(p.id)} ${p.approved === true ? "approved" : "denied"} by ${str(p.by) ?? "?"}`;
    case "approval.timeout":
      return `Sign-off ${str(p.id)} timed out, counted as no`;
    case "campus.launch":
      return `Lesson ${p.resume === true ? "resumed" : "started"} on ${str(p.gpu_name)} in ${str(p.where)}`;
    case "train.metric":
      if (p.phase === "done" && p.event === undefined) return `Training finished${num(p.wall_s) !== undefined ? ` in ${Math.round(num(p.wall_s)!)} s` : ""}`;
      if (p.phase === "done") return `Final checkpoint after step ${num(p.step) ?? "?"}`;
      if (p.phase === "failed" || p.phase === "exit") return `Training ${String(p.phase)}${p.rc !== undefined ? ` (exit ${String(p.rc)})` : ""}`;
      return p.phase === "init"
        ? `Plan: ${num(p.sft_steps)} SFT + ${num(p.grpo_steps)} GRPO steps`
        : `${String(p.phase).toUpperCase()} step ${num(p.step) ?? "?"}${num(p.loss) !== undefined && p.phase === "sft" ? ` · loss ${num(p.loss)!.toFixed(3)}` : ""}${num(p.reward_mean) !== undefined ? ` · reward ${num(p.reward_mean)!.toFixed(2)}` : ""}${p.event ? ` · ${p.event}` : ""}`;
    case "graduate.frozen":
      return `Graduate frozen: sha256 ${String(p.sha256 ?? "").slice(0, 12)}…`;
    case "receipt":
      return `Receipt: ${fmtUsd(num(p.spent_usd))} spent`;
    case "lesson.evicted":
      return "Outbid: the machine was taken back";
    case "drill.evict":
      return "Eviction drill: the machine is stopped as if outbid";
    case "tool.denied":
      return `Refused: ${str(p.reason) ?? str(p.path) ?? "read outside the sandbox"}`;
    case "action.rejected":
      return `Rejected: ${(str(p.reason) ?? "").slice(0, 120)}`;
    case "train.data":
      return `Training data: ${num(p.sft_rows) ?? "?"} rows, ${num(p.duplicates_with_exam) ?? 0} overlap with the exam`;
    case "recipe":
      return `Recipe: ${num(p.sft_steps)} SFT + ${num(p.grpo_steps)} GRPO steps`;
    case "bench.result":
      return "Benchmark timed on real machines";
    default:
      return e.kind;
  }
}

const fmtUsd = (x?: number) => (x === undefined ? "–" : `$${x.toFixed(x < 0.1 ? 4 : 2)}`);
const fmtPct = (x?: number) => (x === undefined ? "–" : `${(x * 100).toFixed(1).replace(/\.0$/, "")}%`);
