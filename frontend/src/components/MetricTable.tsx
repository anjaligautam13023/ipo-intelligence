import { ABSENT, metricValue } from "@/lib/format";
import type { Metric } from "@/lib/types";

import { MissingNote } from "@/components/ui";

/**
 * Renders metrics with the arithmetic that produced each one. A row with no value
 * says so and shows what was missing, rather than being dropped from the table.
 */
export function MetricTable({
  metrics,
  keys,
  caption,
}: {
  metrics: Record<string, Metric>;
  keys: string[];
  caption?: string;
}) {
  const rows = keys.map((key) => metrics[key]).filter(Boolean);
  if (!rows.length) {
    return <MissingNote>No metrics were computed for this section.</MissingNote>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        {caption ? (
          <caption className="pb-2 text-left text-xs text-ink-muted">{caption}</caption>
        ) : null}
        <thead>
          <tr className="border-b border-hairline text-left text-xs uppercase tracking-wide text-ink-muted">
            <th scope="col" className="py-2 pr-4 font-medium">
              Metric
            </th>
            <th scope="col" className="py-2 pr-4 text-right font-medium">
              Value
            </th>
            <th scope="col" className="py-2 font-medium">
              How it is computed
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((metric) => (
            <tr key={metric.key} className="border-b border-hairline align-top last:border-0">
              <th scope="row" className="py-2 pr-4 text-left font-normal">
                <span className={metric.available ? "" : "text-ink-muted"}>{metric.label}</span>
                {metric.note ? (
                  <span className="mt-0.5 block text-xs text-ink-secondary">{metric.note}</span>
                ) : null}
              </th>
              <td
                className={`tabular py-2 pr-4 text-right font-medium ${
                  metric.available ? "" : "text-ink-muted"
                }`}
              >
                {metric.available ? metricValue(metric.value, metric.unit) : ABSENT}
              </td>
              <td className="py-2 text-xs text-ink-secondary">
                <code className="whitespace-pre-wrap break-words">{metric.formula ?? ABSENT}</code>
                <InputList inputs={metric.inputs} available={metric.available} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function InputList({
  inputs,
  available,
}: {
  inputs: Record<string, unknown>;
  available: boolean;
}) {
  const entries = Object.entries(inputs ?? {});
  if (!entries.length) return null;
  const missing = entries.filter(([, value]) => value === null || value === undefined);
  return (
    <div className="mt-1 space-y-0.5 text-[11px] text-ink-muted">
      <div className="flex flex-wrap gap-x-3">
        {entries
          .filter(([, value]) => value !== null && value !== undefined)
          .map(([key, value]) => (
            <span key={key}>
              {key} = {formatInput(value)}
            </span>
          ))}
      </div>
      {!available && missing.length ? (
        <div className="text-ink-secondary">
          unavailable because {missing.map(([key]) => key).join(", ")} {missing.length === 1 ? "is" : "are"} missing
        </div>
      ) : null}
    </div>
  );
}

function formatInput(value: unknown): string {
  if (typeof value === "number") {
    const abs = Math.abs(value);
    if (abs >= 1e7) return `${(value / 1e7).toFixed(2)} cr`;
    if (abs >= 1e5) return `${(value / 1e5).toFixed(2)} lakh`;
    return value.toLocaleString("en-IN", { maximumFractionDigits: 4 });
  }
  if (Array.isArray(value)) return `[${value.length} value${value.length === 1 ? "" : "s"}]`;
  if (typeof value === "object") return "{...}";
  return String(value);
}
