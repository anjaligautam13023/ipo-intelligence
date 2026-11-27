import Link from "next/link";
import type { ReactNode } from "react";

import { ABSENT, titleise } from "@/lib/format";

export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`rounded-card border border-hairline bg-surface p-5 ${className}`}
    >
      {children}
    </div>
  );
}

export function Section({
  id,
  title,
  subtitle,
  aside,
  children,
}: {
  id?: string;
  title: string;
  subtitle?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-20">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          {subtitle ? (
            <p className="mt-1 max-w-3xl text-sm text-ink-secondary">{subtitle}</p>
          ) : null}
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** A headline figure. `note` is where an absent value explains itself. */
export function StatTile({
  label,
  value,
  note,
  tone = "default",
}: {
  label: string;
  value: string;
  note?: string | null;
  tone?: "default" | "muted" | "good" | "critical";
}) {
  const toneClass =
    tone === "good"
      ? "text-status-good"
      : tone === "critical"
        ? "text-status-critical"
        : tone === "muted"
          ? "text-ink-muted"
          : "text-ink";
  return (
    <Card className="flex flex-col gap-1">
      <span className="text-xs uppercase tracking-wide text-ink-muted">{label}</span>
      <span className={`text-2xl font-semibold ${toneClass}`}>{value}</span>
      {note ? <span className="text-xs leading-snug text-ink-secondary">{note}</span> : null}
    </Card>
  );
}

export function Badge({
  children,
  tone = "neutral",
  title,
}: {
  children: ReactNode;
  tone?: "neutral" | "good" | "warning" | "critical" | "info";
  title?: string;
}) {
  const map: Record<string, string> = {
    neutral: "border-hairline text-ink-secondary",
    info: "border-series-1 text-series-1",
    good: "border-status-good text-status-good",
    warning: "border-status-serious text-status-serious",
    critical: "border-status-critical text-status-critical",
  };
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs ${map[tone]}`}
    >
      {children}
    </span>
  );
}

/** Used wherever a figure is absent, so the page states the gap rather than hiding it. */
export function MissingNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-card border border-dashed border-hairline px-3 py-2 text-sm text-ink-secondary">
      {children}
    </p>
  );
}

export function ErrorNote({ error, status }: { error: string; status?: number }) {
  return (
    <Card className="border-status-critical/40">
      <p className="text-sm font-medium text-status-critical">Data could not be loaded</p>
      <p className="mt-1 text-sm text-ink-secondary">{error}</p>
      {status ? <p className="mt-1 text-xs text-ink-muted">HTTP {status}</p> : null}
    </Card>
  );
}

export function KeyValue({
  rows,
}: {
  rows: { label: string; value: ReactNode; title?: string }[];
}) {
  return (
    <dl className="grid grid-cols-1 gap-x-8 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
      {rows.map((row) => (
        <div key={row.label} className="flex items-baseline justify-between gap-3 border-b border-hairline py-1.5">
          <dt className="text-sm text-ink-secondary" title={row.title}>
            {row.label}
          </dt>
          <dd className="tabular text-sm font-medium">{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SourceChip({ count, href }: { count: number; href: string }) {
  return (
    <Link
      href={href}
      className="text-xs text-series-1 underline decoration-dotted underline-offset-2"
    >
      {count} sourced field{count === 1 ? "" : "s"}
    </Link>
  );
}

export function FindingList({
  findings,
  emptyMessage,
}: {
  findings: {
    key: string;
    title: string;
    detail: string;
    severity: string;
    evidence_kind: string;
    metric_key: string | null;
    metric_value: number | null;
  }[];
  emptyMessage: string;
}) {
  if (!findings.length) {
    return <MissingNote>{emptyMessage}</MissingNote>;
  }
  return (
    <ul className="space-y-2">
      {findings.map((finding) => (
        <li key={finding.key} className="border-b border-hairline pb-2 last:border-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium">{finding.title}</span>
            <Badge
              tone={
                finding.severity === "high"
                  ? "critical"
                  : finding.severity === "medium"
                    ? "warning"
                    : "neutral"
              }
            >
              {titleise(finding.severity)}
            </Badge>
            <Badge
              tone="neutral"
              title={
                finding.evidence_kind === "sourced"
                  ? "Backed by a document or URL"
                  : "Derived by this platform from the data it holds"
              }
            >
              {finding.evidence_kind === "sourced" ? "Sourced" : "Analytical observation"}
            </Badge>
          </div>
          <p className="mt-0.5 text-sm text-ink-secondary">{finding.detail || ABSENT}</p>
        </li>
      ))}
    </ul>
  );
}
