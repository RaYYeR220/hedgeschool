import type { Metadata } from "next";
import { Suspense } from "react";
import { notFound } from "next/navigation";
import { readSamples, readSummary, runIds } from "@/lib/runs";
import { graduateFor } from "@/lib/graduates";
import { skillTitle } from "@/lib/format";
import { GraduateClient } from "./GraduateClient";

export function generateStaticParams() {
  return runIds().map((run) => ({ run }));
}

export async function generateMetadata({ params }: PageProps<"/graduate/[run]">): Promise<Metadata> {
  const { run } = await params;
  const s = readSummary(run);
  return {
    title: s ? `Try the graduate: ${skillTitle(s.skill)}` : "Try the graduate",
    description: "Run the lesson's graduate in your own browser with WebGPU, and compare it with the exam's gold answers.",
  };
}

export default function GraduatePage({ params }: PageProps<"/graduate/[run]">) {
  return (
    <div className="sheet">
      <Suspense fallback={<p className="wrap muted">Opening the graduate…</p>}>
        <Graduate params={params} />
      </Suspense>
    </div>
  );
}

async function Graduate({ params }: { params: PageProps<"/graduate/[run]">["params"] }) {
  const { run } = await params;
  const summary = readSummary(run);
  if (!summary) notFound();
  const samples = readSamples(run);
  return (
    <GraduateClient
      run={run}
      skill={skillTitle(summary.skill)}
      request={summary.request ?? null}
      outputFormat={summary.syllabus?.output_format ?? null}
      graduateScore={summary.scores?.graduate ?? null}
      baseScore={summary.scores?.base ?? null}
      model={graduateFor(run)}
      samples={samples}
    />
  );
}
