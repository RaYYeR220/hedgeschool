import type { Metadata } from "next";
import Link from "next/link";
import { runCards } from "@/lib/runs";
import { dateOf, pctSmart, plural, skillTitle, usd } from "@/lib/format";
import styles from "./lessons.module.css";

export const metadata: Metadata = {
  title: "Lessons",
  description: "Every Hedgeschool lesson with an exported, hash-chained log you can replay and verify.",
};

export default function LessonsPage() {
  const runs = runCards();
  return (
    <div className="sheet">
      <div className="wrap">
        <header className={styles.head}>
          <h1>Lessons</h1>
          <p>Each lesson is replayed from its own log. The page checks the hash chain in your browser before it plays a single event.</p>
        </header>
        {runs.length === 0 ? (
          <p className={styles.empty}>No lessons have been exported yet. Runs appear here once <code>scripts/export_run.py</code> publishes them.</p>
        ) : (
          <ol className={styles.list}>
            {runs.map((r) => {
              const base = r.scores.base, grad = r.scores.graduate;
              return (
                <li key={r.id}>
                  <Link href={`/lessons/${r.id}`} className={styles.row}>
                    <div className={styles.main}>
                      <h2>{skillTitle(r.skill)}</h2>
                      {r.request ? <p className={styles.req}>{r.request}</p> : null}
                      <p className={styles.id}>
                        <span className="mono">{r.id}</span>
                        {r.events ? <span> · {plural(r.events, "event")}</span> : null}
                      </p>
                    </div>
                    <dl className={styles.stats}>
                      {typeof base === "number" || typeof grad === "number" ? (
                        <div className={styles.score}>
                          <dt>Exam</dt>
                          <dd>
                            {typeof base === "number" ? <span className={styles.from}>{pctSmart(base)}</span> : null}
                            {typeof base === "number" && typeof grad === "number" ? <span className={styles.arrow} aria-label="to"> → </span> : null}
                            {typeof grad === "number" ? <span className={styles.to}>{pctSmart(grad)}</span> : null}
                          </dd>
                        </div>
                      ) : null}
                      {r.spentUsd != null ? (
                        <div>
                          <dt>Tuition</dt>
                          <dd className="mono">{usd(r.spentUsd, 2)}</dd>
                        </div>
                      ) : null}
                      {r.started ? (
                        <div>
                          <dt>Date</dt>
                          <dd>{dateOf(r.started)}</dd>
                        </div>
                      ) : null}
                      {r.vastMachines ? (
                        <div>
                          <dt>Vast GPUs</dt>
                          <dd className="mono">{r.vastMachines}</dd>
                        </div>
                      ) : null}
                    </dl>
                    <span className={styles.go}>Replay</span>
                  </Link>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </div>
  );
}
