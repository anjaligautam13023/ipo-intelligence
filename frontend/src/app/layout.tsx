import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: "IPO Intelligence",
  description:
    "Evidence-backed listing gain analysis for Indian Mainboard IPOs, with every figure sourced and every prediction scored against the verified outcome.",
};

const NAV = [
  { href: "/", label: "Dashboard" },
  { href: "/ipos", label: "IPOs" },
  { href: "/learning", label: "Model accuracy" },
  { href: "/sources", label: "Data sources" },
];

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="border-b border-hairline bg-surface">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
            <Link href="/" className="text-sm font-semibold tracking-tight">
              IPO Intelligence
            </Link>
            <nav className="flex flex-wrap items-center gap-4">
              {NAV.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className="text-sm text-ink-secondary hover:text-ink"
                >
                  {item.label}
                </Link>
              ))}
            </nav>
            <span className="ml-auto text-xs text-ink-muted">Indian Mainboard issues</span>
          </div>
        </header>
        <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
        <footer className="border-t border-hairline px-4 py-6">
          <div className="mx-auto max-w-6xl space-y-1 text-xs text-ink-muted">
            <p>
              Analysis only. Nothing here is investment advice, and a prediction interval is
              not a probability of profit.
            </p>
            <p>
              Grey market premium is unofficial, unregulated data. It is labelled wherever it
              appears and never counted as exchange information.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
