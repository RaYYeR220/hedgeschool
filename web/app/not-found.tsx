import Link from "next/link";

export default function NotFound() {
  return (
    <div className="sheet">
      <div className="wrap" style={{ display: "grid", gap: 16, justifyItems: "start" }}>
        <h1 style={{ fontWeight: 500, fontSize: "clamp(40px, 5vw, 60px)", letterSpacing: "-0.035em", lineHeight: 1 }}>Nothing at this address</h1>
        <p style={{ color: "var(--ink-2)", maxWidth: "34em" }}>
          The lesson or page you followed is not on this site. Exported lessons are listed on the lessons page.
        </p>
        <Link className="btn btn-p" href="/lessons">
          See the lessons
        </Link>
      </div>
    </div>
  );
}
