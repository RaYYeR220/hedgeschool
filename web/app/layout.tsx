import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { IBM_Plex_Mono } from "next/font/google";
import { Nav } from "@/components/Nav";
import { Footer } from "@/components/Footer";
import { latestRunId } from "@/lib/runs";
import "./globals.css";

const gambetta = localFont({
  src: [
    { path: "./fonts/Gambetta-Regular.woff2", weight: "400", style: "normal" },
    { path: "./fonts/Gambetta-Medium.woff2", weight: "500", style: "normal" },
    { path: "./fonts/Gambetta-Semibold.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-gambetta",
  display: "swap",
});

const plexMono = IBM_Plex_Mono({
  weight: ["400", "500"],
  subsets: ["latin"],
  variable: "--font-plex-mono",
  display: "swap",
});

const site =
  process.env.NEXT_PUBLIC_SITE_URL ??
  (process.env.VERCEL_PROJECT_PRODUCTION_URL ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}` : "http://localhost:3000");

const description =
  "Hedgeschool teaches a small open model one new skill on the cheapest GPU it can find on Vast. Outbid mid-lesson, it saves a checkpoint, moves to the next cheapest host and picks up from its last checkpoint.";

export const metadata: Metadata = {
  metadataBase: new URL(site),
  title: { default: "Hedgeschool", template: "%s | Hedgeschool" },
  description,
  openGraph: { title: "Hedgeschool", description, type: "website", siteName: "Hedgeschool" },
  twitter: { card: "summary_large_image", title: "Hedgeschool", description },
};

export const viewport: Viewport = {
  themeColor: "#3e6a64",
  colorScheme: "dark",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  const latest = latestRunId();
  return (
    <html lang="en" className={`${gambetta.variable} ${plexMono.variable}`}>
      <body>
        <Nav latest={latest} />
        <main id="main">{children}</main>
        <Footer latest={latest} />
      </body>
    </html>
  );
}
