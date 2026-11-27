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

import { num, share } from "@/lib/format";
import type { FactorResult } from "@/lib/types";

import { ChartFrame, GRID, SERIES, SimpleTable, TooltipCard, axisProps } from "./chrome";

/**
 * Weighted contribution of each factor to the overall score. Factors with no
 * available signal are listed in the table rather than drawn as a zero bar.
 */
export function FactorContributionChart({ factors }: { factors: FactorResult[] }) {
  const available = factors.filter((factor) => factor.available && factor.weighted_contribution !== null);
  const unavailable = factors.filter((factor) => !factor.available);
  if (!available.length) return null;

  const data = [...available]
    .sort((a, b) => (b.weighted_contribution ?? 0) - (a.weighted_contribution ?? 0))
    .map((factor) => ({
      label: factor.label,
      contribution: factor.weighted_contribution ?? 0,
      score: factor.score ?? 0,
      weight: factor.effective_weight,
      coverage: factor.coverage,
    }));

  const max = Math.max(...data.map((d) => d.contribution));

  return (
    <ChartFrame
      title="What drives the overall score"
      description="Each bar is the factor's score multiplied by its renormalised weight. Factors with no data are excluded and their weight is redistributed, never counted as zero."
      tableView={
        <SimpleTable
          columns={["Factor", "Score", "Weight", "Contribution", "Signal coverage"]}
          rows={[
            ...data.map((d) => [
              d.label,
              num(d.score, 3),
              share(d.weight, 1),
              num(d.contribution, 3),
              share(d.coverage, 0),
            ]),
            ...unavailable.map((factor) => [
              factor.label,
              "no data",
              "0%",
              "excluded",
              share(factor.coverage, 0),
            ]),
          ]}
        />
      }
    >
      <div style={{ height: Math.max(data.length * 34 + 40, 160) }} className="w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            layout="vertical"
            margin={{ top: 4, right: 64, bottom: 4, left: 4 }}
            barCategoryGap={8}
          >
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis type="number" domain={[0, Math.max(max * 1.2, 0.1)]} {...axisProps} />
            <YAxis type="category" dataKey="label" width={190} {...axisProps} />
            <Tooltip
              cursor={{ fill: GRID, fillOpacity: 0.35 }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipCard
                    title={String(payload[0].payload.label)}
                    rows={[
                      { label: "Factor score", value: num(payload[0].payload.score, 3) },
                      { label: "Weight", value: share(payload[0].payload.weight, 1) },
                      {
                        label: "Contribution",
                        value: num(payload[0].payload.contribution, 3),
                        swatch: SERIES[0],
                      },
                      { label: "Signal coverage", value: share(payload[0].payload.coverage, 0) },
                    ]}
                  />
                ) : null
              }
            />
            <Bar dataKey="contribution" radius={[0, 4, 4, 0]} barSize={14} isAnimationActive={false}>
              {data.map((entry) => (
                <Cell key={entry.label} fill={SERIES[0]} />
              ))}
              <LabelList
                dataKey="contribution"
                position="right"
                offset={8}
                formatter={(value) => num(Number(value), 3)}
                style={{ fill: "var(--text-secondary)", fontSize: 11 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartFrame>
  );
}
