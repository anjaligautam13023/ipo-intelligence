"use client";

import type { ReactNode } from "react";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)"] as const;
export const GRID = "var(--gridline)";
export const AXIS = "var(--axis)";
export const MUTED = "var(--text-muted)";
export const SURFACE = "var(--surface-1)";

export const axisProps = {
  tick: { fill: MUTED, fontSize: 11 },
  stroke: AXIS,
  tickLine: false,
} as const;

/** One tooltip style for every chart, so the hover layer reads the same everywhere. */
export function TooltipCard({
  title,
  rows,
}: {
  title: string;
  rows: { label: string; value: string; swatch?: string }[];
}) {
  return (
    <div className="rounded-md border border-hairline bg-surface px-3 py-2 text-xs shadow-sm">
      <div className="mb-1 font-medium text-ink">{title}</div>
      <div className="space-y-0.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center gap-2">
            {row.swatch ? (
              <span
                aria-hidden
                className="inline-block h-2 w-2 rounded-sm"
                style={{ background: row.swatch }}
              />
            ) : null}
            <span className="text-ink-secondary">{row.label}</span>
            <span className="tabular ml-auto font-medium text-ink">{row.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function ChartFrame({
  title,
  description,
  legend,
  children,
  tableView,
}: {
  title: string;
  description?: string;
  legend?: ReactNode;
  children: ReactNode;
  tableView?: ReactNode;
}) {
  return (
    <figure className="rounded-card border border-hairline bg-surface p-4">
      <figcaption className="mb-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold">{title}</h3>
          {legend}
        </div>
        {description ? (
          <p className="mt-1 text-xs text-ink-secondary">{description}</p>
        ) : null}
      </figcaption>
      {children}
      {tableView ? (
        <details className="mt-3">
          <summary className="cursor-pointer text-xs text-ink-secondary">
            Table view of the plotted values
          </summary>
          <div className="mt-2">{tableView}</div>
        </details>
      ) : null}
    </figure>
  );
}

export function Legend({
  items,
}: {
  items: { label: string; color: string }[];
}) {
  return (
    <ul className="flex flex-wrap items-center gap-3">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-1.5 text-xs text-ink-secondary">
          <span
            aria-hidden
            className="inline-block h-2 w-2 rounded-sm"
            style={{ background: item.color }}
          />
          {item.label}
        </li>
      ))}
    </ul>
  );
}

export function SimpleTable({
  columns,
  rows,
}: {
  columns: string[];
  rows: (string | number)[][];
}) {
  return (
    <table className="w-full border-collapse text-xs">
      <thead>
        <tr className="border-b border-hairline text-left text-ink-muted">
          {columns.map((column, index) => (
            <th
              key={column}
              scope="col"
              className={`py-1.5 pr-3 font-medium ${index ? "text-right" : ""}`}
            >
              {column}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, rowIndex) => (
          <tr key={rowIndex} className="border-b border-hairline last:border-0">
            {row.map((cell, cellIndex) => (
              <td
                key={cellIndex}
                className={`py-1.5 pr-3 ${cellIndex ? "tabular text-right" : "text-ink-secondary"}`}
              >
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
