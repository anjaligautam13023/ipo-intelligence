"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { inrCompact } from "@/lib/format";

import {
  ChartFrame,
  GRID,
  Legend,
  SERIES,
  SURFACE,
  SimpleTable,
  TooltipCard,
  axisProps,
} from "./chrome";

export type FinancialDatum = {
  fiscalYear: string;
  revenue: number | null;
  pat: number | null;
};

const CRORE = 1e7;

/** Two series, so the legend is always present and both bars are directly labelled. */
export function FinancialTrendChart({ data }: { data: FinancialDatum[] }) {
  if (!data.length) return null;
  const plotted = data.map((d) => ({
    fiscalYear: d.fiscalYear,
    revenue: d.revenue === null ? null : d.revenue / CRORE,
    pat: d.pat === null ? null : d.pat / CRORE,
  }));
  return (
    <ChartFrame
      title="Revenue and profit after tax"
      description="Restated figures as reported in the offer document, in crore."
      legend={
        <Legend
          items={[
            { label: "Revenue", color: SERIES[0] },
            { label: "Profit after tax", color: SERIES[1] },
          ]}
        />
      }
      tableView={
        <SimpleTable
          columns={["Fiscal year", "Revenue", "Profit after tax"]}
          rows={data.map((d) => [d.fiscalYear, inrCompact(d.revenue), inrCompact(d.pat)])}
        />
      }
    >
      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={plotted} margin={{ top: 18, right: 8, bottom: 4, left: 4 }} barGap={2}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="fiscalYear" {...axisProps} />
            <YAxis
              {...axisProps}
              width={64}
              tickFormatter={(value: number) => `${value.toLocaleString("en-IN")} cr`}
            />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(label)}
                    rows={payload.map((entry) => ({
                      label: entry.name === "revenue" ? "Revenue" : "Profit after tax",
                      value: inrCompact(Number(entry.value) * CRORE),
                      swatch: String(entry.color),
                    }))}
                  />
                ) : null
              }
            />
            <Bar
              dataKey="revenue"
              fill={SERIES[0]}
              radius={[4, 4, 0, 0]}
              barSize={26}
              isAnimationActive={false}
              stroke={SURFACE}
              strokeWidth={2}
            >
              <LabelList
                dataKey="revenue"
                position="top"
                offset={6}
                formatter={(value) => Number(value).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                style={{ fill: "var(--text-secondary)", fontSize: 10 }}
              />
            </Bar>
            <Bar
              dataKey="pat"
              fill={SERIES[1]}
              radius={[4, 4, 0, 0]}
              barSize={26}
              isAnimationActive={false}
              stroke={SURFACE}
              strokeWidth={2}
            >
              <LabelList
                dataKey="pat"
                position="top"
                offset={6}
                formatter={(value) => Number(value).toLocaleString("en-IN", { maximumFractionDigits: 0 })}
                style={{ fill: "var(--text-secondary)", fontSize: 10 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
