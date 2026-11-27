// Shapes of the files a finished run exports (scripts/export_run.py) and of the events in its log.

export type Payload = Record<string, unknown>;

export type RunEvent = {
  seq: number;
  ts: number;
  run_id: string;
  actor: string;
  kind: string;
  payload: Payload;
  prev: string;
  hash: string;
};

export type Scores = Record<string, number>;

export type ExamInfo = {
  n?: number;
  sha256?: string;
  seed?: string | null;
  gold_pass_rate?: number;
  always_most_common_rate?: number;
  shuffled_pass_rate?: number;
};

export type Machine = {
  backend?: string;
  instance_id?: number | string | null;
  gpu_name?: string;
  where?: string;
  price_per_hour?: number;
  interruptible?: boolean;
  resume?: boolean;
};

export type Receipt = {
  skill?: string;
  scores?: Scores;
  spent_usd?: number;
  by_source?: Record<string, number>;
  machines?: Machine[];
  relocations?: number;
  graduate_sha256?: string;
  exam?: ExamInfo;
  log_head?: string;
};

export type Syllabus = {
  skill_name?: string;
  summary?: string;
  input_format?: string;
  output_format?: string;
  decision_rule?: string;
  examples?: { prompt: string; answer: string }[];
  success_bar?: string;
  budget_usd?: number;
};

export type TrainRow = Record<string, unknown> & { phase?: string; step?: number };

export type Summary = {
  run_id: string;
  request?: string;
  student?: string;
  faculty_models?: Record<string, string>;
  started?: number;
  finished?: number;
  events?: number;
  chain_head?: string;
  skill?: string;
  syllabus?: Syllabus;
  syllabus_revisions?: number;
  double_entry?: { agreement?: number; n_pairs?: number; passed?: boolean }[];
  exam?: ExamInfo;
  scores?: Scores;
  train?: TrainRow[];
  machines?: Machine[];
  evictions?: number;
  signoffs?: { reason?: string; est_usd?: number }[];
  denied_tool_calls?: number;
  graduate_sha256?: string;
  receipt?: Receipt;
};

export type Sample = {
  id: string;
  prompt: string;
  answer: string;
  by: Record<string, { completion: string; score: number }>;
};

/** One row of the run list: the summary fields the list and landing need, nothing heavier. */
export type RunCard = {
  id: string;
  skill?: string;
  request?: string;
  started?: number;
  events?: number;
  scores: Scores;
  spentUsd?: number;
  vastMachines: number;
  relocations?: number;
  examN?: number;
};
