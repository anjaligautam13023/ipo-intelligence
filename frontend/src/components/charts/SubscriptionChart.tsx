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

import { AXIS, ChartFrame, GRID, SERIES, SimpleTable, TooltipCard, axisProps } from "./chrome";

export type SubscriptionDatum = { category: string; times: number };

/**
 * Horizontal bars of subscription multiples. One hue: the categories are the
 * identity, not a second variable, so colour carries no extra meaning here.
 */
export function SubscriptionChart({ data }: { data: SubscriptionDatum[] }) {
  if (!data.length) return null;
  const max = Math.max(...data.map((d) => d.times));
  return (
    <ChartFrame
      title="Subscription by investor category"
      description="Times the shares on offer were bid for. A multiple measures demand for shares; it is not a return."
      tableView={
        <SimpleTable
          columns={["Category", "Subscription"]}
          rows={data.map((d) => [d.category, multiple(d.times)])}
        />
      }
    >
      <div className="h-[220px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            layout="vertical"
            margin={{ top: 4, right: 56, bottom: 4, left: 4 }}
            barCategoryGap={10}
          >
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis
              type="number"
              domain={[0, Math.ceil(max * 1.15)]}
              {...axisProps}
              tickFormatter={(value: number) => `${value}x`}
            />
            <YAxis type="category" dataKey="category" width={96} {...axisProps} />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(payload[0].payload.category)}
                    rows={[
                      {
                        label: "Subscription",
                        value: multiple(payload[0].payload.times),
                        swatch: SERIES[0],
                      },
                    ]}
                  />
                ) : null
              }
            />
            <Bar
              dataKey="times"
              radius={[0, 4, 4, 0]}
              barSize={14}
              isAnimationActive={false}
              stroke={AXIS}
              strokeWidth={0}
            >
              {data.map((entry) => (
                <Cell key={entry.category} fill={SERIES[0]} />
              ))}
              <LabelList
                dataKey="times"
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
