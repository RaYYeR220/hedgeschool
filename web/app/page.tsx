import Link from "next/link";
import type { ReactNode } from "react";
import { Globe } from "@/components/hero/Globe";
import heroStyles from "@/components/hero/Hero.module.css";
import { Reveal } from "@/components/Reveal";
import { REPO } from "@/components/Nav";
import { marketView } from "@/lib/market";
import { cardOf, latestRunId, readSummary } from "@/lib/runs";
import { modelName, orderedScores, pctSmart, short, skillTitle, stampOf, usd } from "@/lib/format";
import type { Summary } from "@/lib/types";
import styles from "./landing.module.css";

const STEPS: { verb: string; text: string }[] = [
  { verb: "Specify", text: "The Dean turns your one line into a precise spec: input format, output format, and a decision rule with its tie-breaks." },
  { verb: "Write apart", text: "The Examiner writes the exam generator and grader. The Tutor, who never sees the exam, writes the training data and the reward. A sandbox checks both: deterministic, varied, and every grader passes its own answers." },
  { verb: "Reconcile", text: "Both graders mark the same few hundred answers, wrong ones included. Below 98% agreement the syllabus is ambiguous, so the Dean rewrites the rule and both sides resubmit." },
  { verb: "Seal", text: "The Examiner draws 200 items with a seed nobody sees. Gold answers must pass the grader; shuffled answers and the most common answer must not." },
  { verb: "Set the bar", text: "Before any training, the untaught student, the student with three solved examples, a 27B model and the 27B with examples all sit the exam." },
  { verb: "Procure", text: "The Bursar searches the live Vast market, can time a real training step on two candidates, and proposes one interruptible machine with a bid. Nothing is rented until you approve it." },
  { verb: "Teach", text: "LoRA SFT, then GRPO with the Tutor's reward. Checkpoints go to the run's Hugging Face repo, and if the machine is outbid the lesson resumes elsewhere from the same step." },
  { verb: "Freeze", text: "The graduate's weights are hashed into the log before the exam is revealed to it. The exam is sat on the school's own machine, so hidden items never touch a rented host." },
  { verb: "Settle", text: "Every GPU second and every LLM token is charged to a ledger against a hard cap, and the run ends with a tuition receipt." },
];

const TRUST: { claim: string; how: ReactNode }[] = [
  { claim: "The Tutor never saw the exam", how: <>Tutor code runs in a sandbox whose audit hook refuses reads of the exam directory. Attempts are logged as <code>tool.denied</code>.</> },
  { claim: "The grader measures the rule, not one reading of it", how: <>Double entry between two independently written graders, with at least 98% agreement.</> },
  { claim: "The exam is not trivially passable", how: <>Controls: gold answers pass 100%, shuffled answers and the most common answer score near zero.</> },
  { claim: "The graduate was frozen before the exam", how: <><code>graduate.frozen</code>, the sha256 of the adapter, precedes <code>exam.sat</code> in the log.</> },
  { claim: "The log was not edited afterwards", how: <>Every event carries the sha256 of the previous one. The CLI and this site recompute the chain byte for byte.</> },
  { claim: "Money was spent only with consent", how: <>Rentals, high bids, on-demand machines, budget raises and publishing wait in a sign-off queue enforced in code. No answer within 15 minutes is a no.</> },
  { claim: "Spend never exceeds the cap", how: <>A watchdog charges GPU time at Vast&rsquo;s own hourly price and destroys every instance of the run at the cap, when idle, or when stuck.</> },
];

function planOf(s: Summary | null): { total: number; outStep: number; sft: number } {
  const init = s?.train?.find((r) => r.phase === "init");
  const sft = typeof init?.sft_steps === "number" ? init.sft_steps : 0;
  const grpo = typeof init?.grpo_steps === "number" ? init.grpo_steps : 0;
  const total = sft + grpo;
  if (total > 0) return { total, outStep: Math.round((total * 412) / 600), sft };
  return { total: 600, outStep: 412, sft: 400 };
}

function proofLine(id: string, s: Summary): string[] {
  const c = cardOf(id, s);
  const out: string[] = [];
  const base = c.scores.base, grad = c.scores.graduate;
  if (typeof base === "number" && typeof grad === "number") out.push(`${pctSmart(base)} → ${pctSmart(grad)} on a hidden${c.examN ? ` ${c.examN}-item` : ""} exam`);
  const gpu = s.receipt?.by_source?.["vast.gpu"];
  const m = s.receipt?.machines?.[0];
  if (typeof gpu === "number" && m?.gpu_name) {
    out.push(`${usd(gpu, 2)} of GPU time on ${m.interruptible ? "an interruptible " : "a "}${m.gpu_name} rented on Vast`);
  } else if (c.vastMachines > 0) {
    out.push(`taught on ${c.vastMachines} rented Vast GPU${c.vastMachines > 1 ? "s" : ""}`);
  }
  out.push("every step in a verifiable log");
  return out;
}

