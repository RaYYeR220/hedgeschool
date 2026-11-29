// Server-side readers for the exported runs in public/runs. Every run listed in runs/index.json is
// read the same way; nothing here knows about a particular run.
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import type { RunCard, Sample, Summary } from "./types";

const RUNS = join(process.cwd(), "public", "runs");

function readJson<T>(path: string): T | null {
  try {
    return existsSync(path) ? (JSON.parse(readFileSync(path, "utf-8")) as T) : null;
  } catch {
    return null;
  }
}

export const isRunId = (id: string): boolean => /^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$/.test(id);

export function runIds(): string[] {
  const ids = readJson<unknown>(join(RUNS, "index.json"));
  return Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string" && isRunId(x)) : [];
}

export function readSummary(id: string): Summary | null {
  return isRunId(id) ? readJson<Summary>(join(RUNS, id, "summary.json")) : null;
}

export function readSamples(id: string): Sample[] {
  const s = isRunId(id) ? readJson<Sample[]>(join(RUNS, id, "samples.json")) : null;
  return Array.isArray(s) ? s : [];
}

export function hasLog(id: string): boolean {
  return isRunId(id) && existsSync(join(RUNS, id, "log.jsonl"));
}

export function cardOf(id: string, s: Summary): RunCard {
  const machines = s.receipt?.machines ?? s.machines ?? [];
  const vast = (s.machines ?? []).filter((m) => m.backend === "vast").length;
  return {
    id,
    skill: s.skill ?? s.syllabus?.skill_name ?? s.receipt?.skill,
    request: s.request,
    started: s.started,
    events: s.events,
    scores: s.scores ?? s.receipt?.scores ?? {},
    spentUsd: s.receipt?.spent_usd,
    vastMachines: vast,
    relocations: s.receipt?.relocations ?? (machines.length > 1 ? machines.length - 1 : undefined),
    examN: s.exam?.n ?? s.receipt?.exam?.n,
  };
}

/** All runs with a readable summary, newest first. */
export function runCards(): RunCard[] {
  return runIds()
    .map((id) => {
      const s = readSummary(id);
      return s ? cardOf(id, s) : null;
    })
    .filter((x): x is RunCard => x !== null)
    .sort((a, b) => (b.started ?? 0) - (a.started ?? 0));
}

/** The lesson the landing features: the first entry of runs/index.json (the list order is curated). */
export function latestRunId(): string | null {
  const first = runIds().find((id) => readSummary(id) !== null);
  return first ?? runCards()[0]?.id ?? null;
}
