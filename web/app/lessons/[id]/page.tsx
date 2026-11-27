import type { Metadata } from "next";
import { Suspense } from "react";
import { notFound } from "next/navigation";
import { hasLog, readSummary, runIds } from "@/lib/runs";
import { skillTitle } from "@/lib/format";
import { Replay } from "./Replay";

export function generateStaticParams() {
  return runIds().map((id) => ({ id }));
}

export async function generateMetadata({ params }: PageProps<"/lessons/[id]">): Promise<Metadata> {
  const { id } = await params;
  const s = readSummary(id);
  return {
    title: s ? `${skillTitle(s.skill)}, a lesson replay` : "Lesson replay",
    description: s?.request ?? "A replay of a Hedgeschool lesson from its hash-chained log.",
  };
}

export default function LessonPage({ params }: PageProps<"/lessons/[id]">) {
  return (
    <div className="sheet">
      <Suspense fallback={<p className="wrap muted">Opening the lesson…</p>}>
        <Lesson params={params} />
      </Suspense>
    </div>
  );
}

async function Lesson({ params }: { params: PageProps<"/lessons/[id]">["params"] }) {
  const { id } = await params;
  const summary = readSummary(id);
  const staticLog = hasLog(id);
  const liveApi = process.env.NEXT_PUBLIC_SCHOOL_API || null;
  if (!summary && !staticLog && !liveApi) notFound();
  return <Replay id={id} summary={summary} staticLog={staticLog} liveApi={liveApi} />;
}
