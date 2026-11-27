"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { multiple } from "@/lib/format";

import { ChartFrame, GRID, SERIES, SimpleTable, TooltipCard, axisProps } from "./chrome";

export type ValuationDatum = { label: string; value: number };

/**
 * One hue across both bars: this is the same measure for two entities, not two
 * variables, so a second colour would imply a distinction that is not there.
 */
export function ValuationComparisonChart({
  data,
  title,
  description,
}: {
  data: ValuationDatum[];
  title: string;
  description?: string;
}) {
  if (data.length < 2) return null;
  const max = Math.max(...data.map((d) => d.value));
  return (
    <ChartFrame
      title={title}
      description={description}
      tableView={
        <SimpleTable
          columns={["Basis", "Multiple"]}
          rows={data.map((d) => [d.label, multiple(d.value)])}
        />
      }
    >
      <div className="h-[180px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            layout="vertical"
            margin={{ top: 4, right: 56, bottom: 4, left: 4 }}
            barCategoryGap={14}
          >
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis
              type="number"
              domain={[0, Math.ceil(max * 1.2)]}
              {...axisProps}
              tickFormatter={(value: number) => `${value}x`}
            />
            <YAxis type="category" dataKey="label" width={150} {...axisProps} />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(payload[0].payload.label)}
                    rows={[
                      {
                        label: "Multiple",
                        value: multiple(payload[0].payload.value),
                        swatch: SERIES[0],
                      },
                    ]}
                  />
                ) : null
              }
            />
            <Bar dataKey="value" radius={[0, 4, 4, 0]} barSize={16} isAnimationActive={false}>
              {data.map((entry) => (
                <Cell key={entry.label} fill={SERIES[0]} />
              ))}
              <LabelList
                dataKey="value"
                position="right"
                offset={8}
                formatter={(value) => multiple(Number(value))}
                style={{ fill: "var(--text-secondary)", fontSize: 11 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