export default function Home() {
  const market = marketView();
  const latest = latestRunId();
  const summary = latest ? readSummary(latest) : null;
  const plan = planOf(summary);
  const proof = latest && summary ? proofLine(latest, summary) : ["every step in a verifiable log"];
  const scores = orderedScores(summary?.scores);
  const exam = summary?.exam ?? summary?.receipt?.exam;
  const de = summary?.double_entry ?? [];

  return (
    <>
      <section aria-labelledby="h" className="wrap">
        <div className={heroStyles.hero}>
          <div>
            <h1 id="h" className={`${heroStyles.h1} rise`} style={{ ["--d" as string]: ".04s" }}>
              The lesson moves when it&rsquo;s outbid.
            </h1>
            <p className={`${heroStyles.sub} rise`} style={{ ["--d" as string]: ".14s" }}>
              Hedgeschool teaches a small open model one new skill on the cheapest GPU it can find on Vast. Outbid mid-lesson, it saves a checkpoint, crosses to the next cheapest host and picks up from its last checkpoint.
            </p>
            <div className={`${heroStyles.ctas} rise`} style={{ ["--d" as string]: ".22s" }}>
              {latest ? (
                <Link className="btn btn-p" href={`/lessons/${latest}`}>
                  Watch a lesson
                </Link>
              ) : null}
              {latest ? (
                <a className="btn btn-g" href={`/graduate/${latest}`}>
                  Try the graduate
                </a>
              ) : null}
            </div>
            <p className={`${heroStyles.proof} rise`} style={{ ["--d" as string]: ".28s" }}>
              {proof.map((p, i) => (
                <span key={i}>
                  {i ? " · " : ""}
                  {i < proof.length - 1 ? <b>{p}</b> : p}
                </span>
              ))}
            </p>
          </div>
          <Globe
            locs={market.locs}
            route={market.route}
            offers={market.offers}
            hosts={market.hosts}
            countries={market.countries}
            stamp={stampOf(market.fetched)}
            total={plan.total}
            outStep={plan.outStep}
            sftSteps={plan.sft}
          />
        </div>
      </section>

      <section className={styles.band} id="how" aria-labelledby="how-h">
        <Reveal className="wrap">
          <div className={styles.head}>
            <h2 id="how-h">How a lesson runs</h2>
            <p>Four teachers, each an open model with one job, and one person who signs off on anything that costs money.</p>
          </div>
          <ol className={styles.steps}>
            {STEPS.map((s, i) => (
              <li key={s.verb}>
                <span className={styles.n}>{String(i + 1).padStart(2, "0")}</span>
                <h3>{s.verb}</h3>
                <p>{s.text}</p>
              </li>
            ))}
          </ol>
        </Reveal>
      </section>

      <section className={styles.band} aria-labelledby="trust-h">
        <Reveal className="wrap">
          <div className={styles.head}>
            <h2 id="trust-h">Why the numbers hold</h2>
            <p>Every claim on this site is checked by code, and every check leaves an event in the run&rsquo;s log.</p>
          </div>
          <dl className={styles.trust}>
            {TRUST.map((t) => (
              <div key={t.claim}>
                <dt>{t.claim}</dt>
                <dd>{t.how}</dd>
              </div>
            ))}
          </dl>
        </Reveal>
      </section>

      {latest && summary ? (
        <section className={styles.band} aria-labelledby="res-h">
          <Reveal className="wrap">
            <div className={styles.head}>
              <h2 id="res-h">A lesson on Vast</h2>
              <p>
                {skillTitle(summary.skill)}. Student {modelName(summary.student)}
                {summary.faculty_models?.dean ? `, faculty ${summary.faculty_models.dean}` : ""}.
              </p>
            </div>
            <div className={styles.results}>
              <div>
                {summary.request ? <blockquote className={styles.request}>{summary.request}</blockquote> : null}
                <ul className={styles.board} aria-label="Exam scores">
                  {scores.map((s) => (
                    <li key={s.key} className={s.key === "graduate" ? styles.grad : undefined}>
                      <span className={styles.who}>{s.label}</span>
                      <span className={styles.val}>{pctSmart(s.value)}</span>
                      <span className={styles.rule} aria-hidden="true">
                        <i style={{ width: `${Math.max(0, Math.min(1, s.value)) * 100}%` }} />
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className={styles.facts}>
                {exam ? (
                  <div>
                    <h3>Controls on the grader</h3>
                    <ul>
                      {typeof exam.gold_pass_rate === "number" ? <li><span>Gold answers</span><b>{pctSmart(exam.gold_pass_rate)}</b></li> : null}
                      {typeof exam.shuffled_pass_rate === "number" ? <li><span>Shuffled answers</span><b>{pctSmart(exam.shuffled_pass_rate)}</b></li> : null}
                      {typeof exam.always_most_common_rate === "number" ? <li><span>Always the most common answer</span><b>{pctSmart(exam.always_most_common_rate)}</b></li> : null}
                    </ul>
                  </div>
                ) : null}
                {de.length ? (
                  <div>
                    <h3>Double entry</h3>
                    <ul>
                      {de.map((r, i) => (
                        <li key={i}>
                          <span>Round {i + 1}{r.n_pairs ? `, ${r.n_pairs} pairs` : ""}</span>
                          <b className={r.passed ? styles.ok : undefined}>{pctSmart(r.agreement)}</b>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                <div>
                  <h3>Receipt</h3>
                  <ul>
                    {summary.receipt?.spent_usd != null ? <li><span>Tuition</span><b>{usd(summary.receipt.spent_usd, 4)}</b></li> : null}
                    {summary.events ? <li><span>Events in the log</span><b>{summary.events}</b></li> : null}
                    {summary.chain_head ? <li><span>Chain head</span><b className="mono">{short(summary.chain_head, 6)}</b></li> : null}
                  </ul>
                </div>
              </div>
            </div>
            <div className={styles.actions}>
              <Link className="btn btn-p" href={`/lessons/${latest}`}>
                Replay this lesson
              </Link>
              <Link className="btn btn-g" href="/verify">
                Verify its log
              </Link>
              <a className="btn btn-g" href={REPO} target="_blank" rel="noreferrer">
                Read the code
              </a>
            </div>
          </Reveal>
        </section>
      ) : null}
    </>
  );
}
