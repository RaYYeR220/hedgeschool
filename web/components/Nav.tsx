import Link from "next/link";
import { BrandMark } from "./BrandMark";
import { MenuCloser } from "./MenuCloser";
import styles from "./Nav.module.css";

export const REPO = "https://github.com/RaYYeR220/hedgeschool";

/** The graduate page is cross-origin isolated by its response headers, so it is always reached by a full page load. */
function Links({ latest }: { latest: string | null }) {
  return (
    <>
      <Link href="/lessons">Lessons</Link>
      {latest ? <a href={`/graduate/${latest}`}>Graduate</a> : null}
      <Link href="/verify">Verify</Link>
    </>
  );
}

export function Nav({ latest }: { latest: string | null }) {
  return (
    <header className={styles.nav}>
      <a className={styles.skip} href="#main">
        Skip to content
      </a>
      <div className={`wrap ${styles.bar}`}>
        <Link className={styles.brand} href="/" aria-label="Hedgeschool home">
          <BrandMark size={18} />
          Hedgeschool
        </Link>
        <nav className={styles.links} aria-label="Primary">
          <Links latest={latest} />
        </nav>
        <a className={styles.gh} href={REPO} target="_blank" rel="noreferrer">
          GitHub
        </a>
        <details className={styles.menu}>
          <summary aria-label="Menu">
            <span aria-hidden="true" className={styles.burger} />
            Menu
          </summary>
          <MenuCloser>
            <nav className={styles.sheet} aria-label="Primary">
              <Links latest={latest} />
              <a href={REPO} target="_blank" rel="noreferrer">
                GitHub
              </a>
            </nav>
          </MenuCloser>
        </details>
      </div>
    </header>
  );
}
