import Link from "next/link";
import { BrandMark } from "./BrandMark";
import { REPO } from "./Nav";
import styles from "./Footer.module.css";

export function Footer({ latest }: { latest: string | null }) {
  return (
    <footer className={styles.foot}>
      <div className={`wrap ${styles.row}`}>
        <p className={styles.built}>
          <BrandMark size={14} />
          Built on Vast.ai · open models end to end
        </p>
        <nav className={styles.links} aria-label="Footer">
          <Link href="/lessons">Lessons</Link>
          {latest ? <a href={`/graduate/${latest}`}>Graduate</a> : null}
          <Link href="/verify">Verify a log</Link>
          <a href={REPO} target="_blank" rel="noreferrer">
            Source on GitHub
          </a>
        </nav>
      </div>
    </footer>
  );
}
