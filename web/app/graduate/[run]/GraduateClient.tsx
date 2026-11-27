"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { Wllama } from "@wllama/wllama";
import type { GraduateModel } from "@/lib/graduates";
import type { Sample } from "@/lib/types";
import { pctSmart } from "@/lib/format";
import styles from "./graduate.module.css";

type Props = {
  run: string;
  skill: string;
  request: string | null;
  outputFormat: string | null;
  graduateScore: number | null;
  baseScore: number | null;
  model: GraduateModel | null;
  samples: Sample[];
};

type Engine =
  | { state: "idle" }
  | { state: "loading"; loaded: number; total: number; started: number }
  | { state: "ready"; backend: "WebGPU" | "CPU"; threads: number; loadS: number; fellBack: boolean }
  | { state: "error"; message: string };

type Answer = { text: string; running: boolean; tokS: number | null; tokens: number; error?: string };

const MAX_TOKENS = 96;
const MB = (b: number) => (b / 1e6).toFixed(0);

export function GraduateClient({ run, skill, request, outputFormat, graduateScore, baseScore, model, samples }: Props) {
  const [engine, setEngine] = useState<Engine>({ state: "idle" });
  const [env, setEnv] = useState<{ webgpu: boolean; isolated: boolean; cores: number } | null>(null);
  const [sel, setSel] = useState(0);
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [free, setFree] = useState("");
  const [freeAnswer, setFreeAnswer] = useState<Answer | null>(null);
  const wl = useRef<Wllama | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    setEnv({
      webgpu: typeof navigator !== "undefined" && "gpu" in navigator,
      isolated: typeof crossOriginIsolated !== "undefined" && crossOriginIsolated,
      cores: navigator.hardwareConcurrency || 1,
    });
  }, []);

  const loadModel = useCallback(async () => {
    if (!model) return;
    const started = performance.now();
    setEngine({ state: "loading", loaded: 0, total: (model.sizeMB ?? 0) * 1e6, started });
    try {
      const { Wllama } = await import("@wllama/wllama");
      const paths = { default: "/wllama/wllama.wasm" };
      const cfg = { suppressNativeLog: true };
      let w = new Wllama(paths, cfg);
      const gpu = w.isSupportWebGPU();
      const params = {
        n_ctx: 2048,
        n_gpu_layers: gpu ? 99 : 0,
        progressCallback: ({ loaded, total }: { loaded: number; total: number }) =>
          setEngine({ state: "loading", loaded, total, started }),
      };
      let fellBack = false;
      try {
        await w.loadModelFromUrl(model.ggufUrl, params);
      } catch (e) {
        if (!gpu) throw e;
        // the WebGPU path failed on this adapter: run the same file on the CPU instead
        fellBack = true;
        try {
          await w.exit();
        } catch {}
        w = new Wllama(paths, cfg);
        await w.loadModelFromUrl(model.ggufUrl, { ...params, n_gpu_layers: 0 });
      }
      wl.current = w;
      setEngine({
        state: "ready",
        backend: gpu && !fellBack ? "WebGPU" : "CPU",
        threads: w.getNumThreads(),
        loadS: (performance.now() - started) / 1000,
        fellBack,
      });
    } catch (e) {
      setEngine({ state: "error", message: e instanceof Error ? e.message : String(e) });
    }
  }, [model]);

  const generate = useCallback(async (prompt: string, onUpdate: (a: Answer) => void) => {
    const w = wl.current;
    if (!w) return;
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    let text = "", n = 0, tFirst = 0, tokS: number | null = null;
    onUpdate({ text, running: true, tokS, tokens: 0 });
    try {
      const stream = await w.createChatCompletion({
        messages: [{ role: "user", content: prompt }],
        max_tokens: MAX_TOKENS,
        temperature: 0,
        stream: true,
        abortSignal: ctl.signal,
        chat_template_kwargs: { enable_thinking: false },
      });
      for await (const chunk of stream) {
        const d = chunk.choices?.[0]?.delta?.content;
        if (d) {
          if (!n) tFirst = performance.now();
          n++;
          text += d;
          const el = (performance.now() - tFirst) / 1000;
          if (n > 2 && el > 0) tokS = (n - 1) / el;
          onUpdate({ text, running: true, tokS, tokens: n });
        }
        if (chunk.timings?.predicted_per_second) tokS = chunk.timings.predicted_per_second;
      }
      onUpdate({ text, running: false, tokS, tokens: n });
    } catch (e) {
      const aborted = ctl.signal.aborted;
      onUpdate({ text, running: false, tokS, tokens: n, error: aborted ? undefined : e instanceof Error ? e.message : String(e) });
    }
  }, []);

  const item = samples[sel];
  const runItem = useCallback(
    (s: Sample) => generate(s.prompt, (a) => setAnswers((prev) => ({ ...prev, [s.id]: a }))),
    [generate],
  );

  // once the model is ready, answer the selected exam item straight away
  useEffect(() => {
    if (engine.state === "ready" && item && !answers[item.id]) runItem(item);
  }, [engine.state, item, answers, runItem]);

  const busy = Object.values(answers).some((a) => a.running) || !!freeAnswer?.running;
  const live = item ? answers[item.id] : undefined;
  const ready = engine.state === "ready";

  return (
    <div className="wrap">
      <div className={styles.crumbs}>
        <Link href="/lessons">Lessons</Link>
        <span aria-hidden="true">/</span>
        <Link href={`/lessons/${run}`}>{skill}</Link>
        <span aria-hidden="true">/</span>
        <span>Graduate</span>
      </div>
      <header className={styles.head}>
        <div>
          <h1>Try the graduate</h1>
          <p className={styles.lede}>
            {skill}, running in this tab. On a GPU through WebGPU when your browser has it, on the CPU otherwise. Nothing you type leaves the page.
          </p>
        </div>
        {graduateScore != null || baseScore != null ? (
          <dl className={styles.scores}>
            {baseScore != null ? (
              <div>
                <dt>Untaught student</dt>
                <dd>{pctSmart(baseScore)}</dd>
              </div>
            ) : null}
            {graduateScore != null ? (
              <div className={styles.gradScore}>
                <dt>Graduate on the sealed exam</dt>
                <dd>{pctSmart(graduateScore)}</dd>
              </div>
            ) : null}
          </dl>
        ) : null}
      </header>

      {!model ? (
        <p className={styles.notice}>No in-browser model is configured for this run yet.</p>
      ) : (
        <>
          {model.isBase ? (
            <p className={styles.pending}>
              <b>Graduate upload pending.</b> Until this run&rsquo;s graduate is published to Hugging Face, the page runs the
              untaught base model. Its answers show where the lesson started, not where it ended; the graduate&rsquo;s own exam
              answers are shown beside it.
            </p>
          ) : null}

          <section className={styles.engine} aria-label="Model">
            <div className={styles.engineMain}>
              <p className={styles.modelTitle}>{model.title}</p>
              <p className={styles.modelUrl}>{model.ggufUrl.replace(/^https:\/\//, "")}</p>
              {engine.state === "idle" ? (
                <button className="btn btn-p" onClick={loadModel}>
                  Download and load{model.sizeMB ? ` (${model.sizeMB} MB)` : ""}
                </button>
              ) : null}
              {engine.state === "loading" ? (
                <div className={styles.progress} role="progressbar" aria-valuemin={0} aria-valuemax={engine.total || 1} aria-valuenow={engine.loaded} aria-label="Model download">
                  <div className={styles.progressBar}>
                    <i style={{ width: `${engine.total ? Math.min(100, (engine.loaded / engine.total) * 100) : 4}%` }} />
                  </div>
                  <p className="mono">
                    {engine.loaded >= engine.total && engine.total > 0
                      ? "Downloaded, starting the model…"
                      : `${MB(engine.loaded)} of ${engine.total ? MB(engine.total) : "?"} MB`}
                  </p>
                </div>
              ) : null}
              {engine.state === "error" ? (
                <div>
                  <p className={styles.err}>The model did not load: {engine.message}</p>
                  <button className="btn btn-g btn-sm" onClick={loadModel}>
                    Try again
                  </button>
                </div>
              ) : null}
              {engine.state === "ready" ? (
                <p className={styles.readyLine}>
                  <span className={styles.dot} aria-hidden="true" />
                  Ready in {engine.loadS.toFixed(1)} s{engine.fellBack ? ". WebGPU failed on this adapter, so it runs on the CPU." : "."}
                </p>
              ) : null}
            </div>
            <dl className={styles.envList}>
              <div>
                <dt>Runs on</dt>
                <dd>{engine.state === "ready" ? engine.backend : env ? (env.webgpu ? "WebGPU" : "CPU (WebAssembly)") : "–"}</dd>
              </div>
              <div>
                <dt>Threads</dt>
                <dd>
                  {engine.state === "ready" ? engine.threads : env ? (env.isolated ? `up to ${env.cores}` : "1") : "–"}
                  {env && !env.isolated ? <span className="muted"> (page not isolated)</span> : null}
                </dd>
              </div>
              <div>
                <dt>Speed</dt>
                <dd className="mono">{live?.tokS ? `${live.tokS.toFixed(1)} tok/s` : freeAnswer?.tokS ? `${freeAnswer.tokS.toFixed(1)} tok/s` : "–"}</dd>
              </div>
            </dl>
          </section>
        </>
      )}

      {samples.length ? (
        <section className={styles.exam} aria-label="Exam items">
          <div className={styles.items}>
            <h2>Exam items</h2>
            <p className={styles.small}>Drawn from the sealed exam after it was sat. Pick one to compare.</p>
            <ol className={styles.itemList}>
              {samples.map((s, i) => {
                const g = s.by.graduate;
                return (
                  <li key={s.id}>
                    <button
                      className={styles.itemBtn}
                      aria-pressed={i === sel}
                      onClick={() => setSel(i)}
                    >
                      <span className={styles.itemText}>{s.prompt}</span>
                      {g ? <span className={g.score >= 1 ? styles.markOk : styles.markBad}>{g.score >= 1 ? "graduate right" : "graduate wrong"}</span> : null}
                    </button>
                  </li>
                );
              })}
            </ol>
          </div>

          {item ? (
            <div className={styles.compare}>
              <h2>Compare</h2>
              <pre className={styles.prompt}>{item.prompt}</pre>
              <div className={styles.rows}>
                <Row label="Gold answer" value={item.answer} tone="gold" />
                {item.by.graduate ? <Row label="Graduate, during the exam" value={item.by.graduate.completion} tone={item.by.graduate.score >= 1 ? "ok" : "bad"} /> : null}
                {item.by.base ? <Row label="Untaught student, during the exam" value={item.by.base.completion} tone={item.by.base.score >= 1 ? "ok" : "bad"} /> : null}
                {item.by["base+3shot"] ? <Row label="Student with 3 examples, during the exam" value={item.by["base+3shot"].completion} tone={item.by["base+3shot"].score >= 1 ? "ok" : "bad"} /> : null}
                <div className={styles.liveRow}>
                  <div className={styles.rowHead}>
                    <span>Live, in this browser{model?.isBase ? " (base model)" : ""}</span>
                    {live && !live.running && live.text ? (
                      <span className={live.text.trim() === item.answer ? styles.markOk : styles.markBad}>
                        {live.text.trim() === item.answer ? "matches gold" : "differs from gold"}
                      </span>
                    ) : null}
                  </div>
                  <pre className={styles.liveText} aria-live="polite">
                    {live?.text || (live?.running ? "…" : ready ? "" : "Load the model to answer here.")}
                    {live?.running ? <span className={styles.caret} aria-hidden="true" /> : null}
                  </pre>
                  {live?.error ? <p className={styles.err}>{live.error}</p> : null}
                  {ready ? (
                    <button className="btn btn-g btn-sm" onClick={() => runItem(item)} disabled={busy}>
                      {live ? "Answer again" : "Answer"}
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
          ) : null}
        </section>
      ) : null}

      <section className={styles.freeform} aria-label="Ask your own">
        <h2>Ask your own</h2>
        <p className={styles.small}>
          {outputFormat ? `The skill expects: ${outputFormat.split(". ")[0]}.` : request ?? "Type a prompt in the skill's format."}
        </p>
        <form
          className={styles.form}
          onSubmit={(e) => {
            e.preventDefault();
            if (!free.trim() || !ready) return;
            generate(free, setFreeAnswer);
          }}
        >
          <textarea
            value={free}
            onChange={(e) => setFree(e.target.value)}
            rows={3}
            placeholder={samples[0]?.prompt ?? "Your prompt"}
            aria-label="Your prompt"
          />
          <button className="btn btn-p" type="submit" disabled={!ready || busy || !free.trim()}>
            Ask
          </button>
        </form>
        {freeAnswer ? (
          <pre className={styles.liveText} aria-live="polite">
            {freeAnswer.text || "…"}
            {freeAnswer.running ? <span className={styles.caret} aria-hidden="true" /> : null}
          </pre>
        ) : null}
        {!ready ? <p className={styles.small}>Load the model above to ask it anything.</p> : null}
      </section>
    </div>
  );
}

function Row({ label, value, tone }: { label: string; value: string; tone: "gold" | "ok" | "bad" }) {
  const [open, setOpen] = useState(false);
  const long = value.length > 160;
  return (
    <div className={styles.row}>
      <div className={styles.rowHead}>
        <span>{label}</span>
        {tone !== "gold" ? <span className={tone === "ok" ? styles.markOk : styles.markBad}>{tone === "ok" ? "scored 1" : "scored 0"}</span> : null}
      </div>
      <pre className={tone === "gold" ? styles.gold : undefined}>{long && !open ? `${value.slice(0, 160)}…` : value}</pre>
      {long ? (
        <button className={styles.more} onClick={() => setOpen((o) => !o)}>
          {open ? "Show less" : "Show the whole answer"}
        </button>
      ) : null}
    </div>
  );
}
