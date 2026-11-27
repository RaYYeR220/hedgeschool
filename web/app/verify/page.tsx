import type { Metadata } from "next";
import { latestRunId } from "@/lib/runs";
import { VerifyClient } from "./VerifyClient";

export const metadata: Metadata = {
  title: "Verify a log",
  description: "Re-hash a Hedgeschool run log in your browser and see exactly which link breaks if one event was edited.",
};

export default function VerifyPage() {
  return (
    <div className="sheet">
      <VerifyClient sampleRun={latestRunId()} />
    </div>
  );
}
